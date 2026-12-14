# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded i3 IPC requests and workspace focus notifications."""
import json
import os
import select
import socket
import struct
import time
from back_button import SHELL_BACK, decode as decode_back
from window_tree import notification_window, external_node_identity

RUN_COMMAND = 0
SUBSCRIBE = 2
GET_TREE = 4
SEND_TICK = 10
WORKSPACE_EVENT = 1 << 31
TICK_EVENT = WORKSPACE_EVENT | 7
WINDOW_EVENT = WORKSPACE_EVENT | 3
BINDING_EVENT = WORKSPACE_EVENT | 5
HOME_TICK = "sklo-home"
SWITCHER_TICK = "sklo-switcher"
DOCK_TICK = "sklo-dock"
FOCUS_APP_PREFIX = "sklo-focus-app:"  # internal window-event notification, not accepted as a tick
OPEN_APP_PREFIX = "sklo-open-app:"
OSK_TICK = "sklo-osk-toggle"
OSK_HIDE_TICK = "sklo-osk-focus"
OSK_EXTERNAL_FOCUS = "sklo-external-focus"  # internal only, not a received tick
CHROME_NEW_TICK = "sklo-chrome-new"
_HEADER = struct.Struct("<6sII")
_MAX_REPLY = 32 * 1024 * 1024


def _receive(sock, size, deadline):
    chunks = bytearray()
    while len(chunks) < size:
        sock.settimeout(max(.001, deadline - time.monotonic()))
        if time.monotonic() >= deadline:
            raise TimeoutError("sway IPC timeout")
        chunk = sock.recv(size - len(chunks))
        if not chunk:
            raise OSError("sway IPC closed")
        chunks.extend(chunk)
    return bytes(chunks)


def _socket_path():
    path = os.environ.get("SWAYSOCK")
    if not path:
        raise OSError("SWAYSOCK unavailable")
    return path


def _send(sock, message_type, payload, deadline):
    data = payload.encode("utf-8")
    sock.settimeout(max(.001, deadline - time.monotonic()))
    sock.sendall(_HEADER.pack(b"i3-ipc", len(data), message_type) + data)


def _message(sock, message_types, deadline):
    magic, size, reply_type = _HEADER.unpack(_receive(sock, _HEADER.size, deadline))
    if magic != b"i3-ipc" or reply_type not in message_types or size > _MAX_REPLY:
        raise ValueError("Invalid sway IPC reply")
    return reply_type, json.loads(_receive(sock, size, deadline).decode("utf-8"))


def _reply(sock, message_type, deadline):
    return _message(sock, (message_type,), deadline)[1]


def request(message_type, payload=""):
    path = _socket_path()
    deadline = time.monotonic() + 2
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(2)
        sock.connect(path)
        _send(sock, message_type, payload, deadline)
        return _reply(sock, message_type, deadline)


def subscribe(sock, events):
    deadline = time.monotonic() + 2
    sock.settimeout(2)
    sock.connect(_socket_path())
    _send(sock, SUBSCRIBE, events, deadline)
    reply = _reply(sock, SUBSCRIBE, deadline)
    if not isinstance(reply, dict) or reply.get("success") is not True:
        raise ValueError("sway IPC subscription rejected")


def watch_workspace_focus(stopped, changed, requested=None, *, external_focus=False, focus_observed=None):
    """Deliver workspace changes and known shortcut ticks, reconnecting on failure."""
    events = '["workspace"]' if requested is None else '["workspace","tick","window"]'
    event_types = ((WORKSPACE_EVENT,) if requested is None else
                   (WORKSPACE_EVENT, TICK_EVENT, WINDOW_EVENT))
    while not stopped.is_set():
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                subscribe(sock, events)
                if external_focus and focus_observed is not None:
                    focus_observed(("connected", None))
                while not stopped.is_set():
                    if not select.select([sock], [], [], .5)[0]:
                        continue
                    kind, event = _message(sock, event_types, time.monotonic() + 2)
                    if not isinstance(event, dict) or stopped.is_set():
                        continue
                    if kind == WINDOW_EVENT:
                        node = event.get("container")
                        if external_focus and event.get("change") in ("focus", "close"):
                            if focus_observed is not None:
                                identity = external_node_identity(node) if event["change"] == "focus" else None
                                focus_observed((event["change"], identity))
                            else:
                                requested(OSK_EXTERNAL_FOCUS)
                        if (event.get("change") == "focus" and isinstance(node, dict)
                                and node.get("app_id") not in (None, "python3", "sklo-shell")):
                            # The external focus event already invalidates the
                            # keyboard; do not invalidate twice for one event.
                            if not (external_focus and focus_observed is not None):
                                requested(OSK_HIDE_TICK)
                            app_id = node.get("app_id")
                            if (isinstance(app_id, str) and 0 < len(app_id) <= 256
                                    and node.get("pid") != os.getpid() and not notification_window(node)):
                                requested(FOCUS_APP_PREFIX + app_id)
                        elif event.get("change") == "new" and isinstance(node, dict):
                            app_id = node.get("app_id")
                            if (isinstance(app_id, str) and 0 < len(app_id) <= 256
                                    and node.get("pid") != os.getpid() and not notification_window(node)):
                                requested(OPEN_APP_PREFIX + app_id)
                            if app_id == "google-chrome":
                                requested(CHROME_NEW_TICK)
                        continue
                    if kind == TICK_EVENT:
                        payload = event.get("payload")
                        if event.get("first") is False and (payload in (HOME_TICK, OSK_TICK, SWITCHER_TICK, DOCK_TICK, SHELL_BACK)
                                                           or decode_back(payload, time.monotonic()) is not None):
                            requested(payload)
                        continue
                    if event.get("change") != "focus":
                        continue
                    current = event.get("current")
                    name = current.get("name") if isinstance(current, dict) else None
                    if isinstance(name, str) and not stopped.is_set():
                        changed(name)
        except (OSError, ValueError, RecursionError):
            if external_focus and not stopped.is_set():
                if focus_observed is not None:
                    focus_observed(("disconnected", None))
                elif requested is not None:
                    requested(OSK_EXTERNAL_FOCUS)
            stopped.wait(2)
