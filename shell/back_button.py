# SPDX-License-Identifier: GPL-2.0-or-later
"""Back gesture policy, independent of Qt and evdev."""
import os
import fcntl
import re
import time
from dataclasses import dataclass
from pathlib import Path
from window_tree import nodes, notification_window
from runtime_lock import session_path

PRESS = 'nop sklo-back-press'
RELEASE = 'nop sklo-back-release'
REBIND = 'sklo-back-rebind'
PREFIX = 'sklo-back-close:'
HOLD = 1.5
MAX_HOLD = 10
MAX_AGE = 3
PROTECTED = {'python', 'python3', 'sklo-shell', 'sway', 'swaybg', 'swayidle',
             'swaylock', 'squeekboard', 'systemd', 'systemd-logind', 'dbus-daemon',
             'dbus-broker', 'dbus-run-session', 'pipewire', 'pipewire-pulse',
             'wireplumber', 'wtype', 'sshd', 'xwayland', 'bash', 'sh', 'dash',
             'sudo', 'polkitd', 'rtkit-daemon', 'bluetoothd'}


def protected(name):
    n = Path(str(name)).name.lower()
    return n in PROTECTED or n.startswith(('sklo-', 'python3.', 'systemd-', 'dbus-', 'swaynag'))


@dataclass(frozen=True)
class Focus:
    workspace: str
    con: int = 0
    pid: int = 0
    app: str = ''
    modal: bool = False

    @property
    def external(self):
        return (not self.modal and self.workspace not in ('', 'дім', '__i3_scratch')
                and self.con > 0 and self.pid > 1 and bool(self.app)
                and not protected(self.app))


def snapshot(tree, modal=False):
    if not isinstance(tree, dict) or tree.get('type') != 'root' or not isinstance(tree.get('nodes'), list):
        return None
    matches = []
    for ws in nodes(tree):
        if ws.get('type') != 'workspace' or not isinstance(ws.get('name'), str):
            continue
        for n in nodes(ws):
            if n.get('focused') is not True:
                continue
            ident, pid, app = n.get('id'), n.get('pid'), n.get('app_id')
            if (n is not ws and type(ident) is int and ident > 0 and
                    type(pid) is int and pid > 1 and isinstance(app, str)
                    and not notification_window(n)):
                matches.append(Focus(ws['name'], ident, pid, app, modal))
            else:
                matches.append(Focus(ws['name'], modal=modal))
    if len(matches) == 1:
        return matches[0]
    # Layer-shell focus can leave no focused tree node. Only normal Back then.
    return Focus('', modal=modal) if not matches else None


class Gesture:
    def __init__(self):
        self.reset()

    def reset(self):
        self.started = None
        self.focus = None
        self.cancelled = False

    def press(self, now, focus):
        # --no-repeat: a second press means a fresh physical press (or
        # a missed release). Never inherit the old hold duration.
        self.started, self.focus = now, focus
        self.cancelled = focus is None

    def cancel(self):
        if self.started is not None:
            self.cancelled = True

    def release(self, now, focus):
        started, original, cancelled = self.started, self.focus, self.cancelled
        self.reset()
        if started is None or cancelled or original is None or original != focus:
            return None
        elapsed = now - started
        if not 0 <= elapsed <= MAX_HOLD:
            return None
        if elapsed >= HOLD and original.external:
            return PREFIX + f'{original.con}:{original.pid}:{int(now * 1_000_000_000)}'
        return 'short'


def decode(action, now):
    if not isinstance(action, str):
        return None
    match = re.fullmatch(r'sklo-back-close:([1-9][0-9]{0,18}):([1-9][0-9]{0,9}):([1-9][0-9]{0,19})', action)
    if not match:
        return None
    con, pid, stamp = map(int, match.groups())
    if pid <= 1 or not 0 <= now - stamp / 1e9 <= MAX_AGE:
        return None
    return con, pid


def modal_blocked():
    """The existing shell's layer/modal lock is independent of sway's tree."""
    path = session_path('sklo-osk-block')
    if path is None:
        return True
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def safe_process(pid, proc=Path('/proc'), uid=None):
    """Check actual process, not merely a client-supplied app_id."""
    uid = os.getuid() if uid is None else uid
    if pid in (0, 1, os.getpid(), os.getppid()) or uid == 0:
        return False
    try:
        p = proc / str(pid)
        exe = os.readlink(p / 'exe')
        return p.stat().st_uid == uid and not protected(exe) and not exe.endswith(' (deleted)')
    except (OSError, ValueError):
        return False


def current_window(tree, target):
    if tree is None:
        return None
    matches = [n for n in nodes(tree) if n.get('id') == target.con and n.get('pid') == target.pid
               and n.get('app_id') == target.app and not notification_window(n)]
    return matches[0] if len(matches) == 1 else None


def shared_pid(tree, target):
    return any(n.get('pid') == target.pid and n.get('id') != target.con
               and (n.get('app_id') or n.get('window')) for n in nodes(tree))


def close_focused(launcher, programs, action, blocked, notify, process_ok=safe_process):
    """Serial launcher worker only. Never signal non-owned or shared processes."""
    def report(message):
        notify(message)
        return message

    def snapshot_now():
        return launcher.checked_tree()

    parsed = decode(action, launcher.clock())
    if parsed is None or launcher.stopping.is_set() or launcher.power_menu_active or blocked():
        return None
    tree = snapshot_now()
    target = snapshot(tree)
    if (target is None or not target.external or (target.con, target.pid) != parsed):
        return None
    app = programs.get(target.app)
    if (not app or not app.get('command') or protected(app['command'][0]) or
            not process_ok(target.pid)):
        return report('Програму не закрито: захищена або невідома ціль')
    launcher.reap()
    children = [c for c in launcher.owned.get(target.app, []) if c in launcher.children
                and c.pid == target.pid and c.poll() is None]
    child = children[0] if len(children) == 1 and not shared_pid(tree, target) else None
    # Revalidate after proc/child lookup, before the exact container close.
    if (snapshot(snapshot_now()) != target or decode(action, launcher.clock()) != parsed or
            blocked() or launcher.power_menu_active or
            launcher.stopping.is_set() or not process_ok(target.pid)):
        return None
    if not launcher.command(f'[con_id={target.con}] kill'):
        return report('Не вдалося надіслати запит закриття')
    launcher.foreground_until.clear()
    launcher.switch_home(no_auto_back_and_forth=True)

    def still_open():
        tree = snapshot_now()
        if tree is None:
            return None, None
        return tree, current_window(tree, target) is not None

    def wait_window(seconds):
        deadline = launcher.clock() + seconds
        # Bound iteration count even with an injected clock.
        for _ in range(int(seconds / .2) + 2):
            if launcher.stopping.is_set():
                return None, None
            tree, opened = still_open()
            if opened is not True or launcher.clock() >= deadline:
                return tree, opened
            launcher.sleep(min(.2, max(0, deadline - launcher.clock())))
        return still_open()

    def eligible(tree):
        return (child is not None and child in launcher.children and
                child in launcher.owned.get(target.app, []) and child.poll() is None and
                not shared_pid(tree, target) and process_ok(target.pid) and
                not launcher.stopping.is_set() and not blocked() and not launcher.power_menu_active)

    tree, opened = wait_window(2)
    if opened is False:
        return report('Програму закрито')
    if opened is None or not eligible(tree):
        return report('Програмі надіслано запит закриття; примусове завершення небезпечне')
    try:
        child.terminate()
    except OSError:
        return report('Не вдалося завершити програму')
    tree, opened = wait_window(1)
    if opened is False:
        return report('Програму закрито примусово')
    if opened is None or not eligible(tree):
        return report('Примусове завершення не підтверджено')
    try:
        child.kill()
    except OSError:
        return report('Не вдалося завершити програму')
    _, opened = wait_window(1)
    return report('Програму закрито примусово' if opened is False else 'Примусове завершення не підтверджено')
