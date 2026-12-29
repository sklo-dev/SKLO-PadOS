# SPDX-License-Identifier: GPL-2.0-or-later
"""Protocol dispatch without importing Gio or touching any session bus."""
import unittest
from xml.etree import ElementTree
from notification_store import Store
from notification_protocol import DBUS, NAME, XML, MAX_NOTIFY_TEXT, handle_method


class Variant:
    def __init__(self, value=None, *, size=100, forbidden=(), visited=None):
        self.value, self.size, self.forbidden = value, size, set(forbidden)
        self.visited = [] if visited is None else visited
        self.unpacked = False

    def get_size(self):
        return self.size

    def get_child_value(self, index):
        self.visited.append(index)
        if index in self.forbidden:
            raise AssertionError("ignored field was accessed")
        value = self.value[index]
        return value if isinstance(value, Variant) else Variant(value)

    def n_children(self):
        return len(self.value)

    def unpack(self):
        self.unpacked = True
        return self.value


class Invocation:
    def __init__(self):
        self.reply = self.error = None

    def return_value(self, value):
        self.reply = value

    def return_dbus_error(self, name, message):
        self.error = name, message


class Protocol(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.store = Store(lambda *args: self.events.append(args),
                           clock=lambda: 100.0, wall=lambda: "12:34")

    def call(self, name, params=None):
        call = Invocation()
        handle_method(self.store, lambda sig, value: (sig, value),
                      ":1.2", name, params, call)
        return call

    def notify(self, replace=0, *, size=100, timeout=0, body="<img>", actions=None):
        if actions is None:
            actions = ["default", "Open", "reply", "Reply"]
        params = Variant(["App", replace, object(), "<b>Title</b>", body,
                          actions, object(), timeout], size=size, forbidden=(2, 6))
        return self.call("Notify", params), params

    def test_exact_introspection_signatures(self):
        iface = ElementTree.fromstring(XML).find("interface")
        self.assertEqual(iface.attrib["name"], NAME)
        methods = {m.attrib["name"]: (
            "".join(a.attrib["type"] for a in m.findall("arg") if a.attrib["direction"]=="in"),
            "".join(a.attrib["type"] for a in m.findall("arg") if a.attrib["direction"]=="out")
        ) for m in iface.findall("method")}
        self.assertEqual(methods, {"Notify":("susssasa{sv}i","u"),"CloseNotification":("u",""),
            "GetCapabilities":("","as"),"GetServerInformation":("","ssss")})
        self.assertEqual({s.attrib["name"]:"".join(a.attrib["type"] for a in s.findall("arg"))
                          for s in iface.findall("signal")},
                         {"NotificationClosed":"uu","ActionInvoked":"us"})

    def test_methods_reply_and_ignored_image_fields(self):
        self.assertEqual(self.call("GetCapabilities").reply, ("(as)",(["body","actions"],)))
        self.assertEqual(self.call("GetServerInformation").reply,
                         ("(ssss)",("SKLO Pad OS","SKLO","1.0","1.2")))
        actions = Variant(["default", "Open", "reply", "Reply"] * 3, forbidden=(10, 11))
        result, params = self.notify(size=MAX_NOTIFY_TEXT + 1, actions=actions)
        self.assertIsNone(result.error)
        self.assertEqual(set(params.visited), {0,1,3,4,5,7})
        self.assertEqual(actions.visited, list(range(10)))
        ident = result.reply[1][0]
        self.assertEqual(result.reply, ("(u)",(ident,)))
        self.assertEqual(self.store.snapshot()[1]["summary"], "<b>Title</b>")
        self.assertEqual(self.notify(ident)[0].reply, result.reply)
        self.assertEqual(self.call("CloseNotification",Variant([ident])).reply, ("()",()))
        self.assertEqual(self.events,[(":1.2","NotificationClosed",ident,3)])
        self.assertEqual(self.store.snapshot(),([],{}))

    def test_size_cap_before_unpack_and_errors_have_no_payload(self):
        body = Variant("<img>", size=MAX_NOTIFY_TEXT // 2)
        action_label = Variant("Reply", size=MAX_NOTIFY_TEXT // 2)
        result, params = self.notify(body=body, actions=["reply", action_label])
        self.assertEqual(result.error, (DBUS+".Error.LimitsExceeded", "Notification limit"))
        self.assertEqual(set(params.visited), {0, 3, 4, 5})
        self.assertFalse(body.unpacked or action_label.unpacked)
        result, _ = self.notify(timeout=-2)
        self.assertEqual(result.error,(DBUS+".Error.InvalidArgs","Invalid notification"))
        self.assertEqual(self.call("CloseNotification",Variant([987])).error[0],
                         DBUS+".Error.InvalidArgs")
        self.assertEqual(self.call("Unknown").error[0], DBUS+".Error.UnknownMethod")
        self.assertEqual(self.store.snapshot(),([],{}))

    def test_rate_limit_has_error_not_false_id(self):
        for _ in range(8):
            self.assertIsNone(self.notify()[0].error)
        denied = self.notify()[0]
        self.assertEqual(denied.error[0], DBUS+".Error.LimitsExceeded")
        self.assertIsNone(denied.reply)
        self.assertEqual(len(self.store.snapshot()[0]),8)


if __name__ == "__main__":
    unittest.main()
