# SPDX-License-Identifier: GPL-2.0-or-later
"""D-Bus protocol dispatch; no Gio or Qt imports, testable with fake variants."""
from notification_store import RateLimited, CAPABILITIES, SERVER_INFO, MAX_MESSAGE

NAME = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
DBUS = "org.freedesktop.DBus"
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
            if not store.close(params.get_child_value(0).unpack()):
                raise ValueError("unknown id")
            reply = variant("()", ())
        elif name == "Notify":
            # Never unpack hints/app_icon or image-data. Cap the complete
            # variant before reading strings or action pairs.
            if params.get_size() > MAX_MESSAGE:
                raise RateLimited("message size")
            child = params.get_child_value
            actions = child(5)
            pairs = [actions.get_child_value(i).unpack()
                     for i in range(min(actions.n_children(), 10))]
            ident = store.notify(sender, child(1).unpack(), child(0).unpack(),
                                 child(3).unpack(), child(4).unpack(), pairs,
                                 child(7).unpack())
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
