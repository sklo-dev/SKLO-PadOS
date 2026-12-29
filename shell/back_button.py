# SPDX-License-Identifier: GPL-2.0-or-later
"""Back gesture and close policy, independent of Qt and evdev."""
import os
import fcntl
import re
from dataclasses import dataclass
from pathlib import Path
from window_tree import nodes, notification_window
from runtime_lock import session_path

PRESS = 'nop sklo-back-press'
RELEASE = 'nop sklo-back-release'
REBIND = 'sklo-back-rebind'
SHELL_BACK = 'sklo-back-home'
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
    # Layer-shell focus can leave no focused tree node. The modal lock
    # still identifies an active shell overlay in that case.
    return Focus('', modal=modal) if not matches else None


class Gesture:
    def __init__(self):
        self.reset()

    def reset(self):
        self.started = None
        self.focus = None
        self.long_cancelled = False

    def press(self, now, focus):
        # --no-repeat: a second press means a fresh physical press (or
        # a missed release). Never inherit the old hold duration.
        self.started, self.focus = now, focus
        self.long_cancelled = False

    def cancel_long(self):
        if self.started is not None:
            self.long_cancelled = True

    def release(self, now, focus):
        started, original, cancelled = self.started, self.focus, self.long_cancelled
        self.reset()
        if started is None or original is None or focus is None:
            return None
        elapsed = now - started
        if elapsed < 0:
            return None
        if elapsed < HOLD:
            return 'short'
        if cancelled or original != focus:
            return None
        if original.modal or original.workspace == 'дім':
            return SHELL_BACK
        if elapsed > MAX_HOLD:
            return None
        if original.external:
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
    if type(pid) is not int or pid <= 1 or pid in (os.getpid(), os.getppid()) or uid == 0:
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


def process_windows(tree, pid):
    # Sway supplies a PID for views, including Wayland views without an app_id.
    return [n for n in nodes(tree) if n.get('pid') == pid and not notification_window(n)]


def shared_pid(tree, target):
    return any(n.get('app_id') != target.app for n in process_windows(tree, target.pid))


def owned_process(launcher, pid):
    children = {c for group in launcher.owned.values() for c in group
                if c.pid == pid and c in launcher.children and c.poll() is None}
    return next(iter(children)) if len(children) == 1 else None


@dataclass
class BackClose:
    """One snapshot per observer tick, on the serialized launcher worker."""

    target: Focus
    child: object
    started: float
    deadline: float
    notify: object
    process_ok: object
    sent: str = ''
    multiple_windows: bool = False

    def advance(self, launcher, tree):
        if launcher.stopping.is_set():
            return True
        target = self.target
        now = launcher.clock()
        windows = process_windows(tree, target.pid)
        if tree is not None:
            if not self.sent and current_window(tree, target) is None:
                self.notify('Програму закрито', '')
                return True
            if self.sent and not windows:
                body = 'Закрито всі вікна цього процесу.' if self.multiple_windows else ''
                self.notify('Програму закрито примусово', body)
                return True
        if now < self.deadline:
            return False
        if self.sent == 'KILL':
            self.notify('Завершення не підтверджено', 'Після SIGKILL не вдалося підтвердити закриття вікон.')
            return True
        if (tree is None or self.child is None or shared_pid(tree, target)
                or owned_process(launcher, target.pid) is not self.child or not self.process_ok(target.pid)):
            launcher.closing.setdefault(target.app, self.started)
            if self.sent:
                self.notify('Завершення не підтверджено', 'Після SIGTERM не вдалося підтвердити безпечність SIGKILL.')
            else:
                self.notify('Запит закриття надіслано',
                            'Автоматичне завершення процесу пропущено. Стан закриття видно в Dock.')
            return True
        if launcher.stopping.is_set():
            return True
        try:
            if self.sent == 'TERM':
                self.child.kill()
                self.sent = 'KILL'
            else:
                self.child.terminate()
                self.sent = 'TERM'
        except OSError:
            launcher.closing.setdefault(target.app, self.started)
            self.notify('Помилка завершення', 'Не вдалося надіслати сигнал процесу.')
            return True
        self.multiple_windows = self.multiple_windows or len(windows) > 1
        self.deadline = launcher.clock() + 1
        return False


def close_focused(launcher, programs, action, blocked, notify, process_ok=safe_process):
    """Start a close on the launcher worker and report whether it switched Home."""
    parsed = decode(action, launcher.clock())
    if parsed is None or launcher.stopping.is_set() or launcher.power_menu_active or blocked():
        return False
    target = snapshot(launcher.checked_tree())
    if (target is None or not target.external or (target.con, target.pid) != parsed
            or target.pid in launcher.back_closes):
        return False
    app = programs.get(target.app)
    if (not app or not app.get('command') or protected(app['command'][0]) or
            not process_ok(target.pid)):
        notify('Програму не закрито', 'Захищена або невідома ціль.')
        return False
    launcher.reap()
    child = owned_process(launcher, target.pid)
    # Revalidate after proc/child lookup, before the exact container close.
    tree = launcher.checked_tree()
    if (snapshot(tree) != target or decode(action, launcher.clock()) != parsed or
            blocked() or launcher.power_menu_active or
            launcher.stopping.is_set() or not process_ok(target.pid)):
        return False
    if shared_pid(tree, target):
        child = None
    # Closing the last window can itself produce the workspace focus event.
    issued_at = launcher.clock()
    if not launcher.command(f'[con_id={target.con}] kill'):
        notify('Помилка закриття', 'Sway не підтвердив запит закриття вікна.')
        return False
    started = launcher.clock()
    launcher.back_closes[target.pid] = BackClose(target, child, started, started + 2, notify, process_ok)
    launcher.foreground_until.clear()
    return launcher.switch_home(no_auto_back_and_forth=True, home_signal_at=issued_at)
