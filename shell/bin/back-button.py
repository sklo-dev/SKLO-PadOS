#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""One ordered press/release subscription, runtime-only physical Back bindings."""
import json
import os
from pathlib import Path
import select
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from back_button import Gesture, PRESS, RELEASE, REBIND, modal_blocked, snapshot
from runtime_lock import acquire_lock, session_path
from sway_ipc import (request, subscribe, _message, RUN_COMMAND, GET_TREE, SEND_TICK,
                      BINDING_EVENT, WINDOW_EVENT, WORKSPACE_EVENT, TICK_EVENT)
from window_tree import notification_window

BIND = (f'bindcode --no-repeat 166 {PRESS}', f'bindcode --release 166 {RELEASE}')
UNBIND = ('unbindcode 166', 'unbindcode --release 166')
STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
MAX_SHORTCUT_BYTES = 16 * 1024
SHORT_KEYS = {
    'XF86Back': ('-k', 'XF86Back'),
    'Alt+Left': ('-M', 'alt', '-k', 'Left', '-m', 'alt'),
}


def command(value):
    reply = request(RUN_COMMAND, value)
    if not isinstance(reply, list) or not reply or not all(
            isinstance(row, dict) and row.get('success') is True for row in reply):
        raise OSError('sway rejected Back binding')


def unbind():
    # Block shutdown signals while changing all three dispositions.
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)
    for signum in STOP_SIGNALS:
        signal.signal(signum, signal.SIG_IGN)
    signal.pthread_sigmask(signal.SIG_SETMASK, previous)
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


def load_shortcuts():
    config_home = Path(os.environ.get('XDG_CONFIG_HOME', ''))
    if not config_home.is_absolute():
        config_home = Path.home() / '.config'
    path = config_home / 'sklo-shell' / 'back-button.json'
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                raise ValueError('unsafe Back config file')
            data = stream.read(MAX_SHORTCUT_BYTES + 1)
        if len(data) > MAX_SHORTCUT_BYTES:
            raise ValueError('Back config file is too large')
        shortcuts = json.loads(data.decode('utf-8'))
        if not isinstance(shortcuts, dict) or any(
                not app or not isinstance(key, str) or key not in SHORT_KEYS for app, key in shortcuts.items()):
            raise ValueError('invalid Back shortcuts')
        return shortcuts
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        print(f'Назад: некоректний конфіг {path}. Використано XF86Back.', file=sys.stderr)
        return {}


def watch(sock, wtype):
    gesture = Gesture()
    shortcuts = load_shortcuts()
    while True:
        # An idle subscription must not time out. Bound partial frame reads.
        select.select([sock], [], [])
        kind, event = _message(sock, (BINDING_EVENT, WORKSPACE_EVENT, WINDOW_EVENT, TICK_EVENT),
                               time.monotonic() + 2)
        if not isinstance(event, dict):
            continue
        if kind == TICK_EVENT:
            if event.get('first') is False and event.get('payload') == REBIND:
                gesture.reset()
                shortcuts = load_shortcuts()
                bind()
            continue
        if kind == WORKSPACE_EVENT:
            current = event.get('current')
            if (gesture.focus is not None and event.get('change') == 'focus'
                    and isinstance(current, dict) and current.get('name') != gesture.focus.workspace):
                gesture.cancel_long()
            continue
        if kind == WINDOW_EVENT:
            node = event.get('container')
            if gesture.focus is not None and isinstance(node, dict) and not notification_window(node):
                same_window = node.get('id') == gesture.focus.con
                change = event.get('change')
                if (same_window and change in ('close', 'move')) or (not same_window and change == 'focus'):
                    gesture.cancel_long()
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
            focus = get_focus()
            result = gesture.release(now, focus)
            if result == 'short':
                key = shortcuts.get(focus.app, 'XF86Back') if focus.external else 'XF86Back'
                subprocess.run([wtype, *SHORT_KEYS[key]], check=True, timeout=2,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
            elif result is not None:
                request(SEND_TICK, result)


def stop(_signum, _frame):
    raise SystemExit(0)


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
        for signum in STOP_SIGNALS:
            signal.signal(signum, stop)
        # A process started by the session can inherit blocked signals.
        signal.pthread_sigmask(signal.SIG_UNBLOCK, STOP_SIGNALS)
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
