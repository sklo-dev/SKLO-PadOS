# SPDX-License-Identifier: GPL-2.0-or-later
"""Real AF_UNIX sockets with a synthetic sway server; never a live compositor."""
import json
import os
from pathlib import Path
import select
import socket
import tempfile
import threading
import time
import unittest

from test_memguard import ordinary, sway_scene, ws, win, History, validate_config
from ipc import (Session, HEADER, MAX_REPLY, GET_TREE, GET_WORKSPACES, SUBSCRIBE,
                 RUN_COMMAND, WINDOW_EVENT, WORKSPACE_EVENT, discover_socket)


def read(sock, size):
    data = bytearray()
    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise EOFError
        data.extend(part)
    return bytes(data)


def request(sock):
    magic, size, kind = HEADER.unpack(read(sock, HEADER.size))
    assert magic == b"i3-ipc" and size < 4096
    return kind, read(sock, size).decode("utf-8")


def reply(sock, kind, value, fragment=False):
    data = json.dumps(value, ensure_ascii=False).encode("utf-8")
    packet = HEADER.pack(b"i3-ipc", len(data), kind) + data
    if fragment:
        for i in range(0, len(packet), 7):
            sock.sendall(packet[i:i+7])
    else:
        sock.sendall(packet)


class Server:
    def __init__(self, test, script, path=None):
        self.test = test
        self.temp = tempfile.TemporaryDirectory() if path is None else None
        self.path = path if path is not None else Path(self.temp.name) / "sway-ipc.fixture.sock"
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(str(self.path))
        self.listener.listen(4)
        self.listener.settimeout(4)
        self.error = None
        self.finished = threading.Event()

        def run():
            try:
                script(self)
            except Exception as error:
                self.error = error
            finally:
                self.finished.set()

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        test.addCleanup(self.close)

    def accept(self):
        while True:
            conn, _ = self.listener.accept()
            conn.settimeout(4)
            try:
                # Socket discovery probes connect and close without sending IPC.
                if conn.recv(1, socket.MSG_PEEK):
                    return conn
            except OSError:
                conn.close()
                raise
            conn.close()

    def subscription(self):
        conn = self.accept()
        self.test.assertEqual(request(conn), (SUBSCRIBE, '["window","workspace"]'))
        reply(conn, SUBSCRIBE, {"success":True}, True)
        return conn

    def answer(self, kind, value, payload=""):
        with self.accept() as conn:
            self.test.assertEqual(request(conn),(kind,payload))
            reply(conn,kind,value,True)

    def close(self):
        self.listener.close()
        self.thread.join(5)
        if self.temp is not None:
            self.temp.cleanup()
        self.test.assertFalse(self.thread.is_alive(),"IPC fixture did not finish")
        if self.error:
            raise self.error


def fixture():
    return sway_scene(ws("поточна", [win(1, "chrome-chatgpt")], True, True),
                      ws("фон", [win(2, "chrome-claude.ai__-Default")]),
                      ws("інший дисплей", [win(3)], True, output="HDMI-A-1"),
                      scratch=[win(4)])


class IpcTests(unittest.TestCase):
    def make_session(self, server):
        s = Session(server.path.parent)
        self.addCleanup(s.close)
        s.connect()
        return s

    def test_fragmented_utf8_subscription_snapshot_and_exact_kill(self):
        metadata,tree = fixture()
        ready = threading.Event()
        release = threading.Event()
        def script(server):
            with server.subscription() as events:
                reply(events,WINDOW_EVENT,{"change":"focus","container":{"id":2}},True)
                reply(events,WORKSPACE_EVENT,{"change":"focus","current":{"name":"поточна"}},True)
                ready.set()
                server.answer(GET_WORKSPACES,metadata)
                server.answer(GET_TREE,tree)
                server.answer(GET_WORKSPACES,metadata)
                server.answer(RUN_COMMAND,[{"success":True}],"[con_id=2] kill")
                release.wait(3)
        server=Server(self,script)
        s=self.make_session(server)
        h=History()
        try:
            self.assertTrue(ready.wait(2))
            s.pump(h,1)
            self.assertGreater(h.windows[2],0)
            self.assertIn("поточна",h.workspaces)
            snap=s.snapshot(h)
            self.assertIsNotNone(snap)
            self.assertEqual(h.choose(snap,validate_config({})).id,2)
            self.assertFalse(snap.eligible(snap.windows[3],validate_config({})))
            self.assertTrue(s.close_window(snap.windows[2]))
        finally:
            release.set()
        self.assertTrue(server.finished.wait(2))

    def test_focus_event_during_snapshot_refuses_decision(self):
        metadata,tree=fixture()
        release=threading.Event()
        def script(server):
            with server.subscription() as events:
                server.answer(GET_WORKSPACES,metadata)
                server.answer(GET_TREE,tree)
                # Send a focus event before returning the second metadata.
                reply(events,WINDOW_EVENT,{"change":"focus","container":{"id":2}},True)
                server.answer(GET_WORKSPACES,metadata)
                release.wait(3)
        server=Server(self,script)
        s=self.make_session(server)
        h=History()
        try:
            self.assertIsNone(s.snapshot(h))
            self.assertIn(2,h.windows)
        finally:
            release.set()

    def test_metadata_changes_without_event_refuse_snapshot(self):
        metadata,tree=fixture()
        changed=[dict(item) for item in metadata]
        changed[0]["focused"]=False
        changed[0]["visible"]=False
        changed[1]["focused"]=True
        changed[1]["visible"]=True
        release=threading.Event()
        def script(server):
            with server.subscription():
                server.answer(GET_WORKSPACES,metadata)
                server.answer(GET_TREE,tree)
                server.answer(GET_WORKSPACES,changed)
                release.wait(3)
        server=Server(self,script)
        s=self.make_session(server)
        try:
            self.assertIsNone(s.snapshot(History()))
        finally:
            release.set()

    def test_invalid_header_size_type_and_payload(self):
        for packet in (b"secret"+bytes(8),
                       HEADER.pack(b"i3-ipc",MAX_REPLY+1,GET_TREE),
                       HEADER.pack(b"i3-ipc",0,RUN_COMMAND),
                       HEADER.pack(b"i3-ipc",6,GET_TREE)+b"secret",
                       HEADER.pack(b"i3-ipc",100,GET_TREE)+b"{}"):
            with self.subTest(packet=packet[:6]):
                release=threading.Event()
                def script(server):
                    with server.subscription():
                        with server.accept() as conn:
                            self.assertEqual(request(conn),(GET_TREE,""))
                            conn.sendall(packet)
                        release.wait(3)
                server=Server(self,script)
                s=self.make_session(server)
                try:
                    with self.assertRaises((OSError,ValueError)):
                        s.request(GET_TREE)
                finally:
                    release.set()

    def test_lost_command_reply_no_replay(self):
        release=threading.Event()
        commands=[]
        def script(server):
            with server.subscription():
                with server.accept() as conn:
                    commands.append(request(conn))
                release.wait(3)
        server=Server(self,script)
        s=self.make_session(server)
        try:
            with self.assertRaises(OSError):
                s.close_window(ordinary(win(2)).windows[2])
            self.assertEqual(commands,[(RUN_COMMAND,"[con_id=2] kill")])
        finally:
            release.set()

    def test_subscription_reconnects_to_new_path_with_stale_socket_present(self):
        release = threading.Event()

        def first(server):
            with server.subscription() as events:
                reply(events, WINDOW_EVENT, {"change": "focus", "container": {"id": 2}})
            server.listener.close()

        def second(server):
            with server.subscription() as events:
                reply(events, WINDOW_EVENT, {"change": "focus", "container": {"id": 3}})
                release.wait(3)

        server = Server(self, first)
        s = self.make_session(server)
        self.assertTrue(server.finished.wait(2))
        self.assertTrue(server.path.is_socket())
        with self.assertRaises(OSError):
            s.pump(History(), 1)

        replacement = Server(self, second, server.path.with_name("sway-ipc.new.sock"))
        try:
            s.connect()
            self.assertEqual(s.path, str(replacement.path))
            s.verify()
            self.assertEqual(select.select([replacement.listener], [], [], 0)[0], [])
            h = History()
            s.pump(h, 1)
            self.assertEqual(set(h.windows), {3})
        finally:
            release.set()

    def test_socket_discovery_rejects_multiple_and_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            a=directory/"sway-ipc.a.sock"
            b=directory/"sway-ipc.b.sock"
            a.write_text("not socket")
            with self.assertRaises(OSError):
                discover_socket(directory)
            a.unlink()
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as first, \
                 socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as second:
                first.bind(str(a))
                first.listen(4)
                path,identity=discover_socket(directory)
                self.assertEqual(path,str(a))
                second.bind(str(b))
                self.assertEqual(discover_socket(directory), (str(a), identity))
                second.listen(4)
                with self.assertRaises(OSError):
                    discover_socket(directory)
                with self.assertRaises(OSError):
                    discover_socket(directory, known=(str(a), identity))
                self.assertEqual(discover_socket(directory,str(a)),(str(a),identity))
                a.unlink()
                with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as replacement:
                    replacement.bind(str(a))
                    self.assertNotEqual(discover_socket(directory,str(a))[1],identity)

if __name__=="__main__":
    unittest.main()
