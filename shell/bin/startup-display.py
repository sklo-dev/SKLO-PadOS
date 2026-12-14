#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""057: unprivileged sway readiness probe and startup cursor restoration."""
import os
from pathlib import Path
import select
import socket
import stat
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime_lock import acquire_lock, session_path
from sway_ipc import request, subscribe, _message, RUN_COMMAND

GET_OUTPUTS, GET_INPUTS = 3, 100
INPUT_EVENT, SHUTDOWN_EVENT = 0x80000015, 0x80000006
NORMAL_CURSOR = "seat seat0 xcursor_theme default 24"
IPC_ERRORS = (OSError, ValueError, RecursionError)


def active_internal_output(outputs):
    return isinstance(outputs, list) and any(
        isinstance(row, dict) and row.get("name") == "DSI-1"
        and row.get("active") is True
        and isinstance(row.get("current_mode"), dict)
        and all(type(row["current_mode"].get(key)) is int
                and row["current_mode"][key] > 0 for key in ("width", "height"))
        for row in outputs)


def sockets(runtime):
    # This runs as andriy, not root. The runtime belongs to the current
    # service start. Only own UNIX sockets in that directory are candidates.
    for path in sorted(runtime.glob("sway-ipc.*.sock")):
        try:
            info = path.lstat()
        except OSError:
            continue
        if stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid():
            yield str(path)


def wait_output(seconds=18):
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
    if not runtime.is_absolute():
        return False
    # systemd supplies MAINPID to ExecStartPost. Missing or malformed
    # values must not break standalone use of this helper.
    try:
        mainpid = int(os.environ.get("MAINPID", ""))
        if not 1 < mainpid <= 2**31 - 1:
            mainpid = None
    except ValueError:
        mainpid = None

    def main_alive():
        if mainpid is not None:
            try:
                os.kill(mainpid, 0)
            except ProcessLookupError:
                return False
            except PermissionError:
                pass  # existence is not disproved
        return True

    deadline = time.monotonic() + seconds
    previous = os.environ.get("SWAYSOCK")
    try:
        while time.monotonic() < deadline:
            if not main_alive():
                return False
            for path in sockets(runtime):
                if time.monotonic() >= deadline:
                    break
                if not main_alive():
                    return False
                os.environ["SWAYSOCK"] = path
                try:
                    if active_internal_output(request(GET_OUTPUTS)):
                        return main_alive()
                except IPC_ERRORS:
                    continue
            time.sleep(.2)
        return False
    finally:
        if previous is None:
            os.environ.pop("SWAYSOCK", None)
        else:
            os.environ["SWAYSOCK"] = previous


def physical_pointer(inputs):
    if not isinstance(inputs, list):
        raise ValueError("invalid input list")
    return any(isinstance(row, dict)
               and row.get("type") in ("pointer", "touchpad")
               and isinstance(row.get("libinput"), dict)
               and not str(row.get("name", "")).startswith("FTSC1000")
               for row in inputs)


def restore():
    reply = request(RUN_COMMAND, NORMAL_CURSOR)
    if not isinstance(reply, list) or not reply or not all(
            isinstance(row, dict) and row.get("success") is True for row in reply):
        raise ValueError("sway rejected default cursor theme")


def remember_visible():
    path = session_path("startup-cursor-visible")
    if path is not None:
        try:
            fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        except OSError as error:
            print(f"057: cannot remember visible cursor: {error}", file=sys.stderr)


def restore_visible():
    # Keep the intent even if every IPC attempt fails. Reload retries it.
    remember_visible()
    for attempt in range(3):
        try:
            restore()
            return True
        except IPC_ERRORS:
            if attempt < 2:
                time.sleep((.2, .5)[attempt])
    print("057: cannot restore default cursor via sway IPC after 3 attempts", file=sys.stderr)
    return False


def watch():
    marker = session_path("startup-cursor-visible")
    if marker is not None and marker.is_file():
        restore_visible()
        return
    # Subscribe before the snapshot: a pointer attached during the initial
    # query cannot slip into a gap between enumeration and subscription.
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        subscribe(sock, '["input","shutdown"]')
        if physical_pointer(request(GET_INPUTS)):
            restore_visible()
            return
        while True:
            select.select([sock], [], [])
            kind, event = _message(sock, (INPUT_EVENT, SHUTDOWN_EVENT),
                                   time.monotonic() + 2)
            if kind == SHUTDOWN_EVENT:
                return
            # Re-enumerate; an added and already removed device must not
            # be mistaken for an attached physical pointer.
            if isinstance(event, dict) and physical_pointer(request(GET_INPUTS)):
                restore_visible()
                return


def cursor_fallback():
    # Favour a usable cursor if IPC or the watcher malfunctions.
    # No permanent retry loop or evdev access.
    print("057: cursor watcher unavailable; restoring default", file=sys.stderr)
    restore_visible()


def cursor():
    path = session_path("startup-cursor")
    if path is None:
        cursor_fallback()
        return
    try:
        lock = acquire_lock(path)
    except BlockingIOError:
        marker = session_path("startup-cursor-visible")
        if marker is not None and marker.is_file():
            restore_visible()  # reload may reset theme during earlier restoration
        return  # otherwise existing watcher still awaits physical input
    except OSError:
        cursor_fallback()
        return
    try:
        try:
            watch()
        except IPC_ERRORS:
            cursor_fallback()
    finally:
        os.close(lock)


def main():
    if sys.argv[1:] == ["--wait-output"]:
        ready = wait_output()
        print("057: internal sway output ready" if ready else
              "057: sway output unavailable (deadline or main process exited); ordinary Plymouth quit", flush=True)
        return 0 if ready else 1
    if sys.argv[1:] == ["--cursor"]:
        cursor()
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
