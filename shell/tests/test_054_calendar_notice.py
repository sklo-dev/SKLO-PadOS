# SPDX-License-Identifier: GPL-2.0-or-later
"""054: trusted calendar banner and cancellation before/after dispatch."""
from concurrent.futures import Future
import unittest
from unittest.mock import Mock
from notification_bus import NotificationBus
from notification_store import Store


class CalendarNoticeTests(unittest.TestCase):
    def setUp(self):
        self.now=100.
        self.opened=[]
        self.store=Store(clock=lambda:self.now)
        self.bus=NotificationBus(log=lambda _:None)

    def publish(self,receipt=None):
        receipt=receipt or Future()
        self.bus.publish_clock(self.store,":1.1","Календар","Fixture",receipt,
                               lambda:self.opened.append("event"))
        return receipt

    def test_banner_8_seconds_center_retained(self):
        self.assertTrue(self.publish().result())
        items,banner=self.store.snapshot()
        self.assertTrue(banner["calendarNotice"])
        self.assertEqual(items,[banner])
        self.now+=7.99
        self.store.tick()
        self.assertEqual(self.store.snapshot()[1],banner)
        self.now+=.02
        self.store.tick()
        self.assertEqual(self.store.snapshot(),([banner],{}))
        self.assertTrue(self.store.ui("activate",banner["id"],banner["revision"],"default"))
        self.assertEqual(self.opened,["event"])
        self.assertEqual(self.store.snapshot(),([],{}))

    def test_swipe_hides_only_calendar_banner_and_spoof_rejected(self):
        self.publish()
        _,banner=self.store.snapshot()
        fake=self.store.notify(":1.2",banner["id"],"Календар","Fake","",[],0)
        self.assertNotEqual(fake,banner["id"])
        self.assertFalse(self.store.close(banner["id"],sender=":1.2"))
        self.assertFalse(self.store.ui("activate",banner["id"],"stale","default"))
        self.assertTrue(self.store.ui("hide-banner",banner["id"],banner["revision"]))
        items,current=self.store.snapshot()
        self.assertIn(banner,items)
        self.assertEqual(current["id"],fake)
        self.assertEqual(self.opened,[])

    def test_cancel_before_dispatch_never_publishes(self):
        receipt=Future()
        self.assertTrue(receipt.cancel())
        self.publish(receipt)
        self.assertTrue(receipt.cancelled())
        self.assertEqual(self.store.snapshot(),([],{}))

    def test_running_receipt_cannot_cancel_late_publish_once(self):
        receipt=Future()
        original=self.store.notify
        def delayed(*args,**kwargs):
            self.assertTrue(receipt.running())
            self.assertFalse(receipt.cancel())
            return original(*args,**kwargs)
        self.store.notify=Mock(side_effect=delayed)
        self.assertTrue(self.publish(receipt).result())
        self.store.notify.assert_called_once()
        self.assertEqual(len(self.store.snapshot()[0]),1)

    def test_unrelated_banner_unchanged(self):
        self.store.notify(":1.1",0,"Нагадування","Task","",["done","Виконано"],0,
                          local_action=lambda key:None)
        self.assertEqual(self.store.banner_until,106)
        self.now=106
        self.store.tick()
        self.assertEqual(self.store.snapshot()[1],{})
        self.assertEqual(len(self.store.snapshot()[0]),1)


if __name__=="__main__":unittest.main()
