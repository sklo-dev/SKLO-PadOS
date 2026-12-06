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
