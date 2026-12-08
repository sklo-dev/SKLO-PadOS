# SPDX-License-Identifier: GPL-2.0-or-later
"""One serialized low-memory policy loop, no dependency on the shell."""
import os
import signal
import stat
import time

from policy import History, Pressure, read_small, PROTECTED

NOTIFY_PROGRAM = "/usr/bin/notify-send"


def browser_name(value):
    if not isinstance(value, str):
        return False
    value = value.casefold()
    return any(s in value for s in ("chrome", "chromium", "firefox", "vivaldi",
                                    "brave", "msedge", "webkit", "electron", "opera"))


class ProcessSignals:
    """Optional opt-in SIGTERM, held pidfd, no numeric kill or process groups."""
    def __init__(self, proc="/proc", uid=None):
        self.proc = os.fspath(proc)
        self.uid = os.getuid() if uid is None else uid

    def identity(self, pid):
        if pid <= 1 or pid == os.getpid():
            raise ValueError("protected pid")
        directory = os.path.join(self.proc,str(pid))
        if os.stat(directory).st_uid != self.uid:
            raise ValueError("process owner")
        status = read_small(os.path.join(directory,"status"), 65536).decode("ascii", "replace")
        uids = [line.split()[1:] for line in status.splitlines() if line.startswith("Uid:")]
        if len(uids) != 1 or uids[0] != [str(self.uid)] * 4:
            raise ValueError("process uid")
        # comm may contain ')' or spaces; field 22 (starttime) follows
        # the last ')' as the 20th remaining field, counting state.
        data = read_small(os.path.join(directory,"stat"), 8192).decode("ascii", "replace")
        head, sep, body = data.rpartition(")")
        fields = body.split()
        if (not sep or not head.startswith(str(pid) + " (")
                or len(fields) < 20 or not fields[19].isascii() or not fields[19].isdecimal()):
            raise ValueError("process stat")
        comm = head.split(" (", 1)[1]
        exe = os.readlink(os.path.join(directory,"exe"))
        if (not exe.startswith("/") or browser_name(comm) or browser_name(exe)
                or comm.casefold() in PROTECTED or os.path.basename(exe).casefold() in PROTECTED
                or os.path.basename(exe).casefold().startswith("python")):
            raise ValueError("protected process")
        return fields[19], exe

    def capture(self, window):
        # If pidfd support/identity cannot be established, use only sway kill.
        if not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
            return None
        fd = None
        try:
            before = self.identity(window.pid)
            fd = os.pidfd_open(window.pid, 0)
            if self.identity(window.pid) != before:
                raise ValueError("PID reused")
            return fd, before
        except (OSError, ValueError):
            if fd is not None:
                os.close(fd)
            return None

    def terminate(self, window, token):
        if token is None:
            return False
        fd, identity = token
        try:
            if self.identity(window.pid) != identity:
                return False
            signal.pidfd_send_signal(fd, signal.SIGTERM)
            return True
        except (OSError, ValueError):
            return False

    def release(self, token):
        if token is not None:
            os.close(token[0])


def notify(label, message, runtime):
    """Best effort. Do not autolaunch a bus or an absent notification server."""
    if not os.access(NOTIFY_PROGRAM, os.X_OK):
        return
    address = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    if not address:
        bus = os.path.join(runtime,"bus")
        try:
            if not stat.S_ISSOCK(os.stat(bus).st_mode):
                return
        except OSError:
            return
        address = "unix:path=" + bus
    # No D-Bus TCP addresses, autolaunch or arbitrary inherited remote buses.
    if not (address.startswith("unix:path=") or address.startswith("unix:abstract=")) or ";" in address:
        return
    argv = [NOTIFY_PROGRAM, "--app-name=SKLO Memguard", "--expire-time=3000",
            "--", "Сторож пам'яті", f"{label}: {message}"]
    env = {**os.environ, "DBUS_SESSION_BUS_ADDRESS": address}
    file_actions = [(os.POSIX_SPAWN_OPEN, fd, os.devnull, flags, 0)
                    for fd, flags in ((0, os.O_RDONLY), (1, os.O_WRONLY), (2, os.O_WRONLY))]
    try:
        pid = os.posix_spawn(NOTIFY_PROGRAM, argv, env, file_actions=file_actions)
        deadline = time.monotonic() + 1
        while os.waitpid(pid, os.WNOHANG)[0] == 0:
            left = deadline - time.monotonic()
            if left <= 0:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                os.waitpid(pid, 0)
                return
            time.sleep(min(.05, left))
    except (OSError, ValueError):
        pass


class Guard:
    def __init__(self, cfg, session, memory, preferences, *, dry_run=False,
                 signals=None, notifier=None, log=print, clock=time.monotonic, stopped=lambda: False):
        self.cfg, self.session, self.memory, self.preferences = cfg, session, memory, preferences
        self.dry_run, self.log, self.clock, self.stopped = dry_run, log, clock, stopped
        self.signals = signals if signals is not None else ProcessSignals()
        self.notifier = notifier
        self.history = History()
        self.pressure = Pressure()
        self.pending = None
        self.last_action = float("-inf")
        self.tried = {}
        self.last_pref_state = None
        self.last_sample_error = False

    def cancel(self):
        if self.pending is not None:
            self.signals.release(self.pending["token"])
            self.pending = None

    def observe_session(self):
        snapshot = self.session.snapshot(self.history)
        if snapshot is None:
            return False
        self.history.observe(snapshot, self.clock())
        return True

    def disconnected(self):
        self.cancel()
        self.history = History()
        # Preserve attempted IDs and cooldown even if a command's reply was lost.
        # A new session may reuse an ID; temporarily skipping it is safer.
        self.session.close()

    def sample(self):
        if self.stopped():
            self.cancel()
            return None
        prefs, state = self.preferences()
        if state == "invalid" and self.last_pref_state != state:
            self.log("Невалідні користувацькі налаштування; автоматичне закриття вимкнено")
        self.last_pref_state = state
        if not prefs["enabled"]:
            self.cancel()
            self.pressure.reset()
            self.tried.clear()
            return None
        try:
            memory = self.memory()
        except (OSError, ValueError, RecursionError):
            if not self.last_sample_error:
                self.log("Показники пам'яті недоступні; автоматичне закриття призупинено")
            self.last_sample_error = True
            self.cancel()
            self.pressure.reset()
            return None
        self.last_sample_error = False
        if not self.pressure.update(memory, self.cfg, prefs["available_mib"]):
            if self.pending is not None:
                self.log("Тиск пам\x27яті нормалізувався; ескалацію скасовано")
            self.cancel()
            self.tried.clear()
            return None
        return memory

    def may_signal(self, snapshot, window):
        return (window.app.casefold() in self.cfg["sigterm_app_ids"]
                and not browser_name(window.app)
                and window.shell == "xdg_shell"
                and snapshot.eligible(window, self.cfg)
                and snapshot.single_process_window(window))

    def confirm(self, window, epoch):
        """Recheck tree, visibility, identity and queued focus events."""
        fresh = self.session.snapshot(self.history)
        if fresh is None:
            return None, None
        self.history.observe(fresh, self.clock())
        candidate = fresh.windows.get(window.id)
        self.session.pump(self.history)
        if (self.history.epoch != epoch or candidate is None or candidate.identity != window.identity
                or not fresh.eligible(candidate, self.cfg)):
            return None, None
        return fresh, candidate

    def report(self, label, action, memory):
        self.log(f"{action}: {label}; {memory.summary()}")

    def notification(self, window, action):
        if self.cfg["notify"] and not self.dry_run and self.notifier is not None:
            try:
                self.notifier(window.label, action)
            except (OSError, ValueError):
                pass

    def advance_pending(self, snapshot, memory, now):
        pending = self.pending
        old = pending["window"]
        current = snapshot.windows.get(old.id)
        if current is None:
            self.report(old.label, "Вікно більше не відображається після запиту закриття", memory)
            self.cancel()
            return
        if (current.identity != old.identity or not snapshot.eligible(current, self.cfg)
                or self.history.last_used(current) > pending["last_used"]):
            self.log("Ескалацію скасовано: вікно переміщено, використано або захищено")
            self.cancel()
            return
        if now < pending["deadline"]:
            return
        if pending["token"] is None or not self.may_signal(snapshot, current):
            self.report(old.label, "Вікно не закрилося; SIGTERM не дозволено", memory)
            self.cancel()
            return
        epoch = self.history.epoch
        fresh, candidate = self.confirm(current, epoch)
        if candidate is None:
            # Do not keep a deferred signal if visibility/identity is uncertain.
            self.cancel()
            return
        if not self.may_signal(fresh, candidate):
            self.cancel()
            return
        # Re-read pressure and user's switch before any signal.
        latest = self.sample()
        if latest is None:
            return
        self.session.pump(self.history)
        if self.history.epoch != epoch:
            self.cancel()
            return
        self.session.verify()
        if self.stopped():
            self.cancel()
            return
        self.last_action = self.clock()
        self.tried[candidate.id] = self.last_action
        try:
            if self.signals.terminate(candidate, pending["token"]):
                self.report(candidate.label, "Надіслано SIGTERM після м'якого запиту", latest)
                self.notification(candidate, "Надіслано SIGTERM фоновій програмі")
            else:
                self.report(candidate.label, "SIGTERM не надіслано: особу процесу не підтверджено", latest)
        finally:
            self.cancel()

    def step(self):
        """One memory sample/decision. No overlapping closes."""
        memory = self.sample()
        if memory is None:
            return
        now = self.clock()
        if self.pending is None and now - self.last_action < self.cfg["cooldown_s"]:
            return
        snapshot = self.session.snapshot(self.history)
        if snapshot is None:
            return
        now = self.clock()
        self.history.observe(snapshot, now)
        # A stubborn client does not starve other hidden windows: skip
        # attempted IDs for at least 60s, pruning closed IDs.
        self.tried = {key: when for key, when in self.tried.items()
                      if key in snapshot.windows and now - when < max(60, self.cfg["cooldown_s"])}
        if self.pending is not None:
            self.advance_pending(snapshot, memory, now)
            return
        victim = self.history.choose(snapshot, self.cfg, self.tried)
        if victim is None:
            return
        epoch = self.history.epoch
        fresh, candidate = self.confirm(victim, epoch)
        if candidate is None:
            return
        latest = self.sample()
        if latest is None:
            return
        # Even dry-run follows selection/revalidation and rate limits.
        token = None
        if not self.dry_run and self.may_signal(fresh, candidate):
            token = self.signals.capture(candidate)
        try:
            self.session.pump(self.history)
            if self.history.epoch != epoch:
                return
            self.session.verify()
            if self.stopped():
                return
            self.last_action = self.clock()
            self.tried[candidate.id] = self.last_action
            if self.dry_run:
                self.report(candidate.label, "dry-run: закрив би фонове вікно", latest)
                return
            # Journal after the exchange, not between the last visibility
            # check and the command: stdout may itself stall under pressure.
            try:
                accepted = self.session.close_window(candidate)
            except (OSError, ValueError, RecursionError):
                self.report(candidate.label, "Результат запиту закриття невідомий; без SIGTERM", latest)
                raise
            self.report(candidate.label, "Запит м'якого закриття фонового вікна", latest)
            if not accepted:
                self.report(candidate.label, "sway не підтвердив запит; без SIGTERM", latest)
                return
            self.pending = dict(window=candidate, token=token,
                                deadline=self.clock() + self.cfg["grace_s"],
                                last_used=self.history.last_used(candidate))
            token = None
            self.notification(candidate, "Запитано закриття фонового вікна через тиск пам'яті")
        finally:
            self.signals.release(token)
