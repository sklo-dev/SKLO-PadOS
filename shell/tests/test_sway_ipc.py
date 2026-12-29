# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the wire protocol with real local socket pairs, never swaymsg."""
import json
import os
import socket
import struct
import threading
import time
import unittest
from unittest.mock import patch
from back_button import SHELL_BACK
from sway_ipc import (request, watch_workspace_focus, GET_TREE, RUN_COMMAND,
                      SUBSCRIBE, WORKSPACE_EVENT, TICK_EVENT, HOME_TICK, OSK_TICK,
                      SWITCHER_TICK, DOCK_TICK, FOCUS_APP_PREFIX, OPEN_APP_PREFIX, WINDOW_EVENT, OSK_HIDE_TICK, CHROME_NEW_TICK)


class IpcTests(unittest.TestCase):
    def exchange(self, kind, payload, response, header=None):
        client, server = socket.socketpair()
        server.settimeout(3)
        seen=[]
        def serve():
            with server:
                data=bytearray()
                while len(data)<14:
                    data.extend(server.recv(14-len(data)))
                magic,size,message_type=struct.unpack('<6sII',data)
                body=bytearray()
                while len(body)<size:
                    body.extend(server.recv(size-len(body)))
                seen.append((magic,message_type,body.decode()))
                body=json.dumps(response).encode()
                packet=(header if header is not None else struct.pack('<6sII',b'i3-ipc',len(body),kind))+body
                for byte in packet:
                    try:
                        server.sendall(bytes([byte]))
                    except BrokenPipeError:
                        break
        thread=threading.Thread(target=serve)
        thread.start()
        # Keep actual send/recv/settimeout; only replace path connection.
        class Connected:
            def __enter__(self): return self
            def __exit__(self,*args): client.close()
            def connect(self,path): self.path=path
            def __getattr__(self,name): return getattr(client,name)
        try:
            with patch.dict(os.environ,SWAYSOCK='/fixture/sway.sock'), patch('sway_ipc.socket.socket',return_value=Connected()):
                result=request(kind,payload)
        finally:
            client.close()
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(seen,[(b'i3-ipc',kind,payload)])
        return result

    def test_fragmented_tree_and_utf8_command(self):
        tree={'type':'root','nodes':[]}
        self.assertEqual(self.exchange(GET_TREE,'',tree),tree)
        result=[{'success':True}]
        self.assertEqual(self.exchange(RUN_COMMAND,'workspace "дім"',result),result)

    def test_subscription_delivers_workspace_focus_and_only_known_shortcuts(self):
        client, server = socket.socketpair()
        server.settimeout(3)
        stopped = threading.Event()
        events = []

        class Connected:
            def __enter__(self): return self
            def __exit__(self, *args): client.close()
            def connect(self, path): pass
            def __getattr__(self, name): return getattr(client, name)

        def focused(name):
            events.append(name)

        def requested(name):
            events.append(name)
            if name == OSK_TICK:
                stopped.set()

        with patch.dict(os.environ, SWAYSOCK="/fixture/sway.sock"), \
                patch("sway_ipc.socket.socket", return_value=Connected()):
            watcher = threading.Thread(target=watch_workspace_focus, args=(stopped, focused, requested))
            watcher.start()
            try:
                with server.makefile("rb") as stream:
                    magic, size, kind = struct.unpack("<6sII", stream.read(14))
                    self.assertEqual((magic, kind), (b"i3-ipc", SUBSCRIBE))
                    self.assertEqual(json.loads(stream.read(size)), ["workspace", "tick", "window"])
                back = "sklo-back-close:31:4567:" + str(time.monotonic_ns())
                for kind, body in (
                    (SUBSCRIBE, {"success": True}),
                    (TICK_EVENT, {"first": True, "payload": HOME_TICK}),
                    (TICK_EVENT, {"first": False, "payload": "unrelated"}),
                    (TICK_EVENT, {"first": False, "payload": "sklo-back-close:31:1:10000000000"}),
                    (TICK_EVENT, {"first": True, "payload": back}),
                    (TICK_EVENT, {"first": False, "payload": back}),
                    (TICK_EVENT, {"first": True, "payload": SHELL_BACK}),
                    (TICK_EVENT, {"first": False, "payload": SHELL_BACK}),
                    (WORKSPACE_EVENT, {"change": "init", "current": {"name": "дім"}}),
                    (WORKSPACE_EVENT, {"change": "focus", "current": None}),
                    (WORKSPACE_EVENT, {"change": "focus", "current": {"name": "дім"}}),
                    (TICK_EVENT, {"first": False, "payload": HOME_TICK}),
                    (WINDOW_EVENT, {"change":"focus","container":{"app_id":"qterminal"}}),
                    (WINDOW_EVENT, {"change":"new","container":{"app_id":"google-chrome"}}),
                    (WINDOW_EVENT, {"change":"new","container":{"app_id":"other"}}),
                    (WINDOW_EVENT, {"change":"new","container":{"app_id":"other","window_type":"notification"}}),
                    (TICK_EVENT, {"first": False, "payload": OPEN_APP_PREFIX+"fake"}),
                    (TICK_EVENT, {"first": False, "payload": SWITCHER_TICK}),
                    (TICK_EVENT, {"first": False, "payload": DOCK_TICK}),
                    (TICK_EVENT, {"first": False, "payload": FOCUS_APP_PREFIX+"fake"}),
                    (TICK_EVENT, {"first": False, "payload": OSK_TICK}),
                ):
                    payload = json.dumps(body, ensure_ascii=False).encode()
                    packet = struct.pack("<6sII", b"i3-ipc", len(payload), kind) + payload
                    server.sendall(packet[:7])
                    server.sendall(packet[7:])
                self.assertTrue(stopped.wait(2))
                self.assertEqual(events, [back, SHELL_BACK, "дім", HOME_TICK, OSK_HIDE_TICK, FOCUS_APP_PREFIX+"qterminal", OPEN_APP_PREFIX+"google-chrome", CHROME_NEW_TICK,
                                          OPEN_APP_PREFIX+"other", SWITCHER_TICK, DOCK_TICK, OSK_TICK])
            finally:
                stopped.set()
                server.close()
                watcher.join(3)
            self.assertFalse(watcher.is_alive())

    def test_invalid_magic_type_size_and_json(self):
        for magic,size,kind in ((b'badipc',2,4),(b'i3-ipc',2,0),(b'i3-ipc',33*1024*1024,4)):
            with self.subTest(magic=magic,size=size,kind=kind), self.assertRaises(ValueError):
                self.exchange(GET_TREE,'',{},struct.pack('<6sII',magic,size,kind))

    def test_missing_socket_closed_reply_and_timeout(self):
        with patch.dict(os.environ,{},clear=True), self.assertRaises(OSError):
            request(GET_TREE)
        with patch.dict(os.environ,SWAYSOCK='/nonexistent/sklo-sway'), self.assertRaises(OSError):
            request(GET_TREE)
        from sway_ipc import _receive
        a,b=socket.socketpair()
        try:
            b.close()
            import time
            with self.assertRaises(OSError): _receive(a,14,time.monotonic()+2)
        finally: a.close()
        # Verify the real two-second socket deadline on a silent peer.
        a,b=socket.socketpair()
        try:
            start=time.monotonic()
            with self.assertRaises(TimeoutError): _receive(a,14,start+2)
            self.assertLess(time.monotonic()-start,2.5)
        finally: a.close();b.close()
