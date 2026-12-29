# SPDX-License-Identifier: GPL-2.0-or-later
"""019: duplicate swipe suppression at the dispatch boundary."""
import unittest
from test_gestures import g, Fixture


class SwipeGuardTests(unittest.TestCase):
    def test_pairs_145_and_240_ms(self):
        for delta in (145, 240):
            with self.subTest(delta=delta):
                guard = g.SwipeGuard()
                self.assertTrue(guard.accept(1_000_000))
                self.assertFalse(guard.accept(1_000_000+delta*1000))
                self.assertTrue(guard.accept(1_350_000))

    def test_only_one_dispatch_for_two_complete_cycles(self):
        for gap in (145,240):
            f=Fixture()
            points=[(550+i*120,650+i*80) for i in range(3)]
            ends=[(x-300,y) for x,y in points]
            f.down(0,points);f.move(100,ends);f.up(150,[0,1,2])
            start=150+gap-100
            f.down(start,points);f.move(start+75,ends);f.up(start+100,[0,1,2])
            self.assertEqual(f.commands,["workspace next_on_output"])
            f.down(1000,points);f.move(1100,ends);f.up(1150,[0,1,2])
            self.assertEqual(f.commands,["workspace next_on_output"]*2)

    def test_no_default_swipes(self):
        self.assertFalse(g.GESTURE_DEFAULTS["swipe3_left"])
        self.assertFalse(g.GESTURE_DEFAULTS["swipe3_right"])

    def test_long_single_touch_not_injected_without_input_cancellation(self):
        f=Fixture()
        f.down(0,[(384,512)])
        f.up(650,[0])
        self.assertEqual(f.calls,[])
