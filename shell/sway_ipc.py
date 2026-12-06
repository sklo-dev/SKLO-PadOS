# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded, one-request i3 IPC connections shared by observation and launch."""
import json
import os
import socket
import struct
import time

RUN_COMMAND = 0
GET_TREE = 4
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


def request(message_type, payload=""):
    path = os.environ.get("SWAYSOCK")
    if not path:
        raise OSError("SWAYSOCK unavailable")
    data = payload.encode("utf-8")
    deadline = time.monotonic() + 2
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(2)
        sock.connect(path)
        sock.settimeout(max(.001, deadline - time.monotonic()))
        sock.sendall(_HEADER.pack(b"i3-ipc", len(data), message_type) + data)
        magic, size, reply_type = _HEADER.unpack(_receive(sock, _HEADER.size, deadline))
        if magic != b"i3-ipc" or reply_type != message_type or size > _MAX_REPLY:
            raise ValueError("Invalid sway IPC reply")
        return json.loads(_receive(sock, size, deadline).decode("utf-8"))
