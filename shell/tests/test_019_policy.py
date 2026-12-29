# SPDX-License-Identifier: GPL-2.0-or-later
"""019: pure timing, memory labels, safe window identity and popup decisions."""
import os
import tempfile
import unittest
from pathlib import Path
from switcher_policy import predominantly_swapped, switcher_rows, target_window, ChromePopups, popup_command


def window(ident, pid=999999, app="google-chrome", geometry=(400, 300), **extra):
    return {"id":ident, "pid":pid, "app_id":app, "shell":"xdg_shell",
            "fullscreen_mode":0, "geometry":{"width":geometry[0],"height":geometry[1]},
            "rect":{"width":768,"height":800},
            **extra}


def tree(*wins, width=768, height=800, floating=()):
    return {"type":"root","nodes":[{"type":"workspace","name":"Chrome",
            "rect":{"width":width,"height":height},"nodes":list(wins),
            "floating_nodes":list(floating)}]}


class SwitcherPolicyTests(unittest.TestCase):
    def test_swap_thresholds_and_missing_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/"999999";folder.mkdir()
            path=folder/"status"
            self.assertFalse(predominantly_swapped(999999,tmp))
            for rss,swap,expected in ((65535,65536,True),(65536,65536,False),(1,65535,False),(100000,120000,True)):
                path.write_text(f"VmRSS:  {rss} kB\nVmSwap: {swap} kB\n")
                self.assertEqual(predominantly_swapped(999999,tmp,browser=True),expected)
            path.write_text("VmRSS: 12000 kB\nVmSwap: 16384 kB\n")
            self.assertTrue(predominantly_swapped(999999,tmp))
            self.assertFalse(predominantly_swapped(999999,tmp,browser=True))
            path.write_text("VmRSS: 1 kB\nVmSwap: 99999 kB\nVmSwap: 0 kB\n")
            self.assertFalse(predominantly_swapped(999999,tmp))

    def test_rows_include_floating_and_reject_stale_identity(self):
        app={"name":"Chrome","icon":"google-chrome","color":"#fff"}
        a=window(11)
        b=window(12,focused=True)
        other=window(13,app="not-configured")
        notice=window(14,window_type="notification")
        own=window(15,pid=os.getpid())
        with tempfile.TemporaryDirectory() as tmp:
            proc=Path(tmp)/"999999";proc.mkdir()
            (proc/"status").write_text("VmRSS: 10000 kB\nVmSwap: 70000 kB\n")
            rows=switcher_rows(tree(a,other,notice,own,floating=[b]),{"google-chrome":app},tmp)
            self.assertEqual([r["conId"] for r in rows],["12","11"])
            self.assertTrue(all(r["slow"] for r in rows))
            self.assertEqual(target_window(tree(a,b),rows[0]),b)
            self.assertIsNone(target_window(tree(a,window(12,pid=999998)),rows[0]))
            self.assertIsNone(target_window(tree(a,window(12,app="different")),rows[0]))

    def test_maximum_rows(self):
        app={"name":"Chrome","icon":"google-chrome","color":"#fff"}
        with tempfile.TemporaryDirectory() as tmp:
            rows=switcher_rows(tree(*(window(n) for n in range(1,70))),{"google-chrome":app},tmp)
            self.assertEqual(len(rows),50)


class PopupTests(unittest.TestCase):
    def test_first_and_existing_windows_not_reclassified(self):
        p=ChromePopups();a=window(1);b=window(2)
        self.assertEqual(p.observe(tree(a,b)),[])
        self.assertEqual(p.observe(tree(a,b)),[])
        self.assertEqual(p.observe(tree(window(3))),[])

    def test_only_small_native_new_tiled_window(self):
        p=ChromePopups();a=window(1)
        p.observe(tree(a))
        b=window(2)
        wide=window(3,geometry=(760,300))
        normal=window(4,geometry=(768,800))
        unknown=window(5,geometry=(0,0))
        floating=window(6)
        fullscreen=window(7,fullscreen_mode=1)
        xwayland=window(8,shell="xwayland")
        notice=window(9,window_type="notification")
        actual=p.observe(tree(a,b,wide,normal,unknown,fullscreen,xwayland,notice,floating=[floating]))
        self.assertEqual(actual,[(2,400,300)])
        self.assertEqual(p.observe(tree(a,b)),[])

    def test_respect_keyboard_reduced_workspace_and_exact_command(self):
        p=ChromePopups();a=window(1)
        p.observe(tree(a,height=500))
        self.assertEqual(p.observe(tree(a,window(2,geometry=(400,450)),height=500)),[])
        self.assertEqual(p.observe(tree(a,window(3,geometry=(400,350)),height=500)),[(3,400,350)])
        self.assertEqual(popup_command(3,400,350),
            "[con_id=3] fullscreen disable; [con_id=3] floating enable; [con_id=3] resize set width 400 px height 350 px; [con_id=3] move position center")

    def test_third_tiled_window_keeps_its_layout(self):
        popups = ChromePopups()
        first = window(1, geometry=(768, 497), rect={"width": 768, "height": 497})
        second = window(2, geometry=(384, 497), rect={"width": 384, "height": 497})
        popups.observe(tree(first, second, height=994))
        for ident, size in enumerate(((384, 497), (388, 493)), start=3):
            third = window(ident, geometry=size, rect={"width": 384, "height": 497})
            self.assertEqual(popups.observe(tree(first, second, third, height=994)), [])

    def test_rechecks_geometry_after_first_commit(self):
        popups = ChromePopups()
        first = window(1)
        popups.observe(tree(first))
        unmapped_size = tree(first, window(2, geometry=(0, 0)))
        self.assertEqual(popups.observe(unmapped_size), [])
        self.assertNotIn(2, popups.known)
        self.assertTrue(popups.retry_soon)
        self.assertEqual(popups.observe(unmapped_size), [])
        self.assertFalse(popups.retry_soon)
        self.assertEqual(popups.observe(tree(first, window(2))), [(2, 400, 300)])
