# SPDX-License-Identifier: GPL-2.0-or-later
"""Notification state tests without Qt, Gio, a session bus or real time."""
import unittest
from notification_store import Store, RateLimited, LIMIT, MAX_SENDERS, RateLimit


class Notifications(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.signals = []
        self.store = Store(lambda *args: self.signals.append(args),
                           clock=lambda: self.now, wall=lambda: "12:34")

    def send(self, sender=":1.10", replaces=0, app="Chrome", title="Title",
             body="Body", actions=(), timeout=-1):
        return self.store.notify(sender, replaces, app, title, body, actions, timeout)

    def advance(self, seconds):
        self.now += seconds
        self.store.tick()

    def test_notify_banner_and_newest_first_queue(self):
        a, b = self.send(), self.send(title="Second")
        rows, banner = self.store.snapshot()
        self.assertEqual([x["id"] for x in rows], [b, a])
        self.assertEqual(banner["id"], a)
        self.assertEqual(banner["time"], "12:34")
        self.assertEqual(self.store.next_deadline(), self.now + 6)
        self.advance(5.9)
        self.assertEqual(self.store.snapshot()[1]["id"], a)
        self.advance(.1)
        self.assertEqual(self.signals, [])
        self.assertEqual(self.store.snapshot()[1]["id"], b)
        self.advance(6)
        rows, banner = self.store.snapshot()
        self.assertEqual([x["id"] for x in rows], [b, a])
        self.assertEqual(banner, {})
        self.assertIsNone(self.store.next_deadline())
        self.assertEqual(self.signals, [])
        self.assertTrue(self.store.ui("dismiss", b, rows[0]["revision"]))
        self.assertEqual(self.signals, [(":1.10", "NotificationClosed", b, 2)])

    def test_persistent_and_explicit_timeout(self):
        a = self.send(timeout=0)
        b = self.send(timeout=1000)
        self.advance(6)
        self.assertEqual(self.store.snapshot()[1]["id"], b)
        self.advance(1)
        self.assertEqual(self.signals, [(":1.10", "NotificationClosed", b, 1)])
        self.assertEqual([r["id"] for r in self.store.snapshot()[0]], [a])
        self.assertEqual(self.store.snapshot()[1], {})
        c = self.send(timeout=20000)
        self.advance(6)
        self.assertEqual(self.store.snapshot()[1], {})
        self.assertIn(c, self.store.entries)
        self.assertEqual(self.store.next_deadline(), self.now + 14)
        self.advance(14)
        self.assertNotIn(c, self.store.entries)
        self.assertIn(a, self.store.entries)

    def test_replaces_active_resets_expiration_and_stale_tap(self):
        ident = self.send()
        old = self.store.snapshot()[1]["revision"]
        self.advance(5)
        self.assertEqual(self.send(replaces=ident, title="New"), ident)
        row = self.store.snapshot()[1]
        self.assertNotEqual(row["revision"], old)
        self.assertFalse(self.store.ui("activate", ident, old, "default"))
        self.advance(1)
        self.assertEqual(self.store.snapshot()[1]["summary"], "New")
        self.assertTrue(self.store.ui("activate", ident, row["revision"], "default"))
        self.assertEqual(self.signals, [(":1.10", "ActionInvoked", ident, "default"),
                                        (":1.10", "NotificationClosed", ident, 2)])
        self.assertEqual(self.store.snapshot(), ([], {}))

    def test_replace_queued_and_unknown_id(self):
        a = self.send(timeout=0)
        b = self.send(timeout=0)
        c = self.send(timeout=0)
        self.assertEqual(self.send(replaces=b, title="Replaced", timeout=0), b)
        self.assertEqual(list(self.store.pending), [b, c])
        self.assertEqual([x["id"] for x in self.store.snapshot()[0]], [b, c, a])
        self.assertTrue(self.store.close(a))
        self.assertEqual(self.store.snapshot()[1]["summary"], "Replaced")
        self.assertNotEqual(self.send(replaces=999), 999)
        self.assertEqual(self.signals, [(":1.10", "NotificationClosed", a, 3)])

    def test_replace_retained_entry_after_banner_disappears(self):
        ident = self.send()
        original = self.store.snapshot()[1]
        self.advance(6)
        self.assertEqual(self.store.snapshot(), ([original], {}))

        self.assertEqual(self.send(replaces=ident, title="New", timeout=1000), ident)
        rows, banner = self.store.snapshot()
        self.assertEqual(rows, [banner])
        self.assertEqual(banner["id"], ident)
        self.assertEqual(banner["summary"], "New")
        self.assertNotEqual(banner["revision"], original["revision"])
        self.assertFalse(self.store.ui("dismiss", ident, original["revision"]))
        self.assertEqual(self.signals, [])
        self.advance(1)
        self.assertEqual(self.store.snapshot(), ([], {}))
        self.assertEqual(self.signals, [(":1.10", "NotificationClosed", ident, 1)])

    def test_close_queued_and_unknown(self):
        a, b = self.send(), self.send()
        self.assertTrue(self.store.close(b))
        self.assertFalse(self.store.close(b))
        self.assertEqual(self.store.snapshot()[1]["id"], a)
        self.advance(6)
        self.assertEqual(self.store.snapshot()[1], {})
        self.assertTrue(self.store.close(a))
        self.assertEqual(self.store.snapshot(), ([], {}))
        self.assertEqual(self.signals, [(":1.10", "NotificationClosed", b, 3),
                                        (":1.10", "NotificationClosed", a, 3)])

    def test_dismiss_and_actions_only_current_revision(self):
        a = self.send(actions=["default", "Open", "reply", "Reply", "delete", "Delete"])
        r = self.store.snapshot()[1]
        self.assertEqual(r["actions"], [{"key": "reply", "label": "Reply"},
                                        {"key": "delete", "label": "Delete"}])
        self.assertFalse(self.store.ui("activate", a, r["revision"], "unknown"))
        self.assertTrue(self.store.ui("activate", a, r["revision"], "reply"))
        b = self.send()
        rev = self.store.snapshot()[1]["revision"]
        self.assertTrue(self.store.ui("dismiss", b, rev))
        self.assertEqual(self.signals, [(":1.10", "ActionInvoked", a, "reply"),
                                        (":1.10", "NotificationClosed", a, 2),
                                        (":1.10", "NotificationClosed", b, 2)])

    def test_bounded_plain_text_actions_and_no_mutation(self):
        app = "a\n" * 100
        title = "<b>literal</b>" + "x" * 500
        body = "<img src='file:///private'>\n" + "x" * 9000
        ident = self.send(app=app, title=title, body=body,
                          actions=["default","Open","k","a"*100,"k","duplicate",
                                   "x"*129,"bad","valid","label","ignored","ignored"])
        row = self.store.snapshot()[1]
        self.assertEqual(len(row["app"]), 80)
        self.assertNotIn("\n", row["app"])
        self.assertEqual(row["summary"], title[:160])
        self.assertEqual(row["body"], body[:2048])
        self.assertEqual(row["actions"], [{"key":"k","label":"a"*48},{"key":"valid","label":"label"}])
        self.assertEqual(set(row), {"app","summary","body","actions","time","id","revision"})
        self.send(replaces=ident, title="New")
        self.assertEqual(row["summary"], title[:160])

    def test_limit_eviction_and_queue(self):
        ids = []
        for i in range(LIMIT + 5):
            self.advance(1)
            ids.append(self.send())
        rows, banner = self.store.snapshot()
        self.assertEqual(len(rows), LIMIT)
        self.assertEqual([r["id"] for r in rows], list(reversed(ids[5:])))
        self.assertLessEqual(len(self.store.pending), LIMIT-1)
        self.assertEqual([v for _, name, _, v in self.signals if name == "NotificationClosed"], [4]*5)
        self.assertIn(banner["id"], self.store.entries)

    def test_rate_limit_per_sender_and_global(self):
        for _ in range(8):
            self.send()
        with self.assertRaises(RateLimited):
            self.send()
        self.advance(.5)
        self.send()
        limiter = RateLimit()
        for i in range(20):
            limiter.take(":1."+str(i), self.now)
        with self.assertRaises(RateLimited):
            limiter.take(":1.100", self.now)
        limiter.take(":1.100", self.now+.125)

    def test_rate_sender_table_is_bounded(self):
        limiter = RateLimit()
        for i in range(MAX_SENDERS):
            limiter.take(":1."+str(i), i/8)
        self.assertEqual(len(limiter.senders), MAX_SENDERS)
        with self.assertRaises(RateLimited):
            limiter.take(":1.999", 17)
        limiter.take(":1.999", 80)
        self.assertLessEqual(len(limiter.senders), MAX_SENDERS)

    def test_invalid_args_and_id_wrap(self):
        for kwargs in ({"timeout":-2},{"timeout":True},{"replaces":-1},{"sender":"bad"}):
            with self.assertRaises(ValueError):
                self.send(**kwargs)
        self.store.next_id=0x7fffffff
        self.assertEqual(self.send(), 0x7fffffff)
        self.assertEqual(self.send(), 1)
        self.store.next_id=0x7fffffff
        self.assertEqual(self.send(), 2)


if __name__ == "__main__":
    unittest.main()
