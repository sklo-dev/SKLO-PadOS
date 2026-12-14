# SPDX-License-Identifier: GPL-2.0-or-later
"""Device-free power policy and reloadable configuration (time is supplied by caller)."""
import os
import stat
import subprocess
from concurrent.futures import ThreadPoolExecutor
from threading import Event

DEFAULTS = {'SCREEN_OFF_AFTER': 120, 'SLEEP_AFTER': 300, 'LID_WAKE': 0}


def open_request_directory(path):
    """Open and pin a trusted request directory; never follow its symlink."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise OSError('unsafe request directory')
        return fd
    except BaseException:
        os.close(fd)
        raise


class WakeRequest:
    """Consume only a regular request in a trusted root-owned directory."""
    def __init__(self, path='/run/sklo-powerkey/wake', log=lambda message: None):
        self.path, self.log = path, log
        self.directory, self.name = os.path.split(path)
        self.next_check = float('-inf')
        self.errors = set()
        self.enabled = False
        try:
            created = False
            try:
                os.mkdir(self.directory, 0o755)
                created = True
            except FileExistsError:
                pass
            fd = self.open_directory()
            try:
                if created:
                    os.fchmod(fd, 0o755)
            finally:
                os.close(fd)
            self.enabled = True
        except OSError:
            self.report('wake directory unavailable or unsafe; disabled')

    def report(self, message):
        if message not in self.errors:
            self.log(message)
            self.errors.add(message)

    def open_directory(self):
        return open_request_directory(self.directory)

    def valid_directory(self):
        try:
            fd = self.open_directory()
        except OSError:
            self.report('wake directory unavailable or unsafe; disabled')
            return False
        os.close(fd)
        return True

    def poll(self, now):
        if not self.enabled or now < self.next_check:
            return False
        self.next_check = now + 1
        try:
            fd = self.open_directory()
        except OSError:
            self.enabled = False
            self.report('wake directory unavailable or unsafe; disabled')
            return False
        try:
            info = os.stat(self.name, dir_fd=fd, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode):
                self.report('wake request is not a regular file')
                return False
            os.unlink(self.name, dir_fd=fd)
        except FileNotFoundError:
            return False
        except OSError:
            self.report('wake request could not be consumed')
            return False
        finally:
            os.close(fd)
        return True


class PowerConfig:
    def __init__(self, path=None, log=lambda message: None):
        self.path = path if path is not None else os.environ.get('SKLO_POWER_CONF', '/etc/sklo/power.conf')
        self.log = log
        self.values = dict(DEFAULTS)
        self._stamp = object()
        self._next_check = float('-inf')

    def reload(self, now):
        if now < self._next_check:
            return False
        self._next_check = now + 2
        try:
            stat = os.stat(self.path)
            stamp = (stat.st_mtime_ns, stat.st_ino, stat.st_size)
        except OSError:
            stamp = None
        if stamp == self._stamp:
            return False
        self._stamp = stamp
        raw = {}
        try:
            with open(self.path) as source:
                for number, line in enumerate(source, 1):
                    line = line.split('#', 1)[0].strip()
                    if not line:
                        continue
                    if '=' not in line:
                        self.log(f'config {self.path}:{number}: expected KEY=VALUE')
                        continue
                    key, value = line.split('=', 1)
                    raw[key.strip()] = value.strip()
        except (OSError, UnicodeError) as error:
            raw = {}
            self.log(f'config {self.path}: {error}; using defaults')
        values = {}
        for key, default in DEFAULTS.items():
            try:
                value = int(raw[key])
                if value < 0 or (key == 'SLEEP_AFTER' and value == 0):
                    raise ValueError('out of range')
                if key == 'LID_WAKE' and value not in (0, 1):
                    raise ValueError('expected 0 or 1')
            except (KeyError, ValueError):
                value = default
                self.log(f'config {key}: missing/invalid; using {default}')
            values[key] = value
        self.values = values
        self.log(f'config loaded: {values}')
        return True


class BusyDiagnostic:
    """Observe continuous busy time without changing the power policy."""
    def __init__(self, log=lambda message: None):
        self.log = log
        self.since = None
        self.last_report = float('-inf')

    def observe(self, now, screen_on, timeout, reasons):
        if not screen_on or not timeout or not reasons:
            self.since = None
            return
        if self.since is None:
            self.since = now
        if now - self.since >= timeout and now - self.last_report >= 600:
            self.log('screen off blocked by busy: ' + ', '.join(reasons))
            self.last_report = now


class PowerState:
    def __init__(self, now, charging):
        self.on = True
        self.charging = charging
        self.last_activity = now
        self.off_since = None

    def wake(self, now):
        self.on = True
        self.last_activity = now
        self.off_since = None

    def activity(self, now):
        self.wake(now)

    def off(self, now):
        self.on = False
        self.off_since = now

    def charger(self, charging, now):
        previous = self.charging
        self.charging = charging
        if previous is not None and charging is not None and charging != previous:
            if charging:
                self.wake(now)
            elif not self.on:
                # Allow a full battery sleep interval after unplugging, even
                # if the screen has been dark for hours while charging.
                self.off_since = now
            return True
        return False

    def tick(self, now, config, busy=False):
        if busy:
            self.wake(now)
            return None
        if self.on:
            timeout = config['SCREEN_OFF_AFTER']
            if timeout and now - self.last_activity >= timeout:
                self.off(now)
                return 'off'
        elif self.charging is False and now - self.off_since >= config['SLEEP_AFTER']:
            # Also limits retries if suspend fails or is refused.
            self.off_since = now
            return 'suspend'
        return None


# logind's property is true for the whole PrepareForSleep(true/false)
# interval, including delay inhibitors. Also inspect jobs for direct
# systemd sleep transactions. All process calls are in a worker.
LOGIN = ('/usr/bin/busctl', '--system', '--allow-interactive-authorization=no', '--timeout=2')
MANAGER = ('org.freedesktop.login1', '/org/freedesktop/login1', 'org.freedesktop.login1.Manager')
SLEEP_UNITS = frozenset(('sleep.target', 'suspend.target', 'hibernate.target',
                        'hybrid-sleep.target', 'suspend-then-hibernate.target',
                        'systemd-suspend.service', 'systemd-hibernate.service',
                        'systemd-hybrid-sleep.service', 'systemd-suspend-then-hibernate.service'))


def sleep_status():
    # A positive observation from either source wins over an unavailable
    # other source. Only two successful negative observations prove idle.
    preparing = None
    try:
        prop = subprocess.run([*LOGIN, 'get-property', *MANAGER, 'PreparingForSleep'],
                              capture_output=True, text=True, timeout=3)
        if not prop.returncode and prop.stdout.strip() in ('b true', 'b false'):
            preparing = prop.stdout.strip() == 'b true'
    except (OSError, UnicodeError, subprocess.SubprocessError):
        pass
    if preparing is True:
        return 'busy'
    try:
        jobs = subprocess.run(['/usr/bin/systemctl', '--no-pager', '--no-legend', '--plain', 'list-jobs'],
                              capture_output=True, text=True, timeout=2,
                              env=dict(os.environ, LC_ALL='C'))
        if jobs.returncode:
            return 'unknown'
        valid = True
        for line in jobs.stdout.splitlines():
            if not line.strip() or line.strip() == 'No jobs running.':
                continue
            fields = line.split()
            if len(fields) != 4 or not fields[0].isdigit():
                valid = False
                continue
            if fields[1] in SLEEP_UNITS:
                return 'busy'
        return 'idle' if valid and preparing is False else 'unknown'
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return 'unknown'


def request_sleep():
    # logind honors the normal sleep transaction/inhibitors. Unlike StartUnit
    # directly, this does not bypass logind. Suspend returns no owned job ID.
    try:
        result = subprocess.run([*LOGIN, 'call', *MANAGER, 'Suspend', 'b', 'false'],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=3,
                                text=True, errors='replace', env=dict(os.environ, LC_ALL='C'))
    except OSError:
        return 'not-sent'
    except subprocess.SubprocessError:
        return 'uncertain'
    if result.returncode == 0:
        return 'accepted'
    # busctl renders sd_bus_error.message, not a reliable error name.
    # Only known refusal messages (C locale) prove a refused request.
    # systemd v257: src/login/logind-dbus.c, verify_shutdown_creds and
    # method_do_shutdown_or_sleep. Never log the diagnostic itself.
    error = (result.stderr or '').strip().lower()
    prefix = 'call failed: '
    if result.returncode < 0 or not error.startswith(prefix):
        return 'uncertain'
    message = error[len(prefix):]
    refusals = {
        'access denied', 'operation not permitted', 'permission denied',
        'operation inhibited', 'access denied due to active block inhibitor',
        'operation not supported', 'sleep verb not supported',
        "sleep verb 'suspend' is disabled by config",
        "sleep verb 'suspend' is not configured or configuration is not supported by kernel",
    }
    # An already-running action may still be a sleep transaction.
    if message in refusals:
        return 'refused'
    return 'uncertain'


class SuspendTransaction:
    """One local request at a time; reconcile ambiguous replies by observations."""
    IDLE_CONFIRMATIONS = 3
    def __init__(self, log=lambda message: None, *, probe=sleep_status,
                 submit=request_sleep, executor=None):
        self.log, self.probe, self.submit_request = log, probe, submit
        self.executor = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix='sleep')
        self.pending = False
        self.future = None
        self.phase = None
        self.next_probe = 0
        self.result = None
        self.observed = 'unknown'
        self.idle_count = 0
        self.saw_busy = self.resume_seen = self.wake_requested = False
        self.cancel = Event()

    def request(self, now):
        if self.pending:
            return False
        self.pending = True
        self.phase, self.result, self.observed = 'submit', None, 'unknown'
        self.idle_count = 0
        self.saw_busy = self.resume_seen = self.wake_requested = False
        self.cancel = Event()
        self.future = self.executor.submit(self._begin, self.cancel)
        self.next_probe = now
        return True

    def _begin(self, cancel):
        status = self.probe()
        if status == 'busy':
            return 'external', status
        if status != 'idle' or cancel.is_set():
            return 'not-sent', status
        return self.submit_request(), status

    def wake(self):
        if self.pending:
            self.wake_requested = True
            self.cancel.set()  # only before the request is sent; never cancel another job

    def resumed(self):
        if self.pending:
            self.resume_seen = True
            self.observed = 'unknown'  # invalidate the pre-resume observation
            self.cancel.set()

    @property
    def wake_allowed(self):
        # Pending prevents another sleep request, not access to the
        # display. Unknown is not positive evidence of ongoing sleep.
        return not self.pending or self.observed != 'busy'

    def poll(self, now):
        if not self.pending:
            return
        if self.future is not None:
            if not self.future.done():
                return
            future, self.future = self.future, None
            try:
                result = future.result()
            except Exception:
                result = ('uncertain', 'unknown') if self.phase == 'submit' else 'unknown'
            if self.phase == 'submit':
                self.result, self.observed = result
                self.saw_busy = self.observed == 'busy'
                if self.result in ('not-sent', 'refused'):
                    self.pending = False
                    self.log('suspend request ' + self.result)
                    return
                self.log('suspend request ' + self.result + '; observing transaction')
            else:
                self.observed = result
                self.saw_busy |= result == 'busy'
                self.idle_count = self.idle_count + 1 if result == 'idle' else 0
                if result == 'idle':
                    if self.saw_busy or self.resume_seen:
                        self.pending = False
                        self.log('suspend transaction finished')
                        return
                    if (self.result in ('accepted', 'uncertain') and
                            self.idle_count >= self.IDLE_CONFIRMATIONS):
                        self.pending = False
                        self.log('suspend request ' + self.result +
                                 '; three idle observations, no sleep confirmed')
                        return
            self.next_probe = now if self.phase == 'submit' else now + 1
        if now >= self.next_probe:
            self.phase = 'probe'
            self.future = self.executor.submit(self.probe)
