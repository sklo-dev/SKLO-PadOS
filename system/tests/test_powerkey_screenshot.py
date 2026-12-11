# SPDX-License-Identifier: GPL-2.0-or-later
import unittest
from unittest.mock import patch
from test_powerkey_shell import pk

P, V, D = pk.KEY_POWER, pk.KEY_VOLUP, pk.KEY_VOLDOWN


class ScreenshotChordTests(unittest.TestCase):
    def test_both_orders_consume_releases(self):
        for first, second in [(P,V),(V,P)]:
            with self.subTest(first=first):
                chord = pk.ScreenshotChord()
                self.assertEqual(chord.feed(first,1,1,True), "normal" if first==P else "defer")
                self.assertFalse(chord.flush(1.2))
                self.assertEqual(chord.feed(second,1,1.2,True), "screenshot")
                self.assertFalse(chord.flush(3))
                self.assertEqual(chord.feed(second,2,3,True), "swallow")
                self.assertEqual(chord.feed(first,0,3.1,True), "swallow")
                self.assertEqual(chord.feed(second,0,3.2,True), "swallow")
                self.assertEqual(chord.feed(P,1,4,True), "normal")
                self.assertEqual(chord.feed(P,0,4.1,True), "normal")

    def test_exact_deadline_and_repress_while_other_held(self):
        c = pk.ScreenshotChord()
        self.assertEqual(c.feed(V,1,1,True), "defer")
        self.assertFalse(c.flush(1.3))
        self.assertEqual(c.feed(P,1,1.3,True), "screenshot")
        self.assertEqual(c.feed(P,0,1.4,True), "swallow")
        self.assertEqual(c.feed(P,1,1.5,True), "swallow")
        self.assertEqual(c.feed(V,0,1.6,True), "swallow")
        self.assertEqual(c.feed(P,0,1.7,True), "swallow")
        self.assertEqual(c.feed(P,1,2,True), "normal")

    def test_non_graphical_candidate_replays_volume_before_power(self):
        c = pk.ScreenshotChord()
        self.assertEqual(c.feed(V,1,1,True), "defer")
        self.assertEqual(c.feed(P,1,1.2,True,lambda:False), "volume-power")
        self.assertFalse(c.flush(2))
        self.assertEqual(c.feed(P,0,2,True), "normal")

    def test_late_power_and_separate_taps(self):
        c = pk.ScreenshotChord()
        self.assertEqual(c.feed(V,1,1,True), "defer")
        self.assertTrue(c.flush(1.31))
        self.assertEqual(c.feed(P,1,1.4,True), "normal")
        self.assertEqual(c.feed(V,0,1.5,True), "normal")
        self.assertEqual(c.feed(P,0,1.6,True), "normal")
        self.assertEqual(c.feed(V,1,2,True), "defer")
        self.assertEqual(c.feed(V,0,2.1,True), "volume")
        self.assertFalse(c.flush(3))
        self.assertEqual(c.feed(P,1,3,True), "normal")
        self.assertEqual(c.feed(P,0,5,True), "normal")

    def test_late_volume_and_disabled(self):
        c = pk.ScreenshotChord()
        self.assertEqual(c.feed(P,1,1,True), "normal")
        self.assertEqual(c.feed(V,1,1.31,True), "normal")
        self.assertEqual(c.feed(D,1,1.4,True), "normal")
        c.reset()
        self.assertEqual(c.feed(P,1,2,False), "normal")
        self.assertEqual(c.feed(V,1,2.1,False), "normal")
        self.assertFalse(c.flush(3))

    def test_event_uses_separate_filename(self):
        with patch.object(pk, "_publish_key_event", return_value=True) as publish:
            self.assertTrue(pk.publish_screenshot())
            publish.assert_called_once_with("screenshot", "screenshot")
