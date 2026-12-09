#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""One ordered press/release subscription, runtime-only physical Back bindings."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from back_button import Gesture, PRESS, RELEASE, REBIND, modal_blocked, snapshot
from runtime_lock import acquire_lock, session_path
from sway_ipc import (request, subscribe, _message, RUN_COMMAND, GET_TREE, SEND_TICK,
                      BINDING_EVENT, WINDOW_EVENT, WORKSPACE_EVENT, TICK_EVENT)

BIND = (f'bindcode --no-repeat 166 {PRESS}', f'bindcode --release 166 {RELEASE}')
UNBIND = ('unbindcode 166', 'unbindcode --release 166')


def command(value):
    reply = request(RUN_COMMAND, value)
    if not isinstance(reply, list) or not reply or not all(
            isinstance(row, dict) and row.get('success') is True for row in reply):
        raise OSError('sway rejected Back binding')


def unbind():
    for value in UNBIND:
        try:
            command(value)
        except (OSError, ValueError):
            pass


def bind():
    # On a reconnect, replace our previous runtime bindings without a nag.
    for value in BIND:
        command(value.replace('bindcode ', 'bindcode --no-warn ', 1))


def get_focus():
    return snapshot(request(GET_TREE), modal_blocked())


def watch(sock, wtype):
    gesture = Gesture()
    while True:
        # An idle subscription must not time out. Bound partial frame reads.
        import select
        if not select.select([sock], [], [], 1)[0]:
            continue
        kind, event = _message(sock, (BINDING_EVENT, WORKSPACE_EVENT, WINDOW_EVENT, TICK_EVENT),
                               time.monotonic() + 2)
        if not isinstance(event, dict):
            continue
        if kind == TICK_EVENT:
            if event.get('first') is False and event.get('payload') == REBIND:
                gesture.reset()
                bind()
            continue
        if kind in (WORKSPACE_EVENT, WINDOW_EVENT):
            if event.get('change') in ('focus', 'close', 'move'):
                gesture.cancel()
            continue
        binding = event.get('binding') if event.get('change') == 'run' else None
        value = binding.get('command') if isinstance(binding, dict) else None
        now = time.monotonic()
        if value == PRESS:
            # Start after the bounded tree request. A quick release queued
            # during a slow request must not be misclassified as a hold.
            focus = get_focus()
            gesture.press(time.monotonic(), focus)
        elif value == RELEASE and gesture.started is not None:
            result = gesture.release(now, get_focus())
            if result == 'short':
                # wtype 0.4 assigns its only keysym evdev code 1, XKB 9,
                # not the physical KEY_BACK + 8 = 166. No recursive binding.
                subprocess.run([wtype, '-k', 'XF86Back'], check=True, timeout=2,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
            elif result is not None:
                request(SEND_TICK, result)


def main():
    path = session_path('sklo-back-service')
    wtype = shutil.which('wtype')
    if path is None or wtype is None or os.getuid() == 0:
        return
    try:
        fd = acquire_lock(path)
    except BlockingIOError:
        return
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            subscribe(sock, '["binding","workspace","window","tick"]')
            try:
                bind()
                watch(sock, wtype)
            finally:
                unbind()
    finally:
        os.close(fd)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        print('Назад: підписка або передавання клавіші недоступні', file=sys.stderr)
        raise SystemExit(1)
