# SPDX-License-Identifier: GPL-2.0-or-later
"""Running order, overflow, live calendar, and serialized sway observation."""
from copy import deepcopy
from datetime import datetime, timedelta
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SHELL=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SHELL))
from dock_model import RunningOrder,dock_entries
from sources import clock_data
from main import validate_config
from test_launcher import Fixture, TERM, FILES, tree

CONFIG=json.loads((SHELL/"config/shell.example.json").read_text())


def extended(n=6):
    config=deepcopy(CONFIG)
    config["apps"] += [dict(FILES,name=f"Test {i}",app_id=f"app{i}") for i in range(n)]
    return config


class DockTests(unittest.TestCase):
    def test_zero_and_pinned_running_no_separator(self):
        for ids in ([],["qterminal"],["qterminal","pcmanfm-qt"]):
            model=dock_entries(CONFIG,ids)
            self.assertEqual(len(model["items"]),2)
            self.assertFalse(model["hasExtra"])
            self.assertEqual([a["running"] for a in model["items"]],
                             [a["app_id"] in ids for a in model["items"]])
            self.assertEqual(model["pinnedCount"],2)

    def test_order_and_three_running(self):
        c=extended()
        m=dock_entries(c,["app2","qterminal","app1","unknown","app2"])
        self.assertEqual([a["app_id"] for a in m["items"]],["qterminal","pcmanfm-qt","app2","app1"])
        self.assertEqual([a["running"] for a in m["items"]],[True,False,True,True])
        self.assertTrue(m["hasExtra"])

    def test_overflow_and_empty_pinned(self):
        c=extended()
        m=dock_entries(c,["app4","app2","app1","app3","app0"])
        self.assertEqual([a["app_id"] for a in m["items"]][-3:],["app4","app2","app1"])
        self.assertEqual(len(m["items"]),5)
        c["dock"]["apps"]=[]
        self.assertEqual(len(dock_entries(c,["app4","app2","app1","app3","app0","app5"])["items"]),5)
        self.assertFalse(dock_entries(c,[])["hasExtra"])
        c["dock"]["apps"]=c["apps"][:5]
        self.assertFalse(dock_entries(c,["app5"])["hasExtra"])

    def test_window_snapshots_stable_order_and_removal(self):
        o=RunningOrder(["qterminal","pcmanfm-qt","other"])
        self.assertEqual(o.update(tree()),[])
        self.assertEqual(o.update(tree((9,"other"),(8,"qterminal"),(7,"unknown"))),["qterminal","other"])
        self.assertEqual(o.update(tree((11,"pcmanfm-qt"),(9,"other"),(8,"qterminal"))),
                         ["qterminal","other","pcmanfm-qt"])
        self.assertEqual(o.update(tree((11,"pcmanfm-qt"),(9,"other"))),["other","pcmanfm-qt"])
        self.assertEqual(o.update(tree((11,"pcmanfm-qt"),(9,"other"),(20,"qterminal"))),
                         ["other","pcmanfm-qt","qterminal"])


class ObservationTests(unittest.TestCase):
    def test_snapshot_error_preserves_order_and_stop_no_ipc(self):
        f=Fixture([tree((42,"qterminal")),tree()])
        order=RunningOrder(["qterminal"])
        self.assertEqual(f.launcher.observe(order),["qterminal"])
        f.fail="ipc"
        self.assertIsNone(f.launcher.observe(order))
        self.assertIsNone(f.launcher.observe(order))
        self.assertEqual(order.ids,["qterminal"])
        self.assertEqual(sum("Спостереження" in m for m in f.logs),1)
        f.fail=None
        self.assertEqual(f.launcher.observe(order),[])
        count=len(f.calls)
        f.launcher.stop()
        self.assertIsNone(f.launcher.observe(order))
        self.assertEqual(len(f.calls),count)

    def test_late_window_is_placed_without_second_tap(self):
        f=Fixture([tree()])
        f.launcher.opening_s=0
        self.assertFalse(f.launcher.launch(TERM))
        f.now=59  # late window inside the bounded 60-second intent
        f.trees=[tree((42,"qterminal"))]
        order=RunningOrder(["qterminal"])
        self.assertEqual(f.launcher.observe(order),["qterminal"])
        self.assertEqual(f.commands[-1],
            '[con_id=42] move container to workspace "Термінал"; [con_id=42] border none; [con_id=42] fullscreen enable')
        self.assertNotIn("qterminal",f.launcher.pending)
        self.assertFalse(any(c[0]=="dbus-send" for c in f.calls))
        self.assertTrue(f.launcher.focus_existing(TERM))
        self.assertEqual(f.calls[-1][0],"dbus-send")
        f.spawn.assert_called_once()

    def test_late_focused_window_keeps_focus_and_keyboard(self):
        f=Fixture([tree()])
        f.launcher.opening_s=0
        self.assertFalse(f.launcher.launch(TERM))
        snapshot=tree((42,"qterminal"))
        snapshot["nodes"][0]["floating_nodes"][0]["focused"]=True
        f.trees=[snapshot]
        self.assertEqual(f.launcher.observe(RunningOrder(["qterminal"])),["qterminal"])
        self.assertTrue(f.commands[-1].endswith("[con_id=42] focus"))
        self.assertEqual(f.calls[-1][0],"dbus-send")

    def test_pending_crash_limit_and_failed_placement(self):
        for code in (None, 0, 7):
            for mapped in (False, True):
                with self.subTest(code=code,mapped=mapped):
                    f=Fixture([tree()]);f.launcher.opening_s=0
                    f.launcher.launch(TERM)
                    f.child.poll.return_value=code
                    if mapped:
                        f.trees=[tree((42,"qterminal"))]
                        f.fail="command"
                    f.now=59
                    f.launcher.observe(RunningOrder(["qterminal"]))
                    if code in (None, 0):
                        self.assertIn("qterminal",f.launcher.pending)
                    f.now=60
                    before=len(f.commands)
                    f.launcher.observe(RunningOrder(["qterminal"]))
                    f.launcher.observe(RunningOrder(["qterminal"]))
                    self.assertEqual(len(f.commands),before)
                    self.assertFalse(f.launcher.pending)
                    self.assertFalse(f.launcher.pending_apps)
                    self.assertTrue(any("очікування вікна завершено" in m for m in f.logs))

    def test_expiry_during_ipc_outage(self):
        f=Fixture([tree()]);f.launcher.opening_s=0
        f.launcher.launch(TERM)
        f.now=60;f.fail="ipc"
        f.launcher.observe(RunningOrder(["qterminal"]))
        self.assertFalse(f.launcher.pending)

    def test_own_pid_never_matches_dock_focus_or_placement(self):
        import os
        f=Fixture([tree((42,"qterminal"))])
        f.trees[0]["nodes"][0]["floating_nodes"][0]["pid"]=os.getpid()
        self.assertEqual(f.launcher.observe(RunningOrder(["qterminal"])),[])
        self.assertFalse(f.launcher.focus_existing(TERM))
        self.assertFalse(f.commands)

    def test_manual_window_not_moved_and_stale_extra_not_spawned(self):
        f=Fixture([tree((51,"pcmanfm-qt")),tree()])
        order=RunningOrder(["pcmanfm-qt"])
        self.assertEqual(f.launcher.observe(order),["pcmanfm-qt"])
        self.assertEqual(f.commands,[])
        self.assertFalse(f.launcher.focus_existing(FILES))
        f.spawn.assert_not_called()


class CalendarTests(unittest.TestCase):
    def test_all_months_and_weekdays(self):
        months="Січень Лютий Березень Квітень Травень Червень Липень Серпень Вересень Жовтень Листопад Грудень".split()
        for i,name in enumerate(months,1):
            self.assertEqual(clock_data(datetime(2026,i,1))["today"]["month"],name)
        days=("Понеділок","Вівторок","Середа","Четвер","П’ятниця","Субота","Неділя")
        for i,day in enumerate(days):
            now=datetime(2026,1,5)+timedelta(days=i)
            self.assertEqual(clock_data(now)["today"],dict(day=str(5+i),month="Січень",weekday=day))

    def test_midnight_and_legacy_fields(self):
        self.assertEqual(clock_data(datetime(2026,12,31,23,59,59))["today"],
                         dict(day="31",month="Грудень",weekday="Четвер"))
        self.assertEqual(clock_data(datetime(2027,1,1))["today"],
                         dict(day="1",month="Січень",weekday="П’ятниця"))
        c=deepcopy(CONFIG)
        c["today"].update(day="1",month="Грудень",weekday="Вівторок")
        with patch("sys.stderr",new_callable=io.StringIO) as log:
            actual=validate_config(c)
        self.assertEqual(actual["today"],CONFIG["today"])
        self.assertIn("ігноруються",log.getvalue())
        self.assertIn("day",c["today"])


if __name__=="__main__":
    unittest.main()
