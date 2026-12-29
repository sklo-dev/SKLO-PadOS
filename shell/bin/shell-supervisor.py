#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""062: keep the QML shell alive inside one sway/systemd session."""
from collections import deque
import os
import select
import signal
import socket
import struct
import subprocess
import sys
import time

READY_TIMEOUT = 12.0
WINDOW = 180.0
FAILURES = 3
RETRY = 1.0
MAX_RETRY = 30.0


def log(message):
    print("shell-supervisor: " + message, file=sys.stderr, flush=True)


class Supervisor:
    def __init__(self, command, *, ready_timeout=READY_TIMEOUT, retry=RETRY,
                 clock=time.monotonic, exit_sway=None):
        self.command = command
        self.ready_timeout, self.retry, self.clock = ready_timeout, retry, clock
        self.exit_sway = exit_sway or self.request_exit
        self.stopping = False
        self.sway_fd = self.pin_sway() if exit_sway is None else None

    def stop(self, *_):
        self.stopping = True

    def wait_sway_exit(self, fd, seconds):
        # Linux pidfd becomes readable on exit (POLLIN, possibly POLLHUP
        # after reaping). POLLERR/POLLNVAL are not evidence of termination.
        poller = select.poll()
        poller.register(fd, select.POLLIN)
        deadline = self.clock() + seconds
        while not self.stopping:
            remaining = max(0, deadline - self.clock())
            events = poller.poll(min(100, int(remaining * 1000)))
            for event_fd, flags in events:
                if event_fd != fd or flags & (select.POLLERR | select.POLLNVAL):
                    raise OSError("pidfd poll failed")
                if flags & (select.POLLIN | select.POLLHUP):
                    return True
            if remaining <= 0:
                break
        return False

    def pin_sway(self):
        fd = None
        try:
            runtime = os.environ.get("XDG_RUNTIME_DIR", "")
            path = os.environ.get("SWAYSOCK", "")
            if not os.path.isabs(runtime) or not os.path.isabs(path):
                raise ValueError("socket path")
            runtime, path = os.path.realpath(runtime), os.path.realpath(path)
            if path == runtime or os.path.commonpath((runtime, path)) != runtime:
                raise ValueError("socket outside runtime")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                peer.settimeout(1)
                peer.connect(path)
                pid, uid, _ = struct.unpack("3i", peer.getsockopt(
                    socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
                if pid <= 1 or uid != os.getuid():
                    raise ValueError("peer credentials")
                fd = os.pidfd_open(pid)
                with open(f"/proc/{pid}/comm", encoding="ascii") as source:
                    if source.read(64).strip() != "sway":
                        raise ValueError("peer name")
                with open(f"/proc/{pid}/cgroup", "rb") as source:
                    membership = source.read(65537)
                with open("/proc/self/cgroup", "rb") as source:
                    ours = source.read(65537)
                if not membership or len(membership)>65536 or membership != ours:
                    raise ValueError("peer cgroup")
                if self.wait_sway_exit(fd, 0):
                    raise ValueError("peer exited")
                pinned, fd = fd, None
                return pinned
        except (OSError, ValueError, UnicodeError, AttributeError, struct.error):
            log("sway identity unavailable; IPC only, no direct signals")
            return None
        finally:
            if fd is not None:
                os.close(fd)

    def close(self):
        fd, self.sway_fd = self.sway_fd, None
        if fd is not None:
            os.close(fd)

    def request_exit(self):
        if self.stopping:
            return False
        # The socket peer was pinned once before the first shell launch.
        # IPC is still useful if pinning failed, but cannot prove exit.
        fd = self.sway_fd
        try:
            if fd is not None and self.wait_sway_exit(fd, 0):
                return True
            for _ in range(3):
                if self.stopping:
                    return False
                try:
                    subprocess.run(["/usr/bin/swaymsg", "-q", "exit"], timeout=1, check=True,
                                   stdin=subprocess.DEVNULL)
                    break
                except (OSError, subprocess.SubprocessError):
                    pass
            else:
                if self.stopping or fd is None:
                    return False
                try:
                    signal.pidfd_send_signal(fd, signal.SIGTERM)
                    log("sway exit IPC failed; SIGTERM sent to verified sway peer")
                except ProcessLookupError:
                    # ESRCH alone is not confirmation; inspect the pinned fd.
                    return self.wait_sway_exit(fd, 0)
            if fd is None:
                log("sway exit IPC sent; exit not confirmed")
                return False
            if self.wait_sway_exit(fd, 5):
                return True
            if self.stopping:
                return False
            try:
                signal.pidfd_send_signal(fd, signal.SIGKILL)
                log("sway exit deadline; SIGKILL sent to verified sway peer")
            except ProcessLookupError:
                return self.wait_sway_exit(fd, 0)
            return self.wait_sway_exit(fd, 2)
        except (OSError, UnicodeError, AttributeError):
            log("sway exit unavailable; peer signal or confirmation failed")
            return False

    def reap(self, child):
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                try:
                    child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    log("child still alive after SIGKILL; escalating recovery")

    def plain_background(self):
        # The boot splash must not show through later on an empty workspace.
        time.sleep(.3)  # frameSwapped precedes the frame becoming visible
        try:
            subprocess.run(["/usr/bin/swaymsg", "-q", "output * bg #000000 solid_color"],
                           timeout=2, check=True, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            log("boot splash background was not replaced")

    def attempt(self):
        read_fd, write_fd = os.pipe2(os.O_CLOEXEC | os.O_NONBLOCK)
        child = None
        try:
            try:
                if self.stopping:
                    return "stopped"
                child = subprocess.Popen(self.command, pass_fds=(write_fd,),
                    env=dict(os.environ, SKLO_SHELL_READY_FD=str(write_fd)))
            finally:
                os.close(write_fd)
            deadline = self.clock() + self.ready_timeout
            while not self.stopping:
                if child.poll() is not None:
                    return "exit before first frame (%s)" % child.returncode
                left = deadline - self.clock()
                if left <= 0:
                    return "first frame deadline"
                if select.select([read_fd], [], [], min(.2, left))[0]:
                    if os.read(read_fd, 1) != b"1":
                        return "readiness pipe closed without first frame"
                    log("QML first frame ready")
                    self.plain_background()
                    break
            os.close(read_fd)
            read_fd = None
            while not self.stopping:
                try:
                    code = child.wait(timeout=.2)
                    return "shell exited (%s)" % code
                except subprocess.TimeoutExpired:
                    pass
            return "stopped"
        except (OSError, subprocess.SubprocessError) as error:
            return "child supervision error: " + type(error).__name__
        finally:
            if read_fd is not None:
                os.close(read_fd)
            if child is not None:
                self.reap(child)

    def run(self):
        try:
            return self._run()
        finally:
            self.close()

    def _run(self):
        failures = deque(maxlen=FAILURES)
        retry = self.retry
        while not self.stopping:
            reason = self.attempt()
            if self.stopping:
                break
            now = self.clock()
            while failures and now - failures[0] >= WINDOW:
                failures.popleft()
            failures.append(now)
            log(f"{reason}; {len(failures)}/{FAILURES} failures in {int(WINDOW)} s")
            # Leave time for systemd's simultaneous SIGTERM of the control
            # group to reach us; never request another sway exit on stop.
            if len(failures) == 1:
                retry = self.retry
            deadline = self.clock() + retry
            while not self.stopping and self.clock() < deadline:
                time.sleep(min(.1, max(0, deadline - self.clock())))
            if self.stopping:
                break
            if len(failures) >= FAILURES:
                if self.exit_sway():
                    return 1
                if self.stopping:
                    break
                retry = min(MAX_RETRY, max(self.retry, retry * 2))
                log(f"sway recovery unavailable; retrying shell (pause {retry:g}s)")
        return 0


def main():
    if len(sys.argv) < 2:
        return 2
    supervisor = Supervisor(sys.argv[1:])
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, supervisor.stop)
    return supervisor.run()


if __name__ == "__main__":
    raise SystemExit(main())
