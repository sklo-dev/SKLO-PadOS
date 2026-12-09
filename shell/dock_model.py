# SPDX-License-Identifier: GPL-2.0-or-later
"""Stable running application order from successive sway snapshots."""
from launcher import windows


class RunningOrder:
    def __init__(self, app_ids):
        self.app_ids = tuple(dict.fromkeys(app_ids))
        self.ids = []

    def update(self, tree):
        # Keep previous order across focus/workspace changes. A snapshot
        # cannot establish exact launch time for windows between samples.
        # Container ID is a deterministic tie breaker, not a timestamp.
        found = {}
        for app_id in self.app_ids:
            ids = list(windows(tree, app_id))
            if ids:
                found[app_id] = min(ids)
        self.ids = [app_id for app_id in self.ids if app_id in found]
        self.ids.extend(sorted((i for i in found if i not in self.ids),
                               key=lambda i: (found[i], i)))
        return list(self.ids)


def dock_entries(config, running_ids):
    """Pinned first, at most five apps in total, then running unpinned."""
    pinned = config["dock"]["apps"]
    by_id = {a["app_id"]: a for a in config["apps"]}
    pinned_ids = {a["app_id"] for a in pinned}
    running = set(running_ids)
    extra = [by_id[i] for i in dict.fromkeys(running_ids)
             if i in by_id and i not in pinned_ids][:max(0, 5-len(pinned))]
    return {
        "items": [dict(a, running=a["app_id"] in running) for a in pinned+extra],
        "pinnedCount": len(pinned),
        "hasExtra": bool(extra),
    }


def menu_entries(app_id, *, pinned, running, windows=(), state="", can_pin=True, pin_count=0, include_open=False):
    """Pure menu model; all IDs are opaque strings until validated by Launcher."""
    if not app_id:  # the app-grid button has no application context menu
        return []
    rows = []
    def add(action, label, enabled=True, con_id=""):
        rows.append(dict(action=action, label=label, enabled=enabled, conId=con_id))
    if len(windows) > 1:
        for window in windows:
            add("focus", window["title"], True, str(window["id"]))
    if (include_open or not running) and state not in ("opening", "closing", "force", "forcing"):
        add("open", "Відкрити")
    if state == "opening":
        add("wait", "Відкривається…", False)
    if pinned:
        add("pin", "Прибрати з Dock", can_pin)
    elif not can_pin:
        add("pin", "Додати в Dock — недоступно", False)
    else:
        add("pin", "Додати в Dock" if pin_count < 5 else "Dock заповнений (5)", pin_count < 5)
    if state in ("closing", "forcing"):
        add("wait", "Завершується…", False)
    elif state == "force":
        add("force", "Завершити примусово")
    elif running:
        add("close", "Завершити")
    return rows


def decorated_dock(config, running_ids, snapshot=None, pin_count=None, *, builtin_tiles=(), include_open=False):
    snapshot = snapshot or {}
    states = snapshot.get("states", {})
    windows_by_app = snapshot.get("windows", {})
    # Keep an unpinned app visible during its pending open/close even if its
    # last window has disappeared, subject to the existing five-tile limit.
    ids = list(dict.fromkeys([*running_ids, *states]))
    model = dock_entries(config, ids)
    pinned = {a["app_id"] for a in config["dock"]["apps"]}
    allowed = {a["app_id"] for a in [*config["apps"], *builtin_tiles]}
    count = len(pinned) if pin_count is None else pin_count
    for item in model["items"]:
        app_id = item["app_id"]
        item["running"] = app_id in running_ids
        item["state"] = states.get(app_id, "")
        item["menu"] = menu_entries(app_id, pinned=app_id in pinned,
                                    running=item["running"], windows=windows_by_app.get(app_id, []),
                                    state=item["state"], can_pin=app_id in allowed, pin_count=count, include_open=include_open)
    return model

def app_menus(config, running_ids, snapshot=None, *, builtin_tiles=()):
    """All catalog entries, including running apps outside the visible Dock."""
    snapshot = snapshot or {}
    pinned = {a["app_id"] for a in config["dock"]["apps"]}
    running = set(running_ids)
    states, windows = snapshot.get("states", {}), snapshot.get("windows", {})
    return {a["app_id"]: dict(a, menu=menu_entries(
        a["app_id"], pinned=a["app_id"] in pinned, running=a["app_id"] in running,
        windows=windows.get(a["app_id"], []), state=states.get(a["app_id"], ""),
        pin_count=len(pinned), include_open=True))
        for a in [*config["apps"], *builtin_tiles]}
