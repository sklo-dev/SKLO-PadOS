# SPDX-License-Identifier: GPL-2.0-or-later
"""D-Bus protocol dispatch; no Gio or Qt imports, testable with fake variants."""
from notification_store import RateLimited, CAPABILITIES, SERVER_INFO, MAX_ACTION_FIELDS

NAME = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
DBUS = "org.freedesktop.DBus"
MAX_NOTIFY_TEXT = 256 * 1024
XML = """<node><interface name="org.freedesktop.Notifications">
<method name="GetCapabilities"><arg type="as" direction="out"/></method>
<method name="Notify">
  <arg type="s" direction="in" name="app_name"/>
  <arg type="u" direction="in" name="replaces_id"/>
  <arg type="s" direction="in" name="app_icon"/>
  <arg type="s" direction="in" name="summary"/>
  <arg type="s" direction="in" name="body"/>
  <arg type="as" direction="in" name="actions"/>
  <arg type="a{sv}" direction="in" name="hints"/>
  <arg type="i" direction="in" name="expire_timeout"/>
  <arg type="u" direction="out" name="id"/>
</method>
<method name="CloseNotification"><arg type="u" direction="in" name="id"/></method>
<method name="GetServerInformation">
  <arg type="s" direction="out" name="name"/>
  <arg type="s" direction="out" name="vendor"/>
  <arg type="s" direction="out" name="version"/>
  <arg type="s" direction="out" name="spec_version"/>
</method>
<signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
<signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
</interface></node>"""


def handle_method(store, variant, sender, name, params, invocation):
    try:
        if name == "GetCapabilities":
            reply = variant("(as)", (list(CAPABILITIES),))
        elif name == "GetServerInformation":
            reply = variant("(ssss)", SERVER_INFO)
        elif name == "CloseNotification":
            if not store.close(params.get_child_value(0).unpack(),sender=sender):
                raise ValueError("unknown id")
            reply = variant("()", ())
        elif name == "Notify":
            child = params.get_child_value
            actions = child(5)
            text = [child(i) for i in (0, 3, 4)]
            action_fields = [actions.get_child_value(i)
                             for i in range(min(actions.n_children(), MAX_ACTION_FIELDS))]
            # Only bound the strings that will be unpacked. In particular,
            # leave hints (including image-data) and app_icon untouched.
            if sum(field.get_size() for field in text + action_fields) > MAX_NOTIFY_TEXT:
                raise RateLimited("text size")
            app, summary, body = (field.unpack() for field in text)
            pairs = [field.unpack() for field in action_fields]
            ident = store.notify(sender, child(1).unpack(), app, summary, body,
                                 pairs, child(7).unpack())
            reply = variant("(u)", (ident,))
        else:
            invocation.return_dbus_error(DBUS + ".Error.UnknownMethod", "Unknown method")
            return
        invocation.return_value(reply)
    except RateLimited:
        invocation.return_dbus_error(DBUS + ".Error.LimitsExceeded", "Notification limit")
    except (ValueError, TypeError, OverflowError):
        invocation.return_dbus_error(DBUS + ".Error.InvalidArgs", "Invalid notification")
    except Exception:
        invocation.return_dbus_error(DBUS + ".Error.Failed", "Notification failed")
