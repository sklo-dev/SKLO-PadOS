#!/usr/bin/python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""One unprivileged audio stack in the sway session, supervised with sway."""
import codecs
from contextlib import contextmanager
import ctypes
import fcntl
import json
import os
from pathlib import Path
import selectors
import signal
import socket
import stat
import struct
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audio_backend import (AudioController, AudioError, RUNTIME, CONTROL, STATE, KEY_EVENTS,
                           decode_request, read_keys, unavailable, write_state)
from alarm_ring import keys_captured
from startup_still import prepare

SWAY = ('/usr/bin/sway', '-c', '/opt/sklo-shell/sway.conf')
AUDIO = ('pipewire', 'wireplumber', 'pipewire-pulse')
DEBOUNCE = .125
NEVER = float('inf')


class KeyWatch:
    CLOSE_WRITE = 0x00000008
    MOVED_FROM = 0x00000040
    MOVED_TO = 0x00000080
    CREATE = 0x00000100
    DELETE = 0x00000200
    OVERFLOW = 0x00004000
    IGNORED = 0x00008000
    DIRECTORY = 0x03000000  # IN_ONLYDIR | IN_DONT_FOLLOW
    EVENT = struct.Struct('iIII')

    def __init__(self, path):
        self.path = path
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.libc.inotify_init1.argtypes = (ctypes.c_int,)
        self.libc.inotify_init1.restype = ctypes.c_int
        self.libc.inotify_add_watch.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32)
        self.libc.inotify_add_watch.restype = ctypes.c_int
        self.libc.inotify_rm_watch.argtypes = (ctypes.c_int, ctypes.c_int)
        self.libc.inotify_rm_watch.restype = ctypes.c_int
        self.directory_watch = None

    @staticmethod
    def check(result, path=None):
        if result == -1:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error), path)
        return result

    def add(self, path, mask):
        return self.check(self.libc.inotify_add_watch(self.fd, os.fsencode(path),
                                                      mask | self.DIRECTORY), path)

    def watch_directory(self):
        try:
            watch = self.add(self.path.parent, self.MOVED_TO | self.CLOSE_WRITE)
        except OSError as error:
            print(f'audio-session: warning: cannot watch audio keys: {error}', file=sys.stderr)
            watch = None
        if self.directory_watch is not None and self.directory_watch != watch:
            self.libc.inotify_rm_watch(self.fd, self.directory_watch)
        self.directory_watch = watch

    def __enter__(self):
        self.fd = self.check(self.libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK))
        try:
            # The powerkey service may create or replace its RuntimeDirectory later.
            self.parent_watch = self.add(self.path.parent.parent,
                                         self.CREATE | self.DELETE | self.MOVED_FROM | self.MOVED_TO)
            self.watch_directory()
        except OSError:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        os.close(self.fd)

    def read(self):
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return False
        refresh, changed = False, False
        offset = 0
        while offset < len(data):
            watch, mask, _, size = self.EVENT.unpack_from(data, offset)
            offset += self.EVENT.size
            name = data[offset:offset + size].rstrip(b'\0')
            offset += size
            if (mask & self.OVERFLOW or
                    watch == self.parent_watch and name == os.fsencode(self.path.parent.name)):
                refresh = True
            if watch == self.directory_watch:
                if mask & self.IGNORED:
                    self.directory_watch = None
                    refresh = True
                elif name == os.fsencode(self.path.name) and mask & (self.MOVED_TO | self.CLOSE_WRITE):
                    changed = True
        if refresh:
            self.watch_directory()
            # A writer can finish while only the parent watch is installed.
            changed = True
        return changed


class MonitorEvents:
    """Decode consecutive pw-dump arrays and ignore unrelated client/stream churn."""
    def __init__(self):
        self.utf8 = codecs.getincrementaldecoder('utf-8')(errors='replace')
        self.json = json.JSONDecoder()
        self.pending = ''
        self.tracked = set()

    def feed(self, data):
        self.pending = (self.pending + self.utf8.decode(data)).lstrip()
        if len(self.pending) > 4 * 1024 * 1024:
            raise ValueError('oversized PipeWire monitor update')
        changed = False
        while self.pending:
            if not self.pending.startswith('['):
                raise ValueError('invalid PipeWire monitor update')
            try:
                rows, end = self.json.raw_decode(self.pending)
            except json.JSONDecodeError:
                break  # more bytes may be needed
            self.pending = self.pending[end:].lstrip()
            for item in rows:
                if isinstance(item, dict):
                    changed |= self.relevant(item)
        return changed

    def relevant(self, item):
        ident, kind = item.get('id'), item.get('type')
        if type(ident) is not int:
            return False
        props = (item.get('info') or {}).get('props') or {}
        tracked = ident in self.tracked
        if tracked and (item.keys() == {'id'} or 'info' in item and item['info'] is None):
            self.tracked.discard(ident)
            return True
        if (kind == 'PipeWire:Interface:Device' or
                kind == 'PipeWire:Interface:Node' and props.get('media.class') == 'Audio/Sink' or
                kind == 'PipeWire:Interface:Metadata' and (item.get('props') or props).get('metadata.name') == 'default'):
            self.tracked.add(ident)
            return True
        return tracked


class Backoff:
    DELAYS = (3, 6, 12, 30)

    def __init__(self):
        self.index = 0
        self.started = None
        self.retry_at = 0

    def failed(self, now):
        if self.started is not None and now - self.started >= 60:
            self.index = 0
        self.started = None
        self.retry_at = now + self.DELAYS[self.index]
        self.index = min(self.index + 1, len(self.DELAYS) - 1)


def log_exit(name, code):
    if code is not None:
        reason = f'signal {-code}' if code < 0 else f'exit {code}'
        print(f'audio-session: {name}: {reason}', file=sys.stderr)


def stop_processes(children, clock, grace):
    for child in children:
        if child.poll() is None:
            child.terminate()
    deadline = clock() + grace
    for child in children:
        try:
            child.wait(timeout=max(0, deadline - clock()))
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def drain_wakeup(wakeup):
    try:
        os.read(wakeup, 65536)
    except BlockingIOError:
        pass


class Session:
    def __init__(self, runtime=RUNTIME, popen=subprocess.Popen, clock=time.monotonic,
                 sleep=time.sleep, key_path=KEY_EVENTS):
        self.runtime, self.popen, self.clock = Path(runtime), popen, clock
        self.sleep, self.key_path = sleep, key_path
        self.children = {}
        self.sway = self.monitor = None
        self.controller = AudioController(clock=clock, sleep=sleep)
        self.state, self.last = unavailable(), None
        self.ui_change = False
        self.stop_signal = None
        self.audio_retry, self.monitor_retry = Backoff(), Backoff()
        self.sample_due = self.fallback = self.error_until = NEVER
        self.request_error = ''
        self.key_cursor = time.clock_gettime_ns(time.CLOCK_BOOTTIME)

    def publish(self, state, *, ui=False):
        if any(state[key] != self.state[key] for key in ('volume', 'muted', 'active')):
            self.ui_change = ui
        self.state = state
        visible = {**state, 'error': self.request_error} if self.request_error else state
        if self.ui_change:
            visible = {**visible, 'ui': True}
        if visible != self.last:
            write_state(self.runtime, visible)
            self.last = visible

    def publish_error(self, error):
        self.request_error = str(error)
        self.error_until = self.clock() + 3
        self.publish(self.state)

    def stop_audio(self):
        stop_processes(list(reversed(self.children.values())), self.clock, 2)
        self.children.clear()
        self.controller = AudioController(clock=self.clock, sleep=self.sleep)
        self.sample_due = self.fallback = NEVER

    def start_audio(self):
        self.publish(unavailable('Звук запускається'))
        try:
            for executable in AUDIO:
                if self.stop_signal:
                    return
                self.children[executable] = self.popen(['/usr/bin/' + executable], stdin=subprocess.DEVNULL)
                if executable != 'pipewire':
                    continue
                deadline = self.clock() + 3
                while not self.stop_signal and (remaining := deadline - self.clock()) > 0:
                    if self.children[executable].poll() is not None:
                        break
                    try:
                        self.controller.run('pw-cli', 'info', '0', timeout=min(remaining, 1.5))
                        break
                    except AudioError:
                        self.sleep(max(0, min(.15, deadline - self.clock())))
                else:
                    if self.stop_signal:
                        return
                    raise AudioError('PipeWire не запустився')
                if self.children[executable].poll() is not None:
                    raise AudioError('PipeWire завершився')
        except (OSError, AudioError) as error:
            print(f'audio-session: {executable}: {error}', file=sys.stderr)
            for name, child in self.children.items():
                log_exit(name, child.poll())
            self.audio_failed()
            return
        self.audio_retry.started = self.clock()
        self.sample_due = self.clock()
        self.key_cursor = time.clock_gettime_ns(time.CLOCK_BOOTTIME)

    def audio_failed(self):
        self.audio_retry.failed(self.clock())
        self.stop_monitor()
        self.monitor_retry = Backoff()
        self.stop_audio()
        self.publish(unavailable())

    def start_monitor(self):
        monitor = None
        try:
            monitor = self.popen(['/usr/bin/pw-dump', '--monitor', '--no-colors'],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
            os.set_blocking(monitor.stdout.fileno(), False)
            self.selector.register(monitor.stdout, selectors.EVENT_READ, self.read_monitor)
        except (OSError, ValueError) as error:
            if monitor is not None:
                monitor.stdout.close()
                stop_processes([monitor], self.clock, 2)
                log_exit('pw-dump monitor', monitor.poll())
            print(f'audio-session: pw-dump monitor: {error}', file=sys.stderr)
            self.monitor_retry.failed(self.clock())
            return
        self.monitor = monitor
        self.events = MonitorEvents()
        self.monitor_retry.started = self.clock()

    def stop_monitor(self):
        if self.monitor is not None:
            self.selector.unregister(self.monitor.stdout)
            self.monitor.stdout.close()
            stop_processes([self.monitor], self.clock, 2)
            self.monitor = None

    def monitor_failed(self, error, *, eof=False):
        monitor = self.monitor
        print(f'audio-session: pw-dump monitor: {error}', file=sys.stderr)
        self.monitor_retry.failed(self.clock())
        if eof:
            try:
                monitor.wait(timeout=.1)
            except subprocess.TimeoutExpired:
                pass
        self.stop_monitor()
        log_exit('pw-dump monitor', monitor.poll())

    def read_monitor(self):
        try:
            data = os.read(self.monitor.stdout.fileno(), 65536)
            changed = bool(data) and self.events.feed(data)
        except BlockingIOError:
            return
        except (OSError, ValueError, RecursionError) as error:
            self.monitor_failed(error)
            return
        if not data:
            self.monitor_failed('end of output', eof=True)
        elif changed:
            self.sample_due = min(self.sample_due, self.clock() + DEBOUNCE)

    def sample(self, *, ui=False):
        try:
            state = self.controller.sample()
        except AudioError as error:
            state = unavailable(str(error))
        self.sampled(state, ui=ui)

    def sampled(self, state, *, ui=False):
        self.publish(state, ui=ui)
        self.sample_due = NEVER
        self.fallback = self.clock() + 60

    def audio_running(self):
        return len(self.children) == len(AUDIO) and all(child.poll() is None for child in self.children.values())

    def receive(self, sock):
        try:
            data, anc, flags, _ = sock.recvmsg(513, socket.CMSG_SPACE(struct.calcsize('3i')))
            if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
                return
            creds = [struct.unpack('3i', value[:struct.calcsize('3i')]) for level, kind, value in anc
                     if level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS and len(value) >= struct.calcsize('3i')]
            if len(creds) != 1:
                return
            request = decode_request(data, creds[0][1], os.getuid())
        except (OSError, AudioError):
            return
        if not self.audio_running():
            self.publish_error('Служба звуку недоступна')
            return
        ui = request['op'] in ('volume', 'mute', 'output')
        try:
            state = self.controller.apply(request)
        except AudioError as error:
            self.publish_error(error)
            self.sample(ui=ui)
            return
        if ui:
            self.request_error, self.error_until = '', NEVER
        if state is None:
            self.sample(ui=ui)
        else:
            self.sampled(state, ui=ui)

    def keys(self):
        """Apply the pending journal entries in one volume update."""
        now = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
        self.key_cursor, batch = read_keys(self.key_cursor, now, self.key_path)
        if batch and self.audio_running() and not keys_captured(self.runtime):
            try:
                self.controller.apply_keys(batch)
            except AudioError as error:
                self.publish_error(error)
            self.sample()

    @contextmanager
    def control_socket(self):
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
            path = self.runtime / CONTROL
            try:
                info = path.lstat()
            except FileNotFoundError:
                pass
            else:
                if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
                    raise RuntimeError('Unsafe audio socket')
                path.unlink()
            old_umask = os.umask(0o177)
            try:
                sock.bind(str(path))
            finally:
                os.umask(old_umask)
            try:
                yield sock
            finally:
                path.unlink(missing_ok=True)

    @contextmanager
    def signal_wakeup(self):
        read_fd, write_fd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        old_wakeup, previous = None, {}
        try:
            old_wakeup = signal.set_wakeup_fd(write_fd)
            for sig in (signal.SIGCHLD, signal.SIGTERM, signal.SIGINT):
                previous[sig] = signal.signal(sig, self.handle_signal)
            yield read_fd
        finally:
            if old_wakeup is not None:
                signal.set_wakeup_fd(old_wakeup)
            for sig, handler in previous.items():
                signal.signal(sig, handler)
            os.close(write_fd)
            os.close(read_fd)

    def handle_signal(self, sig, _frame):
        if sig != signal.SIGCHLD:
            self.stop_signal = sig

    def ready_keys(self, watch):
        if watch.read():
            self.keys()

    def wait_for_desktop_audio(self):
        # Bounded initial wait; a failed audio service must not prevent the desktop.
        deadline = self.clock() + 4
        while not self.stop_signal and self.audio_running() and self.clock() < deadline:
            self.sample()
            if self.state['volume'] >= 0 and (self.runtime/'pulse/native').is_socket():
                break
            self.sleep(max(0, min(.15, deadline - self.clock())))

    def tick(self):
        failed = [(name, code) for name, child in self.children.items()
                  if (code := child.poll()) is not None]
        if failed:
            for name, code in failed:
                log_exit(name, code)
            self.audio_failed()
        if not self.children and self.clock() >= self.audio_retry.retry_at:
            self.start_audio()
        if self.stop_signal:
            return
        if self.monitor is not None and self.monitor.poll() is not None:
            self.monitor_failed('process ended')
        if self.children and self.monitor is None and self.clock() >= self.monitor_retry.retry_at:
            self.start_monitor()
        if self.clock() >= self.error_until:
            self.request_error, self.error_until = '', NEVER
            self.publish(self.state)
        if self.children and self.clock() >= min(self.sample_due, self.fallback):
            self.sample()

    def timeout(self):
        deadline = self.error_until
        if self.children:
            deadline = min(deadline, self.sample_due, self.fallback)
            if self.monitor is None:
                deadline = min(deadline, self.monitor_retry.retry_at)
        else:
            deadline = min(deadline, self.audio_retry.retry_at)
        return None if deadline == NEVER else max(0, deadline - self.clock())

    def run(self, args):
        with self.signal_wakeup() as wakeup:
            try:
                return self.run_session(args, wakeup)
            finally:
                self.close()

    def run_session(self, args, wakeup):
        with (selectors.DefaultSelector() as self.selector, self.control_socket() as sock,
              KeyWatch(self.key_path) as watch):
            self.selector.register(sock, selectors.EVENT_READ, lambda: self.receive(sock))
            self.selector.register(watch.fd, selectors.EVENT_READ, lambda: self.ready_keys(watch))
            self.selector.register(wakeup, selectors.EVENT_READ, lambda: drain_wakeup(wakeup))
            try:
                self.start_audio()
                self.wait_for_desktop_audio()
                if not self.stop_signal:
                    self.sway = self.popen(args)
                while not self.stop_signal and self.sway.poll() is None:
                    self.tick()
                    if self.stop_signal or self.sway.poll() is not None:
                        break
                    for key, _ in self.selector.select(self.timeout()):
                        if self.stop_signal or self.sway.poll() is not None:
                            break
                        key.data()
            finally:
                self.stop_monitor()
        if self.stop_signal:
            return 128 + self.stop_signal
        code = self.sway.poll()
        log_exit('sway', code if code else None)
        return 128 - code if code < 0 else code

    def close(self):
        if self.sway is not None:
            stop_processes([self.sway], self.clock, 3)
        self.stop_audio()
        (self.runtime / STATE).unlink(missing_ok=True)


def main():
    info = RUNTIME.lstat()
    if (os.getuid() == 0 or os.environ.get('XDG_RUNTIME_DIR') != str(RUNTIME) or
            not os.environ.get('DBUS_SESSION_BUS_ADDRESS') or not stat.S_ISDIR(info.st_mode) or
            info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
        raise SystemExit('Invalid SKLO audio session')
    os.environ.update(SKLO_AUDIO_PIPEWIRE='1', PULSE_SERVER='unix:' + str(RUNTIME/'pulse/native'))
    # One supervisor per private session. A stale regular lock is harmless.
    fd = os.open(RUNTIME/'audio.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        prepare(RUNTIME)
        return Session().run(sys.argv[1:] or list(SWAY))


if __name__ == '__main__':
    sys.exit(main())
