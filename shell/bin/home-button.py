#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Handle both sway Home bindings without relying on the shell process."""
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time

HOLD_NS = 500_000_000


def swaymsg(*args):
    try:
        return subprocess.run(
            ["swaymsg", "-q", *args], timeout=2, check=False,
        ).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def go_home():
    if swaymsg("workspace --no-auto-back-and-forth дім"):
        # Also reset the shell UI when the workspace was already active.
        swaymsg("-t", "send_tick", "sklo-home")


def read_press(state):
    state.seek(0)
    value = state.read(32).strip()
    return int(value) if value.isascii() and value.isdecimal() else None


def write_press(state, stamp):
    state.seek(0)
    state.truncate()
    if stamp is not None:
        state.write(str(stamp))
    state.flush()


def handle(state, event, now):
    fcntl.flock(state, fcntl.LOCK_EX)
    if event == "press":
        write_press(state, now)
        fcntl.flock(state, fcntl.LOCK_UN)
        remaining_ns = now + HOLD_NS - time.monotonic_ns()
        if remaining_ns > 0:
            time.sleep(remaining_ns / 1_000_000_000)
        # A release or a newer press invalidates this timer.
        fcntl.flock(state, fcntl.LOCK_EX)
        if read_press(state) != now:
            return None
        # Keep a consumed marker so release cannot take the Home path.
        write_press(state, 0)
        return "switcher"

    pressed_at = read_press(state)
    write_press(state, None)
    if pressed_at == 0:
        return None
    if pressed_at is not None and now - pressed_at >= HOLD_NS:
        return "switcher"
    return "home"


def main(event):
    now = time.monotonic_ns()
    try:
        directory = Path(os.environ["XDG_RUNTIME_DIR"])
        session = Path(os.environ["SWAYSOCK"]).name
        state_path = directory / f"sklo-home-button.{session}"
        fd = os.open(state_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+", encoding="ascii", errors="replace") as state:
            action = handle(state, event, now)
    except (KeyError, OSError):
        action = "home" if event == "release" else None
    if action == "home":
        go_home()
    elif action == "switcher":
        swaymsg("-t", "send_tick", "sklo-switcher")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("press", "release"):
        raise SystemExit("usage: home-button.py press|release")
    main(sys.argv[1])
