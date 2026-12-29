#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# The mode is a session-start setting, not a live replacement of an IM owner.
# Missing/invalid config preserves the previous Squeekboard default.
config=/opt/sklo-shell/config/shell.json
# User preference is private and contains exactly one whitelisted field.
# The same reader is used in main.py. Never change the system catalog here.
mode=$(/usr/bin/python3 -I -B /opt/sklo-shell/shell/shell_config_mode.py "$config") || mode=squeekboard
[ "$mode" != sklo ] || exit 0

# Only at the start of a Squeekboard session: the next-session preference
# must not change Menu routing within a running SKLO session. Never unlink
# a live, foreign or non-socket endpoint. Coordinate with the SKLO owner.
if ! /usr/bin/python3 -I -B - <<'CLEAN_SOCKET'
import fcntl
import os
from pathlib import Path
import socket
import stat


def cleanup():
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
    if not runtime.is_absolute():
        return
    info = runtime.lstat()
    uid = os.getuid()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700:
        return
    path = runtime / "sklo-keyboard.sock"
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != uid:
        return
    fd = os.open(runtime / "sklo-keyboard.lock",
                 os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        lock = os.fstat(fd)
        if (not stat.S_ISREG(lock.st_mode) or lock.st_uid != uid
                or stat.S_IMODE(lock.st_mode) != 0o600 or lock.st_nlink != 1):
            return
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        current = path.lstat()
        if (current.st_dev, current.st_ino, current.st_uid, current.st_mode) != (
                info.st_dev, info.st_ino, info.st_uid, info.st_mode):
            return
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            probe.settimeout(.05)
            try:
                probe.connect(str(path))
            except ConnectionRefusedError:
                # The old process left an endpoint with no listener.
                current = path.lstat()
                if (current.st_dev, current.st_ino, current.st_uid, current.st_mode) == (
                        info.st_dev, info.st_ino, info.st_uid, info.st_mode):
                    path.unlink()
    finally:
        os.close(fd)


try:
    cleanup()
except (OSError, ValueError):
    # Uncertain ownership/liveness is not permission to remove anything.
    raise SystemExit(1)
CLEAN_SOCKET
then
    printf '%s\n' 'OSK: не вдалося перевірити сиротілий сокет SKLO' >&2
fi
exec env XCURSOR_THEME=default XCURSOR_SIZE=24 squeekboard
