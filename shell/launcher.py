# SPDX-License-Identifier: GPL-2.0-or-later
"""Local sway IPC and argv-only application launching; no Qt dependency."""
import json
import os
import shutil
import subprocess
import sys
import time
import threading
from copy import deepcopy

from sway_ipc import request, GET_TREE, RUN_COMMAND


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


def matching_windows(tree, app_id):
    """Walk both tiled and floating nodes; match exact Wayland app_id."""
    if not isinstance(tree, dict):
        return
    con_id = tree.get("id")
    if (tree.get("pid") != os.getpid() and tree.get("app_id") == app_id
            and type(con_id) is int and con_id > 0):
        yield tree
    for key in ("nodes", "floating_nodes"):
        children = tree.get(key, [])
        if isinstance(children, list):
            for child in children:
                yield from matching_windows(child, app_id)


def windows(tree, app_id):
    for node in matching_windows(tree, app_id):
        yield node["id"]


def workspace_name(name):
    # Sway command language, not shell quoting. Quote separators and escape
    # embedded quotes/backslashes. Reserved names are rejected by validate_config.
    return json.dumps(name, ensure_ascii=False)


class Launcher:
    def __init__(self, run=subprocess.run, spawn=subprocess.Popen,
                 which=shutil.which, clock=time.monotonic, sleep=None,
                 log=lambda message: print(message, file=sys.stderr), ipc_request=request):
        self.run, self.spawn, self.which = run, spawn, which
        self.ipc_request = ipc_request
        self.last_ipc_error = False
        self.clock, self.log = clock, log
        self.stopping = threading.Event()
        self.sleep = sleep if sleep is not None else self.stopping.wait
        self.children = []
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

    def keyboard(self):
        try:
            result = self.run(["dbus-send", "--session", "--print-reply", "--reply-timeout=2000",
                               "--dest=sm.puri.OSK0", "/sm/puri/OSK0",
                               "sm.puri.OSK0.SetVisible", "boolean:true"],
                              capture_output=True, text=True, timeout=3, check=False)
            if result.returncode:
                raise ValueError
        except (OSError, ValueError, subprocess.SubprocessError):
            self.log("Помилка запуску: екранна клавіатура недоступна")

    def reap(self):
        self.children[:] = [child for child in self.children if child.poll() is None]

    def place(self, con_id, target):
        criteria = f"[con_id={con_id}]"
        return self.command(f"{criteria} move container to workspace {target}; "
                            f"{criteria} border none; "
                            f"{criteria} fullscreen enable; {criteria} focus")

    def expire_pending(self):
        for app_id, (child, until) in list(self.pending.items()):
            if child.poll() not in (None, 0) or self.clock() >= until:
                self.pending.pop(app_id, None)
                self.pending_apps.pop(app_id, None)
                self.log("Запуск: очікування вікна завершено (процес або ліміт 60 с)")

    def observe(self, order):
        """One bounded snapshot on the launch worker; preserve state on IPC error."""
        if self.stopping.is_set():
            return None
        self.reap()
        self.expire_pending()
        tree = self.ipc(["-t", "get_tree"], quiet=True)
        if not isinstance(tree, dict) or tree.get("type") != "root" or not isinstance(tree.get("nodes"), list):
            if not self.last_observation_error:
                self.log("Спостереження: дерево вікон sway недоступне")
            self.last_observation_error = True
            return None
        self.last_observation_error = False
        self.expire_pending()
        for app_id, (child, until) in list(self.pending.items()):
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
                target = workspace_name(app["name"])
                focused = node.get("focused") is True
                if focused:
                    placed = self.place(con_id, target)
                else:
                    placed = self.command(f"{criteria} move container to workspace {target}; "
                                          f"{criteria} border none; {criteria} fullscreen enable")
                if placed:
                    self.pending.pop(app_id, None)
                    self.pending_apps.pop(app_id, None)
                    if focused and app.get("keyboard", False) and not self.stopping.is_set():
                        self.keyboard()
        return order.update(tree)

    def focus_existing(self, app):
        """A running-only Dock tile must never launch after a stale snapshot."""
        if self.stopping.is_set():
            return False
        self.expire_pending()
        ok, con_id = self.find(app["app_id"])
        if not ok or con_id is None:
            return False
        app_id = app["app_id"]
        if app_id in self.pending:
            if not self.place(con_id, workspace_name(app["name"])):
                return False
            self.pending.pop(app_id, None)
            self.pending_apps.pop(app_id, None)
        elif not self.command(f"[con_id={con_id}] focus"):
            return False
        if app.get("keyboard", False) and not self.stopping.is_set():
            self.keyboard()
        return True

    def stop(self):
        self.stopping.set()

    def launch(self, app):
        if self.stopping.is_set():
            return False
        result = self._launch(app)
        if not result and not self.stopping.is_set():
            self.command('workspace "дім"')
        return result

    def _launch(self, app):
        self.reap()
        self.expire_pending()
        app_id = app["app_id"]
        ok, con_id = self.find(app_id)
        if not ok:
            return False
        if con_id is not None:
            # A late-mapped window from our own launch still needs placement.
            if app_id in self.pending:
                if not self.place(con_id, workspace_name(app["name"])):
                    return False
                self.pending.pop(app_id, None)
                self.pending_apps.pop(app_id, None)
            elif not self.command(f"[con_id={con_id}] focus"):
                return False
            if app.get("keyboard", False):
                self.keyboard()
            return True

        previous = self.pending.get(app_id)
        if previous is not None:
            child, until = previous
            code = child.poll()
            if code in (None, 0) and self.clock() < until:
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
            target = workspace_name(app["name"])
            child = self.spawn([executable, *app["command"][1:]],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, start_new_session=True,
                               shell=False)
        except (OSError, ValueError, subprocess.SubprocessError):
            self.log("Помилка запуску: не вдалося запустити програму")
            return False
        self.children.append(child)
        self.pending[app_id] = (child, self.clock() + self.grace_s)
        self.pending_apps[app_id] = deepcopy(app)
        deadline = self.clock() + self.opening_s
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
                if app.get("keyboard", False):
                    self.keyboard()
                return True
            remaining = deadline - self.clock()
            if remaining <= 0:
                self.log("Запуск: вікно програми ще не з’явилося")
                return False
            self.sleep(min(.2, remaining))
        return False
