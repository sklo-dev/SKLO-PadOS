#!/usr/bin/python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""One unprivileged audio stack in the sway session, supervised with sway."""
import fcntl
import os
from pathlib import Path
import signal
import socket
import stat
import struct
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audio_backend import (AudioController, AudioError, RUNTIME, CONTROL, STATE,
                           decode_request, read_keys, unavailable, write_state)


class Session:
    def __init__(self, runtime=RUNTIME, popen=subprocess.Popen, clock=time.monotonic):
        self.runtime, self.popen, self.clock = Path(runtime), popen, clock
        self.children = []
        self.sway = None
        self.controller = AudioController()
        self.last = None
        self.stopping = False
        self.next_retry = 0
        self.next_sample = 0
        self.key_cursor = time.clock_gettime_ns(time.CLOCK_BOOTTIME)

    def publish(self, state):
        if state != self.last:
            write_state(self.runtime, state)
            self.last = state

    def stop_audio(self):
        children, self.children = self.children, []
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
        deadline = self.clock() + 2
        for child in reversed(children):
            try:
                child.wait(timeout=max(0, deadline - self.clock()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        self.controller = AudioController()
        self.key_cursor = time.clock_gettime_ns(time.CLOCK_BOOTTIME)

    def start_audio(self):
        self.stop_audio()
        self.publish(unavailable('Звук запускається'))
        try:
            for executable in ('pipewire','wireplumber','pipewire-pulse'):
                self.children.append(self.popen(['/usr/bin/' + executable], stdin=subprocess.DEVNULL))
                # Wait until the core accepts connections before starting its clients.
                if executable == 'pipewire':
                    deadline = self.clock() + 3
                    while not self.stopping and self.clock() < deadline:
                        if self.children[0].poll() is not None:
                            raise AudioError('PipeWire завершився')
                        try:
                            self.controller.run('pw-cli','info','0')
                            break
                        except AudioError:
                            time.sleep(.15)
                    else:
                        raise AudioError('PipeWire не запустився')
            self.next_sample = 0
            self.key_cursor = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
        except (OSError, AudioError):
            self.stop_audio()
            self.publish(unavailable())
            self.next_retry = self.clock() + 3

    def sample(self):
        try:
            self.publish(self.controller.sample())
        except AudioError as error:
            self.publish(unavailable(str(error)))
        self.next_sample = self.clock() + 2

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
        if not self.children or any(child.poll() is not None for child in self.children):
            return  # do not replay stale key presses after restart
        try:
            self.controller.apply(request)
        except AudioError as error:
            self.sample()
            self.publish({**self.last, 'error':str(error)})
            return
        self.sample()

    def keys(self):
        now = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
        self.key_cursor, events = read_keys(self.key_cursor, now)
        if not self.children or any(child.poll() is not None for child in self.children):
            return
        if events:
            error = ''
            for event in events:
                if self.stopping:
                    break
                try:
                    self.controller.apply(event)
                except AudioError as exc:
                    error = str(exc)
                    break
            self.sample()
            if error:
                self.publish({**self.last, 'error':error})

    def run(self, args):
        self.start_audio()
        # Bounded initial wait; a failed audio service must not prevent the desktop.
        deadline = self.clock() + 4
        while self.children and not self.stopping and self.clock() < deadline:
            self.sample()
            if self.last['volume'] >= 0 and (self.runtime/'pulse/native').is_socket():
                break
            if any(child.poll() is not None for child in self.children):
                break
            time.sleep(.15)
        if self.stopping:
            return 0
        self.sway = self.popen(args)
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
            path = self.runtime / CONTROL
            if path.exists() or path.is_symlink():
                if not stat.S_ISSOCK(path.lstat().st_mode) or path.lstat().st_uid != os.getuid():
                    raise RuntimeError('Unsafe audio socket')
                path.unlink()
            sock.bind(str(path))
            path.chmod(0o600)
            sock.settimeout(.2)
            try:
                while not self.stopping and self.sway.poll() is None:
                    now = self.clock()
                    if self.children and any(child.poll() is not None for child in self.children):
                        self.stop_audio()
                        self.publish(unavailable())
                        self.next_retry = now + 3
                    if not self.children and now >= self.next_retry:
                        self.start_audio()
                    if self.children and now >= self.next_sample:
                        self.sample()
                    self.keys()
                    self.receive(sock)
            finally:
                path.unlink(missing_ok=True)
        return self.sway.poll() or 0

    def close(self):
        if self.sway is not None and self.sway.poll() is None:
            self.sway.terminate()
            try:
                self.sway.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.sway.kill()
                self.sway.wait()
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
        session = Session()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: setattr(session, 'stopping', True))
        try:
            return session.run(['/usr/bin/sway','-c','/opt/sklo-shell/sway.conf'])
        finally:
            session.close()


if __name__ == '__main__':
    sys.exit(main())
