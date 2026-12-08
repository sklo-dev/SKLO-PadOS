# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded local sway IPC, with one continuous event subscription."""
import json
import os
import select
import socket
import stat
import struct
import time

from policy import Snapshot, workspace_state

RUN_COMMAND, GET_WORKSPACES, SUBSCRIBE, GET_TREE = 0, 1, 2, 4
WORKSPACE_EVENT, WINDOW_EVENT = 0x80000000, 0x80000003
HEADER = struct.Struct("<6sII")
MAX_REPLY = 1024 * 1024
TIMEOUT = 2


def socket_identity(path):
    info = os.lstat(path)
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
        raise OSError("unsafe socket")
    return info.st_dev, info.st_ino


def discover_socket(runtime, explicit=None, *, known=None):
    if explicit:
        path = os.fspath(explicit)
        return path, socket_identity(path)
    candidates = []
    with os.scandir(runtime) as entries:
        for entry in entries:
            if not (entry.name.startswith("sway-ipc.") and entry.name.endswith(".sock")):
                continue
            try:
                candidates.append((entry.path, socket_identity(entry.path)))
            except OSError:
                continue
    if len(candidates) == 1:
        return candidates[0]

    deadline = time.monotonic() + TIMEOUT
    if known is not None and known not in candidates:
        raise OSError("session changed during discovery")
    live = known
    for path, identity in candidates:
        if (path, identity) == known:
            # The subscription already established liveness for this inode.
            continue
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            remaining(probe, deadline)
            try:
                probe.connect(path)
            except (ConnectionRefusedError, FileNotFoundError):
                continue
        if socket_identity(path) != identity:
            raise OSError("session changed during discovery")
        if live is not None:
            raise OSError("ambiguous sway socket")
        live = path, identity
    if live is None:
        raise OSError("missing live sway socket")
    return live


def remaining(sock, deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("IPC deadline")
    sock.settimeout(left)


def receive(sock, size, deadline):
    value = bytearray()
    while len(value) < size:
        remaining(sock, deadline)
        chunk = sock.recv(size - len(value))
        if not chunk:
            raise OSError("IPC EOF")
        value.extend(chunk)
    return bytes(value)


def message(sock, kinds, deadline):
    magic, size, kind = HEADER.unpack(receive(sock, HEADER.size, deadline))
    if magic != b"i3-ipc" or kind not in kinds or size > MAX_REPLY:
        raise ValueError("IPC header")
    return kind, json.loads(receive(sock, size, deadline).decode("utf-8"))


def send(sock, kind, payload, deadline):
    body = payload.encode("utf-8")
    remaining(sock, deadline)
    sock.sendall(HEADER.pack(b"i3-ipc", len(body), kind) + body)


class Session:
    def __init__(self, runtime, explicit=None, clock=time.monotonic):
        self.runtime, self.explicit, self.clock = runtime, explicit, clock
        self.events = None
        self.path = self.identity = None

    def close(self):
        if self.events is not None:
            self.events.close()
            self.events = None
        self.path = self.identity = None

    def verify(self):
        known = self.path, self.identity
        if discover_socket(self.runtime, self.explicit, known=known) != known:
            raise OSError("session changed")

    def connect(self):
        self.close()
        self.path, self.identity = discover_socket(self.runtime, self.explicit)
        self.events = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            deadline = time.monotonic() + TIMEOUT
            remaining(self.events, deadline)
            self.events.connect(str(self.path))
            send(self.events, SUBSCRIBE, '["window","workspace"]', deadline)
            _, reply = message(self.events, (SUBSCRIBE,), deadline)
            if type(reply) is not dict or reply.get("success") is not True:
                raise ValueError("subscription")
            self.verify()
        except (OSError, ValueError, RecursionError):
            self.close()
            raise

    def pump(self, history, timeout=0):
        """Read complete events; reject an excessive backlog rather than act stale."""
        if self.events is None:
            raise OSError("no subscription")
        if not select.select([self.events], [], [], timeout)[0]:
            return
        deadline = time.monotonic() + TIMEOUT
        for _ in range(128):
            kind, event = message(self.events, (WINDOW_EVENT, WORKSPACE_EVENT), deadline)
            history.event("window" if kind == WINDOW_EVENT else "workspace", event, self.clock())
            if not select.select([self.events], [], [], 0)[0]:
                return
        raise OSError("event backlog")

    def request(self, kind, value=""):
        self.verify()
        deadline = time.monotonic() + TIMEOUT
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            remaining(sock, deadline)
            sock.connect(str(self.path))
            send(sock, kind, value, deadline)
            _, result = message(sock, (kind,), deadline)
        self.verify()
        return result

    def snapshot(self, history):
        self.pump(history)
        epoch = history.epoch
        before = workspace_state(self.request(GET_WORKSPACES))
        tree = self.request(GET_TREE)
        after = workspace_state(self.request(GET_WORKSPACES))
        self.pump(history)
        if before != after or history.epoch != epoch:
            # Not a transport failure: focus/tree moved while sampling.
            return None
        return Snapshot(after, tree)

    def close_window(self, window):
        # Numeric con_id only. No shell, titles or user-controlled criteria.
        result = self.request(RUN_COMMAND, f"[con_id={window.id}] kill")
        return (type(result) is list and len(result) == 1 and type(result[0]) is dict
                and result[0].get("success") is True)
