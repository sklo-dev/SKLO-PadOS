# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded i3 IPC requests and workspace focus notifications."""
import json
import os
import select
import socket
import struct
import time

RUN_COMMAND = 0
SUBSCRIBE = 2
GET_TREE = 4
WORKSPACE_EVENT = 1 << 31
TICK_EVENT = WORKSPACE_EVENT | 7
from home_button import HomeButton, HOME_TICK, SWITCHER_TICK
BINDING_EVENT = WORKSPACE_EVENT | 5
WINDOW_EVENT = WORKSPACE_EVENT | 3
OSK_TICK = "sklo-osk-toggle"
MENU_COMMAND = "nop sklo-osk-menu"
OSK_HIDE_TICK = "sklo-osk-focus"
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


def watch_workspace_focus(stopped, changed, requested=None):
    """Deliver workspace changes and known shortcut ticks, reconnecting on failure."""
    events = '["workspace"]' if requested is None else '["workspace","tick","binding","window"]'
    event_types = ((WORKSPACE_EVENT,) if requested is None else
                   (WORKSPACE_EVENT, TICK_EVENT, BINDING_EVENT, WINDOW_EVENT))
    while not stopped.is_set():
        button = HomeButton()  # a reconnect discards an incomplete hold
        try:
            path = _socket_path()
            deadline = time.monotonic() + 2
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(2)
                sock.connect(path)
                _send(sock, SUBSCRIBE, events, deadline)
                reply = _reply(sock, SUBSCRIBE, deadline)
                if not isinstance(reply, dict) or reply.get("success") is not True:
                    raise ValueError("Workspace subscription rejected")
                while not stopped.is_set():
                    if not select.select([sock], [], [], button.wait_time(time.monotonic()))[0]:
                        if requested is not None and not stopped.is_set():
                            action = button.due(time.monotonic())
                            if action is not None:
                                requested(action)
                        continue
                    kind, event = _message(sock, event_types, time.monotonic() + 2)
                    if not isinstance(event, dict) or stopped.is_set():
                        continue
                    if kind == BINDING_EVENT:
                        binding = event.get("binding")
                        if event.get("change") == "run" and isinstance(binding, dict):
                            command = binding.get("command")
                            action = (OSK_TICK if command == MENU_COMMAND else
                                      button.event(command, time.monotonic()))
                            if action is not None:
                                requested(action)
                        continue
                    if kind == WINDOW_EVENT:
                        node = event.get("container")
                        if (event.get("change") == "focus" and isinstance(node, dict)
                                and node.get("app_id") not in (None, "python3", "sklo-shell")):
                            requested(OSK_HIDE_TICK)
                        elif (event.get("change") == "new" and isinstance(node, dict)
                              and node.get("app_id") == "google-chrome"):
                            requested(CHROME_NEW_TICK)
                        continue
                    if kind == TICK_EVENT:
                        if event.get("first") is False and event.get("payload") in (HOME_TICK, OSK_TICK):
                            requested(event["payload"])
                        continue
                    if event.get("change") != "focus":
                        continue
                    current = event.get("current")
                    name = current.get("name") if isinstance(current, dict) else None
                    if isinstance(name, str) and not stopped.is_set():
                        changed(name)
        except (OSError, ValueError, RecursionError):
            stopped.wait(2)
