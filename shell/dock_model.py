# SPDX-License-Identifier: GPL-2.0-or-later
"""Most-recent running applications from successive sway snapshots."""
from window_tree import matching_windows


class RunningOrder:
    def __init__(self, app_ids, recent=None):
        self.app_ids = tuple(dict.fromkeys(app_ids))
        self.ids = []
        self.focus_events = []
        self.recent = recent
        self.last_focused = None
        self.observed = False
        self.use_events = set()

    def note_focus(self, app_id):
        if app_id not in self.app_ids:
            return
        self.focus_events = [app_id] + [i for i in self.focus_events if i != app_id]
        if self.recent is not None:
            self.note_open(app_id)
            self.last_focused = app_id

    def note_open(self, app_id):
        if self.recent is not None and app_id in self.app_ids:
            self.use_events.add(app_id)
            self.recent.note(app_id)

    def update(self, tree):
        # Newly seen apps first, then retain previous recency. A focused
        # configured window is strongest evidence of recent use. Container
        # IDs only break ties for apps first seen in the same snapshot.
        found, focused = {}, []
        for app_id in self.app_ids:
            nodes = list(matching_windows(tree, app_id))
            if nodes:
                found[app_id] = max(n["id"] for n in nodes)
                if any(n.get("focused") is True for n in nodes):
                    focused.append(app_id)
        known = [i for i in self.ids if i in found]
        new = sorted((i for i in found if i not in known),
                     key=lambda i: (-found[i], i))
        if self.recent is not None:
            # The first snapshot is a baseline, not evidence that windows
            # were just opened. In particular it must not resurrect a forgotten
            # running app after the shell restarts. Subsequent snapshots cover
            # events missed during a subscription interruption.
            current = focused[0] if len(focused) == 1 else None
            additions = new if self.observed else []
            if self.observed and current is not None and current != self.last_focused:
                additions = [current] + [i for i in additions if i != current]
            # Already processed new/focus events must not be replayed by a poll.
            self.recent.note_many(i for i in additions if i not in self.use_events)
            self.use_events.clear()
            self.last_focused = current
            self.observed = True
        self.ids = new + known
        for app_id in reversed(self.focus_events):
            if app_id in self.ids:
                self.ids.remove(app_id)
                self.ids.insert(0, app_id)
        self.focus_events.clear()
        if len(focused) == 1:
            self.ids.remove(focused[0])
            self.ids.insert(0, focused[0])
        return list(self.ids)


def dock_entries(config, running_ids, recent_ids=None, *, builtin_tiles=()):
    """Five pins plus up to three recent unpinned apps; dots use running only.

    Callers without history (standalone fixtures) use the old running order.
    """
    pinned = config["dock"]["apps"][:5]
    by_id = {a["app_id"]: a for a in [*config["apps"], *builtin_tiles]}
    pinned_ids = {a["app_id"] for a in pinned}
    running = set(running_ids)
    recent = [i for i in dict.fromkeys(running_ids if recent_ids is None else recent_ids) if i in by_id]
    candidates = [dict(by_id[i], running=i in running) for i in recent]
    extra = [a for a in candidates if a["app_id"] not in pinned_ids][:3]
    return {
        "items": [dict(a, running=a["app_id"] in running) for a in pinned+extra],
        "pinnedCount": len(pinned),
        "hasExtra": bool(extra),
        "recentIds": recent,
        # QML needs candidates beyond three when a stored pin is visually
        # replaced by a built-in Files/Terminal tile.
        "recentItems": candidates,
        "recentMode": recent_ids is not None,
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


def decorated_dock(config, running_ids, snapshot=None, pin_count=None, *, builtin_tiles=(), include_open=False, recent_ids=None):
    snapshot = snapshot or {}
    states = snapshot.get("states", {})
    windows_by_app = snapshot.get("windows", {})
    # Pending state decorates a recent or pinned app; it does not invent a
    # recent use. Legacy running-only fixtures retain their previous behavior.
    ids = list(dict.fromkeys([*running_ids, *states]))
    model = dock_entries(config, ids, recent_ids, builtin_tiles=builtin_tiles)
    pinned = {a["app_id"] for a in config["dock"]["apps"]}
    allowed = {a["app_id"] for a in [*config["apps"], *builtin_tiles]}
    count = len(pinned) if pin_count is None else pin_count
    for item in [*model["items"], *model["recentItems"]]:
        app_id = item["app_id"]
        item["running"] = app_id in running_ids
        item["state"] = states.get(app_id, "")
        item["menu"] = menu_entries(app_id, pinned=app_id in pinned,
                                    running=item["running"], windows=windows_by_app.get(app_id, []),
                                    state=item["state"], can_pin=app_id in allowed, pin_count=count, include_open=include_open)
        if recent_ids is not None and app_id in model["recentIds"] and app_id not in pinned:
            item["menu"].append(dict(action="forgetRecent", label="Прибрати з нещодавніх", enabled=True, conId=""))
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
