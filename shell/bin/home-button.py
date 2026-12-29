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
from sway_ipc import BINDING_EVENT, HOME_TICK, RUN_COMMAND, SEND_TICK, SWITCHER_TICK, DOCK_TICK
from sway_ipc import _message, request, subscribe

PRESS = "nop sklo-home-press"
RELEASE = "exec /opt/sklo-shell/shell/bin/home-button-fallback.sh"
HOME_WORKSPACE = 'workspace --no-auto-back-and-forth "дім"'
HOLD_SECONDS = .5
DOUBLE_SECONDS = .35


class HomeButton:
    def __init__(self):
        self.deadline = None
        self.fired = False
        self.last_short = None
        self.second = False

    def wait_time(self, now):
        return None if self.deadline is None else max(0, self.deadline - now)

    def due(self, now):
        if self.deadline is not None and now >= self.deadline:
            self.deadline = None
            self.fired = True
            self.last_short = None
            self.second = False
            return DOCK_TICK
        return None

    def binding(self, command, now):
        if command == PRESS:
            # Fresh press replaces a missing release. A double consists of
            # two complete short presses, with releases no more than 350 ms apart.
            if self.deadline is not None or self.fired:
                self.last_short = None
            self.second = (self.last_short is not None and
                           self.last_short <= now <= self.last_short + DOUBLE_SECONDS)
            self.deadline = now + HOLD_SECONDS
            self.fired = False
        elif command == RELEASE:
            if self.deadline is None and not self.fired:
                # An orphan release retains the old Home fallback but cannot
                # start or complete a double.
                self.last_short = None
                self.second = False
                return HOME_TICK
            elapsed = self.due(now)
            if self.fired:
                action = elapsed
                self.last_short = None
            elif (self.second and self.last_short is not None and
                  now <= self.last_short + DOUBLE_SECONDS):
                action = SWITCHER_TICK
                self.last_short = None
            else:
                action = HOME_TICK
                self.last_short = now
            self.deadline = None
            self.fired = self.second = False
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
