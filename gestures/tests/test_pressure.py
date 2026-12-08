# SPDX-License-Identifier: GPL-2.0-or-later
"""Local UNIX IPC and evdev fixtures: no real compositor or sensor."""
import copy
import json
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from test_gestures import g, Fixture, CONFIG


def receive(sock, size):
    result = bytearray()
    while len(result)<size:
        chunk = sock.recv(size-len(result))
        if not chunk:
            raise EOFError
        result.extend(chunk)
    return bytes(result)


def request(sock):
    magic,size,kind = g.IPC_HEADER.unpack(receive(sock,g.IPC_HEADER.size))
    assert magic == b"i3-ipc"
    assert size <= 4096
    return kind,receive(sock,size).decode("utf-8")


def reply(sock,kind,data,fragment=False):
    body = json.dumps(data,ensure_ascii=False).encode("utf-8")
    packet = g.IPC_HEADER.pack(b"i3-ipc",len(body),kind)+body
    if fragment:
        for i in range(0,len(packet),7):
            sock.sendall(packet[i:i+7])
    else:
        sock.sendall(packet)


class Server:
    """One local listening socket, scripted connections, surfaced errors."""
    def __init__(self,test,script):
        self.test = test
        self.temp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp.name)/"sway.sock")
        self.listener = socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.listener.bind(self.path)
        self.listener.listen(4)
        self.listener.settimeout(4)
        self.error = None
        self.closed = threading.Event()
        self.accepts = 0

        def run():
            try:
                script(self)
            except Exception as error:
                self.error = error
            finally:
                self.closed.set()

        self.thread = threading.Thread(target=run,daemon=True)
        self.thread.start()
        test.addCleanup(self.close)

    def accept(self):
        conn,_ = self.listener.accept()
        self.accepts += 1
        conn.settimeout(4)
        return conn

    def close(self):
        self.listener.close()
        self.thread.join(5)
        self.temp.cleanup()
        self.test.assertFalse(self.thread.is_alive(),"fixture server did not stop")
        if self.error:
            raise self.error


class IPCPressureTests(unittest.TestCase):
    def make_sway(self,server,timeout=g.IPC_TIMEOUT):
        logs=[]
        client=g.IPCClient(server.path,timeout)
        self.addCleanup(client.close)
        return g.Sway(copy.deepcopy(CONFIG),client=client,logger=logs.append),logs

    def test_persistent_connection_fragmented_binary_and_utf8(self):
        output=Fixture().output
        command='workspace "дім"'
        def script(server):
            with server.accept() as conn:
                self.assertEqual(request(conn),(g.GET_OUTPUTS,""))
                reply(conn,g.GET_OUTPUTS,output,True)
                self.assertEqual(request(conn),(g.RUN_COMMAND,command))
                reply(conn,g.RUN_COMMAND,[{"success":True}],True)
                self.assertEqual(request(conn),(g.GET_OUTPUTS,""))
                reply(conn,g.GET_OUTPUTS,output,True)
        server=Server(self,script)
        sway,logs=self.make_sway(server)
        self.assertEqual(sway.geometry().width,768)
        self.assertTrue(sway.command(command))
        self.assertEqual(sway.geometry().height,1024)
        self.assertTrue(server.closed.wait(2))
        self.assertEqual(server.accepts,1)
        self.assertEqual(logs,[])

    def test_idle_disconnect_reconnects_and_retries_action_once(self):
        output=Fixture().output
        disconnected=threading.Event()
        def script(server):
            with server.accept() as conn:
                self.assertEqual(request(conn),(g.GET_OUTPUTS,""))
                reply(conn,g.GET_OUTPUTS,output)
            disconnected.set()
            with server.accept() as conn:
                self.assertEqual(request(conn),(g.RUN_COMMAND,"workspace next_on_output"))
                reply(conn,g.RUN_COMMAND,[{"success":True}])
        server=Server(self,script)
        sway,logs=self.make_sway(server)
        self.assertIsNotNone(sway.geometry())
        self.assertTrue(disconnected.wait(2))
        self.assertTrue(sway.command("workspace next_on_output"))
        self.assertTrue(server.closed.wait(2))
        self.assertEqual(server.accepts,2)
        self.assertEqual(logs,["перепідключення IPC sway; повторна спроба"])

    def test_read_only_request_retries_after_reply_lost(self):
        output=Fixture().output
        def script(server):
            with server.accept() as conn:
                self.assertEqual(request(conn),(g.GET_OUTPUTS,""))
            with server.accept() as conn:
                self.assertEqual(request(conn),(g.GET_OUTPUTS,""))
                reply(conn,g.GET_OUTPUTS,output)
        server=Server(self,script)
        sway,logs=self.make_sway(server)
        self.assertIsNotNone(sway.geometry())
        self.assertTrue(server.closed.wait(2))
        self.assertEqual(server.accepts,2)
        self.assertEqual(logs,["перепідключення IPC sway; повторна спроба"])

    def test_command_lost_reply_is_not_replayed_next_command_reconnects(self):
        commands=[]
        def script(server):
            with server.accept() as conn:
                commands.append(request(conn))
                # Simulate executing command, then losing the connection.
            with server.accept() as conn:
                commands.append(request(conn))
                reply(conn,g.RUN_COMMAND,[{"success":True}])
        server=Server(self,script)
        sway,logs=self.make_sway(server)
        self.assertFalse(sway.command("workspace next_on_output"))
        self.assertTrue(sway.command("workspace prev_on_output"))
        self.assertTrue(server.closed.wait(2))
        self.assertEqual(commands,[(g.RUN_COMMAND,"workspace next_on_output"),
                                   (g.RUN_COMMAND,"workspace prev_on_output")])
        self.assertEqual(logs,["результат команди sway невідомий; без повтору"])

    def test_two_failed_attempts_and_private_malformed_response(self):
        for bad in (b"secret"+bytes(8),
                    g.IPC_HEADER.pack(b"i3-ipc",g.IPC_MAX_REPLY+1,g.GET_OUTPUTS),
                    g.IPC_HEADER.pack(b"i3-ipc",0,g.RUN_COMMAND),
                    g.IPC_HEADER.pack(b"i3-ipc",7,g.GET_OUTPUTS)+b"private"):
            with self.subTest(bad=bad[:6]):
                def script(server):
                    for _ in range(2):
                        with server.accept() as conn:
                            self.assertEqual(request(conn),(g.GET_OUTPUTS,""))
                            conn.sendall(bad)
                server=Server(self,script)
                sway,logs=self.make_sway(server)
                self.assertIsNone(sway.geometry())
                self.assertTrue(server.closed.wait(2))
                self.assertEqual(server.accepts,2)
                self.assertEqual(logs,["перепідключення IPC sway; повторна спроба",
                                      "помилка IPC sway; служба продовжує роботу"])

    def test_explicit_rejection_no_retry(self):
        def script(server):
            with server.accept() as conn:
                self.assertEqual(request(conn),(g.RUN_COMMAND,"workspace next_on_output"))
                reply(conn,g.RUN_COMMAND,[{"success":False,"error":"private"}])
                self.assertEqual(request(conn),(g.RUN_COMMAND,"workspace prev_on_output"))
                reply(conn,g.RUN_COMMAND,[{"success":True}])
        server=Server(self,script)
        sway,logs=self.make_sway(server)
        self.assertFalse(sway.command("workspace next_on_output"))
        self.assertTrue(sway.command("workspace prev_on_output"))
        self.assertTrue(server.closed.wait(2))
        self.assertEqual(server.accepts,1)
        self.assertEqual(logs,["sway відхилив команду; служба продовжує роботу"])

    def test_timeout_after_send_no_replay_and_absolute_deadline(self):
        # A partial response must not extend the request timeout.
        def script(server):
            with server.accept() as conn:
                self.assertEqual(request(conn),(g.RUN_COMMAND,"workspace next_on_output"))
                packet=g.IPC_HEADER.pack(b"i3-ipc",18,g.RUN_COMMAND)
                try:
                    for part in packet:
                        conn.sendall(bytes([part]))
                        time.sleep(.04)
                except (BrokenPipeError,ConnectionResetError):
                    pass
        server=Server(self,script)
        sway,logs=self.make_sway(server,timeout=.18)
        started=time.monotonic()
        self.assertFalse(sway.command("workspace next_on_output"))
        self.assertLess(time.monotonic()-started,.7)
        self.assertEqual(logs,["результат команди sway невідомий; без повтору"])

    def test_slow_reply_worker_keeps_recognizing_next_swipe(self):
        output=Fixture().output
        waiting=threading.Event()
        completed=threading.Event()
        commands=[]
        def script(server):
            with server.accept() as conn:
                for index in range(3):
                    self.assertEqual(request(conn),(g.GET_OUTPUTS,""))
                    reply(conn,g.GET_OUTPUTS,output)
                    if index==0:  # worker's startup query
                        continue
                    cmd=request(conn)
                    commands.append(cmd)
                    if index==1:
                        waiting.set()
                        time.sleep(1.7)  # longer than the old swaymsg deadline
                    reply(conn,g.RUN_COMMAND,[{"success":True}])
                completed.set()
        server=Server(self,script)
        sway,logs=self.make_sway(server)
        worker=g.ActionWorker(sway,logger=logs.append)
        f=Fixture()
        f.stream.callback=worker.handle
        worker.start()
        try:
            f.swipe(3,-300,0)
            self.assertTrue(waiting.wait(2))
            start=time.monotonic()
            # A second complete gesture while command #1 is unanswered.
            f.down(300,[(400,500),(520,580),(640,660)])
            f.move(500,[(700,500),(820,580),(940,660)])
            f.up(540,range(3))
            self.assertLess(time.monotonic()-start,.5)
            self.assertTrue(completed.wait(4))
        finally:
            worker.close()
        self.assertEqual(commands,[(g.RUN_COMMAND,"workspace next_on_output"),
                                   (g.RUN_COMMAND,"workspace prev_on_output")])
        self.assertEqual(server.accepts,1)
        self.assertNotIn("помилка IPC sway; служба продовжує роботу",logs)
        self.assertFalse(worker.thread.is_alive())
        self.assertIsNone(sway.client.sock)

    def test_bounded_queue_and_discard(self):
        f=Fixture()
        worker=g.ActionWorker(f.sway,logger=f.logs.append)
        candidate=g.Candidate(3,(),())
        for _ in range(6):
            worker.handle(candidate)
        self.assertEqual(worker.jobs.qsize(),4)
        self.assertEqual(f.logs.count("черга жестів заповнена; дію пропущено"),2)
        worker.discard_pending()
        self.assertTrue(worker.jobs.empty())


class RecoveryTests(unittest.TestCase):
    def before_drop(self,count=3):
        f=Fixture()
        points=[(600+i*120,650+i*80) for i in range(count)]
        f.down(0,points)
        f.move(100,[(x-120,y) for x,y in points])
        return f,points

    def drop(self,f,points,*,changed=None,extra=b"",discarded=None,at=160):
        slots={i:g.Slot() for i in range(5)}
        for i,(x,y) in enumerate(points):
            slots[i]=g.Slot(100+i,x-220,y)
        if changed:
            changed(slots)
        device=object.__new__(g.Device)
        device.fd,device.stream=42,f.stream
        packet=f.event(150,0,3,0)+f.event(at,0,0,0)+extra
        reads=[packet]
        if discarded is not None:
            reads.append(discarded)
        reads.append(BlockingIOError())
        with patch.object(g.os,"read",side_effect=reads), \
             patch.object(g,"snapshot",return_value=(0,slots)), \
             patch.object(g.select,"select",return_value=([],[],[])), \
             patch.object(g,"log"):
            device.read()

    def test_same_contacts_survive_mid_swipe_and_keep_start_time(self):
        for count in (3,4):
            with self.subTest(count=count):
                f,points=self.before_drop(count)
                before=f.rec.first
                pending=f.stream.pending_since
                self.drop(f,points)
                self.assertFalse(f.rec.blocked)
                self.assertEqual(f.rec.first,before)
                self.assertEqual(f.stream.pending_since,pending)
                self.assertEqual(len(f.rec.contacts),count)
                self.assertEqual(f.commands,[])
                f.move(220,[(x-320,y) for x,y in points])
                f.up(260,range(count))
                if count==3:
                    self.assertEqual(f.commands,["workspace next_on_output"])
                else:
                    # No configured swipe4_left; recognition remains valid.
                    self.assertIn("swipe4_left",f.logs)
                    self.assertEqual(f.commands,[])

    def test_snapshot_identity_mismatch_or_missing_contact_cancels(self):
        for change in (lambda s:setattr(s[1],"tracking",700),
                       lambda s:setattr(s[1],"tracking",-1),
                       lambda s:s.update({4:g.Slot(104,100,100)}),
                       lambda s:setattr(s[1],"x",-5)):
            with self.subTest(change=change):
                f,points=self.before_drop()
                self.drop(f,points,changed=change)
                self.assertTrue(f.rec.blocked)
                f.up(260,range(5))
                self.assertEqual(f.commands,[])
                f.down(300,[(600,650),(720,730),(840,810)])
                f.move(500,[(300,650),(420,730),(540,810)])
                f.up(540,range(3))
                self.assertEqual(f.commands,["workspace next_on_output"])

    def test_observed_tracking_change_in_discarded_data_cancels(self):
        for where in ("tail","drain"):
            f,points=self.before_drop()
            contradictory=f.event(170,3,57,999)
            self.drop(f,points,extra=contradictory if where=="tail" else b"",
                      discarded=contradictory if where=="drain" else None)
            self.assertTrue(f.rec.blocked)
            f.up(260,range(3))
            self.assertEqual(f.commands,[])

    def test_snapshot_reversal_and_duration_not_forgiven(self):
        f,points=self.before_drop()
        self.drop(f,points,changed=lambda s:[setattr(s[i],"x",x+100) for i,(x,y) in enumerate(points)])
        self.assertTrue(f.rec.blocked)
        f.up(260,range(3))
        self.assertEqual(f.commands,[])
        f,points=self.before_drop()
        self.drop(f,points)
        f.move(1100,[(x-320,y) for x,y in points])
        f.up(1140,range(3))
        self.assertEqual(f.commands,[])

    def test_tap_and_lift_phase_never_recovered(self):
        f,points=self.before_drop(2)
        self.drop(f,points)
        self.assertTrue(f.rec.blocked)
        f.up(260,range(2))
        self.assertEqual(f.commands,[])
        f,points=self.before_drop()
        f.up(130,[0])
        self.drop(f,points,changed=lambda s:setattr(s[0],"tracking",-1))
        self.assertTrue(f.rec.blocked)
        f.up(260,range(1,3))
        self.assertEqual(f.commands,[])

    def test_ordinary_snapshot_never_recovers_active_swipe(self):
        f,_=self.before_drop()
        f.stream.resync(0,copy.deepcopy(f.stream.slots))
        self.assertTrue(f.rec.blocked)
        f.up(260,range(3))
        self.assertEqual(f.commands,[])


if __name__=="__main__":
    unittest.main()
