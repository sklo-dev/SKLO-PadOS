# SPDX-License-Identifier: GPL-2.0-or-later
"""045b: persistent MRU independent from real running windows."""
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from dock_model import RunningOrder, dock_entries, decorated_dock, app_menus
from recent_apps import RecentApps, LIMIT


def tile(ident):
    return dict(app_id=ident, name=ident, icon="folder", color="#345663")


BUILTINS = [tile("sklo-notes"), tile("sklo-calculator"), tile("sklo-timer")]
EXTERNAL = ["pin", "browser", "editor", "files", "other"]
ALLOWED = EXTERNAL + [t["app_id"] for t in BUILTINS]


def config(pins=("pin",)):
    return {"apps": [tile(i) for i in EXTERNAL],
            "dock": {"apps": [tile(i) for i in pins]}}


def tree(*ids, focused=None):
    return {"nodes": [{"id": n+1, "app_id": i, "focused": i == focused,
                       "nodes": [], "floating_nodes": []} for n, i in enumerate(ids)]}


class RecentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/".config/sklo-shell/recent.json"
        self.logs = []
        self.recent = RecentApps(ALLOWED, self.path, self.logs.append)

    def test_order_deduplicate_and_persistence(self):
        m = self.recent
        changes = []
        m.changed = changes.append
        for ident in ("browser", "sklo-notes", "editor", "pin", "sklo-timer", "browser"):
            self.assertTrue(m.note(ident))
        self.assertEqual(m.ids, ["browser", "sklo-timer", "pin", "editor", "sklo-notes"])
        self.assertFalse(m.note("browser"))
        self.assertFalse(m.note("missing"))
        self.assertEqual(len(changes), 6)
        self.assertEqual(changes[0], ["browser"])
        self.assertEqual(RecentApps(ALLOWED, self.path).ids, m.ids)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)

    def test_three_extras_and_running_dots(self):
        recent = ["sklo-timer", "pin", "browser", "missing", "sklo-notes", "browser", "editor"]
        running = ["pin", "sklo-notes", "other"]
        model = dock_entries(config(), running, recent, builtin_tiles=BUILTINS)
        self.assertEqual([x["app_id"] for x in model["items"]],
                         ["pin", "sklo-timer", "browser", "sklo-notes"])
        self.assertEqual([x["running"] for x in model["items"]], [True, False, False, True])
        self.assertEqual(model["pinnedCount"], 1)
        self.assertTrue(model["hasExtra"])
        self.assertNotIn("other", model["recentIds"])
        pinned = dock_entries(config(("pin", "sklo-timer")), running, recent, builtin_tiles=BUILTINS)
        self.assertEqual([x["app_id"] for x in pinned["items"]],
                         ["pin", "sklo-timer", "browser", "sklo-notes", "editor"])
        self.assertFalse(dock_entries(config(), running, [], builtin_tiles=BUILTINS)["hasExtra"])

    def test_menu_for_recent_closed_and_running(self):
        snapshot = {"states": {"browser": "opening"}, "windows": {}}
        model = decorated_dock(config(), ["editor"], snapshot, builtin_tiles=BUILTINS,
                               recent_ids=["sklo-notes", "editor", "browser"], include_open=True)
        items = {x["app_id"]: x for x in model["items"]}
        def actions(ident):
            return [x["action"] for x in items[ident]["menu"]]
        self.assertEqual(actions("sklo-notes"), ["open", "pin", "forgetRecent"])
        self.assertIn("close", actions("editor"))
        self.assertIn("forgetRecent", actions("editor"))
        self.assertIn("wait", actions("browser"))
        self.assertNotIn("close", actions("browser"))
        self.assertFalse(items["browser"]["running"])
        self.assertNotIn("forgetRecent", actions("pin"))
        menus = app_menus(config(), ["editor"], builtin_tiles=BUILTINS)
        self.assertNotIn("forgetRecent", [x["action"] for x in menus["sklo-notes"]["menu"]])

    def test_remove_keeps_windows_and_backfills(self):
        m = self.recent
        m.note_many(["sklo-notes", "browser", "editor", "files", "pin"])
        self.assertTrue(m.remove("browser"))
        self.assertFalse(m.remove("browser"))
        model = decorated_dock(config(), ["browser"], builtin_tiles=BUILTINS, recent_ids=m.ids)
        self.assertEqual([x["app_id"] for x in model["items"]], ["pin", "sklo-notes", "editor", "files"])
        self.assertNotIn("browser", RecentApps(ALLOWED, self.path).ids)
        m.note("browser")
        self.assertEqual(m.ids[0], "browser")

    def test_snapshot_baseline_events_and_closed_builtin(self):
        m = self.recent
        m.note("sklo-notes")
        order = RunningOrder(EXTERNAL, recent=m)
        self.assertEqual(order.update(tree("browser", focused="browser")), ["browser"])
        self.assertEqual(m.ids, ["sklo-notes"])
        order.note_focus("browser")
        m.note("sklo-timer")
        order.update(tree("browser", focused="browser"))
        self.assertEqual(m.ids, ["sklo-timer", "browser", "sklo-notes"])
        m.remove("browser")
        order.update(tree("browser", focused="browser"))
        self.assertNotIn("browser", m.ids)
        order.update(tree())
        order.note_open("editor")
        order.update(tree("editor"))
        self.assertEqual(m.ids[0], "editor")
        order.update(tree())
        self.assertEqual(order.ids, [])
        self.assertIn("editor", m.ids)
        self.assertIn("sklo-timer", m.ids)
        order.note_focus("browser")
        self.assertEqual(m.ids[0], "browser")
        # A new snapshot is not a second focus event.
        m.remove("browser")
        order.update(tree("browser", focused="browser"))
        self.assertNotIn("browser", m.ids)
        # A missed actual event can be recovered after baseline.
        order.update(tree("browser", "files", focused="files"))
        self.assertEqual(m.ids[0], "files")
        order.update(tree("browser", "files", focused="browser"))
        self.assertEqual(m.ids[0], "browser")

    def test_limit_and_removed_from_configuration(self):
        allowed = [f"app{i}" for i in range(LIMIT+10)]
        m = RecentApps(allowed, self.path)
        m.note_many(allowed)
        self.assertEqual(len(m.ids), LIMIT)
        self.assertEqual(m.ids, allowed[:LIMIT])
        restored = RecentApps(allowed[1:], self.path)
        self.assertEqual(restored.ids, allowed[1:LIMIT])
        self.assertNotIn(allowed[0], restored.ids)
        restored.flush()
        self.assertNotIn(allowed[0], RecentApps(allowed, self.path).ids)

    def test_corrupt_file_and_atomic_failure(self):
        m = self.recent
        m.note("browser")
        for raw in ('{', '{"recent":["browser","browser"]}', '{"recent":[1]}',
                    '{"recent":[],"recent":[]}', '{"recent":[],"other":true}'):
            self.path.write_text(raw)
            self.logs.clear()
            self.assertEqual(RecentApps(ALLOWED, self.path, self.logs.append).ids, [])
            self.assertTrue(self.logs)
        m.note("editor")
        old = self.path.read_bytes()
        with patch("recent_apps.os.replace", side_effect=OSError("fixture failure")):
            m.note("files")
        self.assertEqual(self.path.read_bytes(), old)
        self.assertTrue(m.dirty)
        self.assertFalse(list(self.path.parent.glob(".recent-*")))
        m.flush()
        self.assertFalse(m.dirty)
        self.assertEqual(RecentApps(ALLOWED, self.path).ids, m.ids)

    def test_unsafe_history_file_not_followed(self):
        self.recent.note("browser")
        target = self.path.parent/"other.json"
        target.write_text('{"recent":["editor"]}')
        target.chmod(0o600)
        self.path.unlink()
        self.path.symlink_to(target)
        m = RecentApps(ALLOWED, self.path, self.logs.append)
        self.assertEqual(m.ids, [])
        m.note("files")
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(json.loads(target.read_text()), {"recent": ["editor"]})
        self.assertTrue(self.logs)


if __name__ == "__main__":
    unittest.main()
