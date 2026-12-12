# SPDX-License-Identifier: GPL-2.0-or-later
"""Device-free power policy and reloadable configuration (time is supplied by caller)."""
import os
import stat

DEFAULTS = {'SCREEN_OFF_AFTER': 120, 'SLEEP_AFTER': 300, 'LID_WAKE': 0}


class WakeRequest:
    """Screen wake hook for a running system, not a suspend wake source.

    The root service creates the runtime directory; the producer creates a
    regular request file. Successful removal consumes one request.
    """
    def __init__(self, path='/run/sklo-powerkey/wake', log=lambda message: None):
        self.path, self.log = path, log
        self.directory = os.path.dirname(path)
        self.next_check = float('-inf')
        self.errors = set()
        self.enabled = False
        try:
            try:
                os.mkdir(self.directory, 0o755)
            except FileExistsError:
                pass
            else:
                # Exact mode even with a restrictive service umask. Existing
                # directories keep their owner and permissions.
                os.chmod(self.directory, 0o755)
            self.enabled = self.valid_directory()
        except OSError as error:
            self.report(f'wake directory {self.directory}: {error}')

    def report(self, message):
        if message not in self.errors:
            self.log(message)
            self.errors.add(message)

    def valid_directory(self):
        if not stat.S_ISDIR(os.lstat(self.directory).st_mode):
            self.report(f'wake directory {self.directory}: not a directory or is a symlink; disabled')
            return False
        return True

    def poll(self, now):
        if not self.enabled or now < self.next_check:
            return False
        self.next_check = now + 1
        try:
            if not self.valid_directory():
                self.enabled = False
                return False
            if not stat.S_ISREG(os.lstat(self.path).st_mode):
                self.report(f'wake request {self.path}: not a regular file')
                return False
            os.remove(self.path)
        except FileNotFoundError:
            return False
        except OSError as error:
            self.report(f'wake request {self.path}: {error}')
            return False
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
