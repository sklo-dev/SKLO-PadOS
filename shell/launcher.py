# SPDX-License-Identifier: GPL-2.0-or-later
"""Local sway IPC and argv-only application launching; no Qt dependency."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import threading
from copy import deepcopy
from enum import Enum, auto

from sway_ipc import request, GET_TREE, RUN_COMMAND
from window_tree import notification_window, matching_windows, nodes


HOME_PAIR_WINDOW = .5


class HomeNavigation(Enum):
    RETURNED = auto()
    ALREADY_HOME = auto()


def installed_settings(config, which=shutil.which):
    """Keep only configured executable applications, never discover arbitrary apps."""
    result = deepcopy(config)
    available = {}
    for key in ("apps", "dock"):
        items = result["apps"] if key == "apps" else result["dock"]["apps"]
        for item in items:
            app_id = item["app_id"]
            if app_id not in available:
                try:
                    available[app_id] = which(item["command"][0]) is not None
                except OSError:
                    available[app_id] = False
        items[:] = [item for item in items if available[item["app_id"]]]
    return result


def windows(tree, app_id):
    for node in matching_windows(tree, app_id):
        yield node["id"]


def workspace_name(name):
    # Sway command language, not shell quoting. Quote separators and escape
    # embedded quotes/backslashes. Reserved names are rejected by validate_config.
    return json.dumps(name, ensure_ascii=False)


def app_workspace(app):
    # Keep the existing QTerminal workspace across menu renames. The
    # built-in terminal lives inside the shell on Home.
    return "Термінал" if app["app_id"] == "qterminal" else app["name"]


def focused_workspace(tree):
    workspaces = [node for node in nodes(tree) if node.get("type") == "workspace"
                  and any(n.get("focused") is True for n in nodes(node))]
    return workspaces[0] if len(workspaces) == 1 else None


def workspace_has_windows(workspace):
    return any(n.get("app_id") is not None or n.get("window") is not None
               or (type(n.get("pid")) is int and n["pid"] > 0) for n in nodes(workspace))


def title_for(node, fallback):
    # No title is a command or log message. Drop controls, cap UI length.
    value = node.get("name")
    value = " ".join("".join(c if c.isprintable() else " " for c in value).split()) if isinstance(value, str) else ""
    return (value[:46] + "…" if len(value) > 47 else value) or fallback


class Launcher:
    def __init__(self, run=subprocess.run, spawn=subprocess.Popen,
                 which=shutil.which, clock=time.monotonic, sleep=None,
                 log=lambda message: print(message, file=sys.stderr), ipc_request=request, layered=False,
                 suppress_osk=False, chrome_popups=False, system_osk=False):
        self.run, self.spawn, self.which = run, spawn, which
        self.ipc_request = ipc_request
        self.last_ipc_error = False
        self.clock, self.log = clock, log
        self.stopping = threading.Event()
        self.sleep = sleep if sleep is not None else self.stopping.wait
        self.children = []
        self.owned = {}  # direct Popen objects, never arbitrary PIDs
        self.closing = {}
        self.forcing = {}
        self.back_closes = {}
        self.foreground_until = {}
        self.layered = layered
        self.suppress_osk = suppress_osk
        self.system_osk = system_osk
        self._last_osk_hide = float('-inf')
        self._last_osk_manual = float('-inf')
        self.chrome_popups = None
        if chrome_popups:
            from switcher_policy import ChromePopups
            self.chrome_popups = ChromePopups()
        self.power_menu_active = False
        self.power_menu_return = None
        self.active_workspace = None
        self.home_focused = False
        self._recent_home_signal = None
        self.snapshot = {"windows": {}, "states": {}}
        # A slow-starting application must not be spawned again just because
        # its window has not yet appeared. A crash permits immediate retry;
        # all launches (including live processes) have a 60-second intent limit.
        self.pending = {}
        self.pending_apps = {}
        self.last_observation_error = False
        self.opening_s = 8
        self.grace_s = 60

    def ipc(self, args, quiet=False):
        try:
            value = self.ipc_request(GET_TREE if args == ["-t", "get_tree"] else RUN_COMMAND,
                                     "" if args == ["-t", "get_tree"] else args[-1])
            self.last_ipc_error = False
            return value
        except (OSError, ValueError, UnicodeError, RecursionError):
            if not quiet and not self.last_ipc_error:
                self.log("Помилка запуску: sway IPC недоступний або відхилив запит")
            self.last_ipc_error = True
            return None

    def command(self, value):
        result = self.ipc(["--", value])
        if result is None:
            return False
        if not isinstance(result, list) or not result or not all(
                isinstance(item, dict) and item.get("success") is True for item in result):
            self.log("Помилка запуску: команду sway не підтверджено")
            return False
        return True

    def find(self, app_id):
        tree = self.ipc(["-t", "get_tree"])
        if tree is None:
            return False, None
        if not isinstance(tree, dict) or tree.get("type") != "root" or not isinstance(tree.get("nodes"), list):
            self.log("Помилка запуску: дерево вікон sway не підтверджено")
            return False, None
        return True, next(windows(tree, app_id), None)

    def keyboard(self, visible=True):
        if self.system_osk:
            return  # the GUI owns the SKLO panel; never call a second IM owner
        try:
            self._osk_call("sm.puri.OSK0.SetVisible", "boolean:true" if visible else "boolean:false",
                           quick=self.suppress_osk and not visible)
        except (OSError, ValueError, subprocess.SubprocessError):
            self.log("Помилка запуску: екранна клавіатура недоступна")

    def _osk_call(self, method, *args, quick=False):
        reply_ms = 150 if quick else 2000
        result = self.run(["dbus-send", "--session", "--print-reply", f"--reply-timeout={reply_ms}",
                           "--dest=sm.puri.OSK0", "/sm/puri/OSK0", method, *args],
                          capture_output=True, text=True, timeout=.2 if quick else 3, check=False)
        if result.returncode:
            raise ValueError
        return result.stdout

    def toggle_keyboard(self):
        if self.system_osk or self.stopping.is_set() or self.power_menu_active:
            return
        workspace = focused_workspace(self.checked_tree())
        if workspace is None or workspace.get("name") in ("дім", "__i3_scratch") or not workspace_has_windows(workspace):
            return
        try:
            reply = self._osk_call("org.freedesktop.DBus.Properties.Get", "string:sm.puri.OSK0", "string:Visible")
            visible = re.search(r"^\s*variant\s+boolean (true|false)\s*$", reply, re.MULTILINE)
            if visible is None:
                raise ValueError
        except (OSError, ValueError, subprocess.SubprocessError):
            self.log("Помилка запуску: стан екранної клавіатури недоступний")
        else:
            self._last_osk_manual = self.clock()
            self.keyboard(visible[1] == "false")

    def reap(self):
        self.children[:] = [child for child in self.children if child.poll() is None]
        for app_id, children in list(self.owned.items()):
            self.owned[app_id] = [child for child in children if child in self.children]
            if not self.owned[app_id]:
                del self.owned[app_id]

    def place(self, con_id, target):
        criteria = f"[con_id={con_id}]"
        return self._focus_app(f"{criteria} move container to workspace {target}; "
                               f"{criteria} border none; "
                               f"{criteria} fullscreen disable; {criteria} floating disable; {criteria} focus")

    def _focus_app(self, command):
        if not self.command(command):
            return False
        self.home_focused = False
        if self.suppress_osk:
            self.hide_after_focus()
        return True

    def hide_after_focus(self, received_at=None):
        # Bounded, best-effort suppression, not a way to distinguish a
        # user's text-field tap from a client's automatic text activation.
        now = self.clock()
        if (not self.suppress_osk or self.stopping.is_set()
                or (received_at is not None and
                    (not 0 <= now-received_at < 1
                     or received_at <= self._last_osk_manual
                     or received_at <= self._last_osk_hide))):
            return
        self.keyboard(False)
        self._last_osk_hide = self.clock()

    def expire_pending(self):
        for app_id, (child, until) in list(self.pending.items()):
            if child.poll() not in (None, 0) or self.clock() >= until:
                self.pending.pop(app_id, None)
                self.pending_apps.pop(app_id, None)
                self.foreground_until.pop(app_id, None)
                self.log("Запуск: очікування вікна завершено (процес або ліміт 60 с)")

    def observe(self, order):
        """One bounded snapshot on the launch worker; preserve state on IPC error."""
        if self.stopping.is_set():
            return None
        self.reap()
        self.expire_pending()
        tree = self.ipc(["-t", "get_tree"], quiet=True)
        if not isinstance(tree, dict) or tree.get("type") != "root" or not isinstance(tree.get("nodes"), list):
            tree = None
        self.advance_back_closes(tree)
        if tree is None:
            if not self.last_observation_error:
                self.log("Спостереження: дерево вікон sway недоступне")
            self.last_observation_error = True
            return None
        self.last_observation_error = False
        if self.chrome_popups is not None:
            from switcher_policy import popup_command
            candidates = self.chrome_popups.observe(tree)
            if candidates:
                for ident, width, height in candidates:
                    self.command(popup_command(ident, width, height))
                fresh = self.checked_tree()
                if fresh is None:
                    return None
                tree = fresh
        self.advance_closing(tree)
        self.expire_pending()
        moved = focused_app = False
        for app_id in list(self.pending):
            if self.stopping.is_set():
                return None
            app = self.pending_apps.get(app_id)
            node = next(matching_windows(tree, app_id), None)
            if node is not None and app is not None:
                con_id = node["id"]
                # The late window is our still-pending launch. Move it
                # even without a new tap, but do not steal focus from
                # another workspace after the request.
                criteria = f"[con_id={con_id}]"
                target = workspace_name(app_workspace(app))
                focus_app = not self.power_menu_active and (
                    node.get("focused") is True or self.clock() < self.foreground_until.get(app_id, -1))
                if focus_app:
                    placed = self.place(con_id, target)
                else:
                    placed = self.command(f"{criteria} move container to workspace {target}; "
                                          f"{criteria} border none; {criteria} fullscreen disable; {criteria} floating disable")
                if placed:
                    moved = True
                    focused_app = focused_app or focus_app
                    self.pending.pop(app_id, None)
                    self.pending_apps.pop(app_id, None)
                    self.foreground_until.pop(app_id, None)
                    if focus_app and not self.suppress_osk and app.get("keyboard", False) and not self.stopping.is_set():
                        self.keyboard()
        # Reuse a fresh snapshot after placement. A stale snapshot must
        # not override the confirmed transition to the empty workspace Home.
        current = self.checked_tree() if moved and (self.layered or not focused_app) else tree
        returned_home = not focused_app and self.return_home(current)
        if self.layered:
            self.active_workspace = None
            if returned_home:
                self.active_workspace = "дім"
            else:
                workspace = focused_workspace(current)
                if workspace is not None and isinstance(workspace.get("name"), str):
                    self.active_workspace = workspace["name"]
        self.publish(tree, order.app_ids)
        return order.update(tree)

    def observation_interval(self):
        if self.chrome_popups is not None and self.chrome_popups.retry_soon:
            return 100
        if self.back_closes:
            return 200
        return 250 if any(self.clock() < until for app_id, until in
                          self.foreground_until.items() if app_id in self.pending) else 2000

    def return_home(self, tree):
        if self.stopping.is_set():
            return False
        workspace = focused_workspace(tree)
        if workspace is None or not isinstance(workspace.get("name"), str):
            return False
        name = workspace["name"]
        if name == "дім":
            self.restore_home_window(workspace)
            if not self.home_focused:
                self.hide_home_keyboard()
        else:
            self.home_focused = False
            if name != "__i3_scratch" and not workspace_has_windows(workspace):
                return self.switch_home()
        return False

    def hide_home_keyboard(self):
        self.home_focused = True
        self.keyboard(False)

    def confirmed_home(self):
        workspace = focused_workspace(self.checked_tree())
        if workspace is not None and workspace.get("name") == "дім":
            self.restore_home_window(workspace)
            return True
        return False

    def restore_home_window(self, workspace):
        if workspace.get("name") != "дім":
            return
        shell_windows = [node for node in nodes(workspace) if node.get("pid") == os.getpid()
                         and node.get("focused") is True
                         and (node.get("app_id") or node.get("window"))
                         and type(node.get("id")) is int and node["id"] > 0]
        if len(shell_windows) != 1:
            return
        window, = shell_windows
        criteria = f"[con_id={window['id']}]"
        commands = []
        if window.get("border") in ("normal", "pixel", "csd"):
            commands.append(f"{criteria} border none")
        if window.get("fullscreen_mode") == 0:
            commands.append(f"{criteria} fullscreen enable")
        if commands:
            self.command("; ".join(commands))

    def hide_keyboard_if_home(self):
        if not self.stopping.is_set() and self.confirmed_home():
            self.hide_home_keyboard()

    def _paired_home_signal(self, source, received_at):
        last = self._recent_home_signal
        if last is not None and last[0] != source and 0 <= received_at - last[1] <= HOME_PAIR_WINDOW:
            self._recent_home_signal = None
            return True
        return False

    def go_home(self, received_at=None, *, dismiss_overlay=False) -> HomeNavigation | None:
        if self.stopping.is_set():
            return None
        if dismiss_overlay:
            # Back goes Home even when the overlay was opened over another workspace.
            self.clear_power_menu()
        received_at = self.clock() if received_at is None else received_at
        if self.power_menu_active or (not dismiss_overlay and self._paired_home_signal("tick", received_at)):
            return None
        self.foreground_until.clear()
        if self.confirmed_home():
            # The physical button can move sway before its tick arrives.
            result = HomeNavigation.ALREADY_HOME if self.home_focused else HomeNavigation.RETURNED
            self._recent_home_signal = "tick", received_at
            self.hide_home_keyboard()
            return result
        # A tick-only binding can itself cause a workspace event. Pair it
        # with the switch time even if the request waited in the queue.
        if self.switch_home(no_auto_back_and_forth=True, home_signal_at=self.clock()):
            return HomeNavigation.RETURNED
        return None

    def switch_home(self, *, no_auto_back_and_forth=False, home_signal_at=None):
        flag = " --no-auto-back-and-forth" if no_auto_back_and_forth else ""
        if not self.command(f'workspace{flag} "дім"'):
            return False
        if home_signal_at is not None:
            self._recent_home_signal = "tick", home_signal_at
        self.hide_home_keyboard()
        return True

    def workspace_focus_changed(self, name, received_at=None):
        if self.stopping.is_set():
            return False
        if name != "дім":
            self.home_focused = False
            return False
        received_at = self.clock() if received_at is None else received_at
        if self.power_menu_active or self._paired_home_signal("workspace", received_at):
            return False
        # Remember the transition even if a launch changed focus while the
        # notification was queued. Only the UI reset needs current Home focus.
        self._recent_home_signal = "workspace", received_at
        if self.confirmed_home():
            self.foreground_until.clear()
            if not self.home_focused:
                self.hide_home_keyboard()
            return True
        return False

    def leave_layer_mode(self):
        if not self.layered:
            return
        self.layered = False
        if self.power_menu_active:
            # Reopen through the workspace path so it records where to return.
            self.power_menu_active = False
            self.show_power_menu(True)

    def show_power_menu(self, opened):
        """Switch workspaces on the same worker that controls app focus."""
        if self.stopping.is_set():
            return
        if self.layered:
            self.power_menu_active = opened
            if opened:
                self.foreground_until.clear()
                self.keyboard(False)
            return
        if opened:
            was_open = self.power_menu_active
            self.power_menu_active = True
            self.foreground_until.clear()
            tree = self.checked_tree()
            workspace = focused_workspace(tree)
            name = workspace.get("name") if workspace is not None else None
            if name == "дім":
                self.restore_home_window(workspace)
                self.hide_home_keyboard()
                return
            if (self.switch_home(no_auto_back_and_forth=True)
                    and not was_open and isinstance(name, str) and name != "__i3_scratch"):
                focused = next((node["id"] for node in nodes(workspace)
                                if node.get("focused") is True and node.get("type") != "workspace"
                                and type(node.get("id")) is int and node["id"] > 0), None)
                self.power_menu_return = name, focused
            return

        previous = self.power_menu_return
        self.clear_power_menu()
        if previous is None:
            return
        name, focused = previous
        tree = self.checked_tree()
        if not any(node.get("type") == "workspace" and node.get("name") == name
                   and workspace_has_windows(node) for node in nodes(tree)):
            return
        if not self.command(f"workspace --no-auto-back-and-forth {workspace_name(name)}"):
            return
        self.home_focused = False
        if focused is None:
            return
        tree = self.checked_tree()
        workspace = focused_workspace(tree)
        if (workspace is not None and workspace.get("name") == name
                and any(node.get("id") == focused and node.get("focused") is not True
                        for node in nodes(workspace))):
            self.command(f"[con_id={focused}] focus")

    def clear_power_menu(self):
        self.power_menu_active = False
        self.power_menu_return = None

    def checked_tree(self):
        tree = self.ipc(["-t", "get_tree"])
        if isinstance(tree, dict) and tree.get("type") == "root" and isinstance(tree.get("nodes"), list):
            return tree
        return None

    def publish(self, tree, app_ids):
        windows_by_app = {}
        for app_id in app_ids:
            windows_by_app[app_id] = [
                {"id": node["id"], "title": title_for(node, app_id)}
                for node in matching_windows(tree, app_id)]
        states = {app_id: "opening" for app_id in self.pending}
        for app_id, started in self.closing.items():
            states[app_id] = ("forcing" if app_id in self.forcing else
                              "force" if self.clock() - started >= 5 else "closing")
        # Assign an immutable-in-practice snapshot; GUI reads only this
        # replacement, not mutable worker dictionaries.
        self.snapshot = {"windows": windows_by_app, "states": states}

    def focus_window(self, app, con_id):
        if self.stopping.is_set() or self.power_menu_active:
            return False
        if not isinstance(con_id, str) or not con_id.isascii() or not con_id.isdecimal() or len(con_id) > 20:
            return False
        tree = self.checked_tree()
        if tree is None or int(con_id) not in set(windows(tree, app["app_id"])):
            return False
        if not self._focus_app(f"[con_id={int(con_id)}] focus"):
            return False
        self.cancel_unsignalled_back_closes(app["app_id"])
        if not self.suppress_osk and app.get("keyboard", False):
            self.keyboard()
        return True

    def close_windows(self, tree, app_id):
        ids = list(dict.fromkeys(windows(tree, app_id)))
        return not ids or self.command("; ".join(f"[con_id={i}] kill" for i in ids))

    def quit_app(self, app):
        if self.stopping.is_set():
            return False
        app_id = app["app_id"]
        tree = self.checked_tree()
        if tree is None or app_id in self.closing:
            return False
        if not list(windows(tree, app_id)) and not self.owned.get(app_id):
            return False
        self.pending.pop(app_id, None)
        self.pending_apps.pop(app_id, None)
        self.foreground_until.pop(app_id, None)
        ok = self.close_windows(tree, app_id)
        if ok:
            self.closing[app_id] = self.clock()
            self.settle_close(app_id)
        return ok

    def settle_close(self, app_id):
        # Close is asynchronous on Wayland. This runs only on the serial worker;
        # give clients up to 800 ms, with interruptible pauses, to unmap.
        for _ in range(4):
            if self.stopping.is_set():
                return
            self.sleep(.2)
            after = self.checked_tree()
            if after is None:
                return
            self.return_home(after)
            self.advance_closing(after)
            if not list(windows(after, app_id)):
                return

    def signal_owned(self, app_id, force=False):
        # Popen objects are created/reaped only by this serial worker.
        # poll before signalling, never enumerate or signal foreign PIDs,
        # process groups, delegated daemons, or guessed descendants.
        for child in self.owned.get(app_id, []):
            if child in self.children and child.poll() is None:
                try:
                    (child.kill if force else child.terminate)()
                except OSError:
                    self.log("Завершення: сигнал власному процесу не доставлено")

    def force_app(self, app):
        if self.stopping.is_set():
            return False
        app_id = app["app_id"]
        started = self.closing.get(app_id)
        if started is None or self.clock() - started < 5 or app_id in self.forcing:
            return False
        tree = self.checked_tree()
        if tree is None:
            return False
        self.reap()
        self.advance_closing(tree)
        if app_id not in self.closing:
            return False
        self.close_windows(tree, app_id)  # foreign windows: close request only
        if self.owned.get(app_id):
            self.signal_owned(app_id)
            self.forcing[app_id] = self.clock() + 2
        self.settle_close(app_id)
        return True

    def advance_closing(self, tree):
        for app_id, deadline in list(self.forcing.items()):
            if deadline is not None and self.clock() >= deadline:
                self.signal_owned(app_id, force=True)
                self.forcing[app_id] = None
        self.reap()
        for app_id in list(self.closing):
            if not list(windows(tree, app_id)) and not self.owned.get(app_id):
                self.closing.pop(app_id, None)
                self.forcing.pop(app_id, None)

    def advance_back_closes(self, tree):
        for pid, close in list(self.back_closes.items()):
            if close.advance(self, tree):
                del self.back_closes[pid]

    def cancel_unsignalled_back_closes(self, app_id):
        for pid, close in list(self.back_closes.items()):
            if close.target.app == app_id and not close.sent:
                del self.back_closes[pid]

    def begin_launch(self, app):
        """GUI path: start once, leave mapping/late placement to the observer."""
        if self.stopping.is_set():
            return False
        return self._launch(app, wait=False)

    def repeat_open(self, app):
        if self.stopping.is_set() or self.power_menu_active:
            return False
        if app["app_id"] in self.pending:
            self.foreground_until[app["app_id"]] = self.clock() + self.opening_s
        return self.focus_existing(app)

    def focus_existing(self, app):
        """A running-only Dock tile must never launch after a stale snapshot."""
        if self.stopping.is_set() or self.power_menu_active:
            return False
        self.expire_pending()
        ok, con_id = self.find(app["app_id"])
        if not ok or con_id is None:
            return False
        app_id = app["app_id"]
        if app_id in self.pending:
            if not self.place(con_id, workspace_name(app_workspace(app))):
                return False
            self.pending.pop(app_id, None)
            self.pending_apps.pop(app_id, None)
            self.foreground_until.pop(app_id, None)
        elif not self._focus_app(f"[con_id={con_id}] focus"):
            return False
        self.cancel_unsignalled_back_closes(app_id)
        self.closing.pop(app_id, None)
        self.forcing.pop(app_id, None)
        if not self.suppress_osk and app.get("keyboard", False) and not self.stopping.is_set():
            self.keyboard()
        return True

    def stop(self):
        self.stopping.set()

    def launch(self, app):
        if self.stopping.is_set() or self.power_menu_active:
            return False
        result = self._launch(app)
        if not result and not self.stopping.is_set():
            self.switch_home()
        return result

    def _launch(self, app, wait=True):
        if self.power_menu_active:
            return False
        self.reap()
        self.expire_pending()
        app_id = app["app_id"]
        if app_id in self.closing:
            return self.focus_existing(app)
        ok, con_id = self.find(app_id)
        if not ok:
            return False
        if con_id is not None:
            # A late-mapped window from our own launch still needs placement.
            if app_id in self.pending:
                if not self.place(con_id, workspace_name(app_workspace(app))):
                    return False
                self.pending.pop(app_id, None)
                self.pending_apps.pop(app_id, None)
                self.foreground_until.pop(app_id, None)
            elif not self._focus_app(f"[con_id={con_id}] focus"):
                return False
            self.cancel_unsignalled_back_closes(app_id)
            if not self.suppress_osk and app.get("keyboard", False):
                self.keyboard()
            return True

        previous = self.pending.get(app_id)
        if previous is not None:
            child, until = previous
            code = child.poll()
            if code in (None, 0) and self.clock() < until:
                if not wait:
                    self.foreground_until[app_id] = self.clock() + self.opening_s
                self.log("Запуск: очікуємо вікно програми")
                return False
            self.pending.pop(app_id, None)
            self.pending_apps.pop(app_id, None)

        # The command and its arguments never pass through either Python's
        # shell=True or sway's shell-based exec command. Sway controls the
        # workspace and the actual mapped container by its numeric ID.
        try:
            executable = self.which(app["command"][0])
            if executable is None:
                self.log("Помилка запуску: програму не знайдено")
                return False
            target = workspace_name(app_workspace(app))
            child = self.spawn([executable, *app["command"][1:]],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, start_new_session=True,
                               shell=False)
        except (OSError, ValueError, subprocess.SubprocessError):
            self.log("Помилка запуску: не вдалося запустити програму")
            return False
        self.children.append(child)
        self.owned.setdefault(app_id, []).append(child)
        self.pending[app_id] = (child, self.clock() + self.grace_s)
        self.pending_apps[app_id] = deepcopy(app)
        deadline = self.clock() + self.opening_s
        if not wait:
            self.foreground_until[app_id] = deadline
            return True
        while not self.stopping.is_set():
            code = child.poll()
            if code is not None and code != 0:
                self.pending.pop(app_id, None)
                self.pending_apps.pop(app_id, None)
                self.reap()
                self.log(f"Помилка запуску: процес завершився з кодом {code}")
                return False
            ok, con_id = self.find(app_id)
            if not ok:
                return False
            if con_id is not None:
                # A compositor may map an application after focus changed.
                # Explicitly place the new container on its own workspace.
                if not self.place(con_id, target):
                    return False
                self.pending.pop(app_id, None)
                self.pending_apps.pop(app_id, None)
                if not self.suppress_osk and app.get("keyboard", False):
                    self.keyboard()
                return True
            remaining = deadline - self.clock()
            if remaining <= 0:
                self.log("Запуск: вікно програми ще не з’явилося")
                return False
            self.sleep(min(.2, remaining))
        return False
