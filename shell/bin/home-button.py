#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Read Home press and release from one ordered sway IPC subscription."""
import os
from pathlib import Path
import select
import socket
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime_lock import acquire_lock, session_path
from sway_ipc import BINDING_EVENT, HOME_TICK, RUN_COMMAND, SEND_TICK, SWITCHER_TICK
from sway_ipc import _message, request, subscribe

PRESS = "nop sklo-home-press"
RELEASE = "exec /opt/sklo-shell/shell/bin/home-button-fallback.sh"
HOME_WORKSPACE = 'workspace --no-auto-back-and-forth "дім"'
HOLD_SECONDS = .5


class HomeButton:
    def __init__(self):
        self.deadline = None
        self.fired = False

    def wait_time(self, now):
        return None if self.deadline is None else max(0, self.deadline - now)

    def due(self, now):
        if self.deadline is not None and now >= self.deadline:
            self.deadline = None
            self.fired = True
            return SWITCHER_TICK
        return None

    def binding(self, command, now):
        if command == PRESS:
            # A fresh press replaces a hold with a missing release.
            self.deadline = now + HOLD_SECONDS
            self.fired = False
        elif command == RELEASE:
            elapsed = self.due(now)
            action = elapsed if self.fired else HOME_TICK
            self.deadline = None
            self.fired = False
            return action
        return self.due(now)


def dispatch(action):
    if action == HOME_TICK:
        reply = request(RUN_COMMAND, HOME_WORKSPACE)
        if not isinstance(reply, list) or not any(
                isinstance(item, dict) and item.get("success") is True for item in reply):
            raise OSError("sway rejected Home workspace")
    # send_tick, unlike a command IPC nop, is observable by the shell.
    request(SEND_TICK, action)


def watch_bindings(sock, ready):
    button = HomeButton()
    fd = None
    try:
        while True:
            if select.select([sock], [], [], button.wait_time(time.monotonic()))[0]:
                _, event = _message(sock, (BINDING_EVENT,), time.monotonic() + 2)
                binding = event.get("binding") if isinstance(event, dict) and event.get("change") == "run" else None
                command = binding.get("command") if isinstance(binding, dict) else None
                now = time.monotonic()
                if fd is None:
                    # A reconnect must leave releases from the old subscriber
                    # to the fallback until we have received our own press.
                    if command != PRESS:
                        continue
                    fd = acquire_lock(ready)
                action = button.binding(command, now)
            else:
                action = button.due(time.monotonic())
            if action is not None:
                dispatch(action)
    finally:
        if fd is not None:
            os.close(fd)


def main():
    ready = session_path("sklo-home-ready")
    if ready is None:
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        subscribe(sock, '["binding"]')
        watch_bindings(sock, ready)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RecursionError) as error:
        print(f"Додому: підписка sway завершилась ({error})", file=sys.stderr)
        raise SystemExit(1)
