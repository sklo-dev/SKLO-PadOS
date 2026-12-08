# SPDX-License-Identifier: GPL-2.0-or-later
"""Local UNIX IPC and evdev fixtures: no real compositor or sensor."""
import copy
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, call, patch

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
    def __init__(self,test,script,*,directory=None,name="sway.sock"):
        self.test = test
        self.temp = tempfile.TemporaryDirectory() if directory is None else None
        self.path = str(Path(self.temp.name if self.temp else directory) / name)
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
        if self.temp is not None:
            self.temp.cleanup()
        self.test.assertFalse(self.thread.is_alive(),"fixture server did not stop")
        if self.error:
            raise self.error


class IPCPressureTests(unittest.TestCase):
    def make_sway(self,server,timeout=g.IPC_TIMEOUT):
        logs=[]
        client=g.IPCClient(server.path,timeout)
        self.addCleanup(client.close)
        return g.Sway(copy.deepcopy(CONFIG),client=client,logger=logs.append,
                      preferences=lambda: dict(g.GESTURE_DEFAULTS, swipe3_left=True,
                                               swipe3_right=True)),logs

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

    def test_swaysock_from_environment_takes_priority(self):
        def script(server):
            with server.accept() as conn:
                self.assertEqual(request(conn), (g.GET_OUTPUTS, ""))
                reply(conn, g.GET_OUTPUTS, Fixture().output)

        server = Server(self, script)
        client = g.IPCClient()
        self.addCleanup(client.close)
        with patch.dict(os.environ, {"SWAYSOCK": server.path}), \
             patch.object(client, "reconnect_paths") as scan:
            self.assertEqual(client.request(g.GET_OUTPUTS), Fixture().output)
        scan.assert_not_called()

    def test_missing_swaysock_uses_default_directory(self):
        def script(server):
            with server.accept() as conn:
                self.assertEqual(request(conn), (g.GET_OUTPUTS, ""))
                reply(conn, g.GET_OUTPUTS, Fixture().output)

        server = Server(self, script, name="sway-ipc.default.sock")
        client = g.IPCClient()
        self.addCleanup(client.close)
        with patch.dict(os.environ), \
             patch.object(g, "SWAY_SOCKET_DIR", Path(server.path).parent):
            os.environ.pop("SWAYSOCK", None)
            self.assertEqual(client.request(g.GET_OUTPUTS), Fixture().output)

    def test_restart_skips_newer_unavailable_socket_and_filters_candidates(self):
        def script(server):
            with server.accept() as conn:
                self.assertEqual(request(conn), (g.GET_OUTPUTS, ""))
                reply(conn, g.GET_OUTPUTS, Fixture().output)
            server.listener.close()

        for unlink in (True, False):
            with self.subTest(unlink=unlink):
                old = Server(self, script, name="sway-ipc.old.sock")
                directory = Path(old.path).parent
                client = g.IPCClient()
                self.addCleanup(client.close)
                sway = g.Sway(copy.deepcopy(CONFIG), client=client, logger=Mock())
                with patch.dict(os.environ, {"SWAYSOCK": old.path}), \
                     socket.socket(socket.AF_UNIX) as stale, \
                     socket.socket(socket.AF_UNIX) as foreign, \
                     socket.socket(socket.AF_UNIX) as symlink_target:
                    self.assertIsNotNone(sway.geometry())
                    self.assertTrue(old.closed.wait(2))
                    if unlink:
                        Path(old.path).unlink()
                    stale_path = directory / "sway-ipc.stale.sock"
                    stale.bind(str(stale_path))
                    os.utime(stale_path, (300, 300))
                    new = Server(self, script, directory=directory, name="sway-ipc.new.sock")
                    os.utime(new.path, (200, 200))
                    (directory / "sway-ipc.regular.sock").touch()
                    target_path = directory / "target.sock"
                    symlink_target.bind(str(target_path))
                    os.utime(target_path, (500, 500))
                    (directory / "sway-ipc.symlink.sock").symlink_to(target_path)
                    foreign_path = directory / "sway-ipc.foreign.sock"
                    foreign.bind(str(foreign_path))
                    os.utime(foreign_path, (400, 400))
                    lstat = Path.lstat

                    def socket_info(path, *args, **kwargs):
                        info = lstat(path, *args, **kwargs)
                        if path == foreign_path:
                            return Mock(st_mode=info.st_mode, st_uid=os.getuid() + 1,
                                        st_mtime_ns=info.st_mtime_ns)
                        return info

                    with patch.object(Path, "lstat", socket_info), \
                         patch.object(client, "connect", wraps=client.connect) as connect:
                        self.assertIsNotNone(sway.geometry())
                    attempts = connect.call_args_list
                    self.assertEqual([attempt.args[0] for attempt in attempts],
                                     [Path(old.path), stale_path, Path(new.path)])
                    self.assertEqual(len({attempt.args[1] for attempt in attempts}), 1)
                    self.assertTrue(new.closed.wait(2))
                    self.assertEqual(new.accepts, 1)

    def test_no_valid_socket_reports_ipc_error_without_logging_paths(self):
        client = g.IPCClient()
        self.addCleanup(client.close)
        logs = []
        sway = g.Sway(copy.deepcopy(CONFIG), client=client, logger=logs.append)
        with tempfile.TemporaryDirectory() as directory:
            preferred = str(Path(directory) / "missing.sock")
            (Path(directory) / "sway-ipc.regular.sock").touch()
            with patch.dict(os.environ, {"SWAYSOCK": preferred}):
                with self.assertRaises(g.IPCError) as failure:
                    client.request(g.GET_OUTPUTS)
                self.assertEqual(str(failure.exception), "sway IPC failure")
                self.assertFalse(failure.exception.sent)
                self.assertIsNone(sway.geometry())
        self.assertEqual(logs, ["перепідключення IPC sway; повторна спроба",
                                "помилка IPC sway; служба продовжує роботу"])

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
                        time.sleep(0.7)
                        waiting.set()
                        time.sleep(1)  # slow reply, with the second gesture still fresh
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
            f.down(600,[(400,500),(520,580),(640,660)])
            f.move(800,[(700,500),(820,580),(940,660)])
            f.up(840,range(3))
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


class ActionWorkerTests(unittest.TestCase):
    def test_close_before_start_prevents_later_start(self):
        sway, logger = Mock(), Mock()
        worker = g.ActionWorker(sway, logger=logger)
        worker.close()
        worker.start()
        worker.close()
        self.assertIsNone(worker.thread.ident)
        self.assertFalse(worker.thread.is_alive())
        self.assertTrue(worker.jobs.empty())
        self.assertEqual(sway.mock_calls, [])
        logger.assert_not_called()

    def test_full_queue_is_discarded_on_close_with_worker_busy(self):
        entered, release = threading.Event(), threading.Event()
        sway, logger = Mock(), Mock()
        worker = g.ActionWorker(sway, logger=logger)
        closer = threading.Thread(target=worker.close, daemon=True)
        in_flight = g.Candidate(3, (), ())

        def handle(candidate):
            entered.set()
            release.wait(5)

        sway.handle.side_effect = handle
        worker.start()
        try:
            worker.handle(in_flight)
            self.assertTrue(entered.wait(2))
            for _ in range(6):
                worker.handle(g.Candidate(4, (), ()))
            self.assertTrue(worker.jobs.full())
            self.assertEqual(logger.call_args_list,
                             [call("черга жестів заповнена; дію пропущено")] * 2)
            closer.start()
            self.assertTrue(worker.stopping.wait(2))
            worker.handle(g.Candidate(4, (), ()))
            worker.discard_pending()
        finally:
            release.set()
            if closer.ident is None:
                worker.close()
            else:
                closer.join(2)
        self.assertFalse(closer.is_alive())
        self.assertFalse(worker.thread.is_alive())
        self.assertTrue(worker.jobs.empty())
        sway.handle.assert_called_once_with(in_flight)
        sway.close.assert_called_once()

    def test_expired_gesture_is_dropped_at_dispatch(self):
        release, finished = threading.Event(), threading.Event()
        sway, logger = Mock(), Mock()
        worker = g.ActionWorker(sway, logger=logger)
        expired = g.Candidate(3, (), ())
        boundary = g.Candidate(4, (), ())
        fresh = g.Candidate(2, (), (), tap=True)
        sway.geometry.side_effect = lambda: release.wait(5)

        def handle(candidate):
            if candidate is fresh:
                finished.set()

        sway.handle.side_effect = handle
        with patch.object(g.time, "monotonic", return_value=10) as clock:
            worker.start()
            try:
                worker.handle(expired)
                clock.return_value = 10.5
                worker.handle(boundary)
                clock.return_value = 12
                worker.handle(fresh)
                release.set()
                self.assertTrue(finished.wait(2))
            finally:
                release.set()
                worker.close()
        self.assertEqual(sway.handle.call_args_list, [call(boundary), call(fresh)])
        logger.assert_called_once_with("жест застарів у черзі; дію пропущено")

    def test_worker_survives_geometry_and_handle_exceptions(self):
        finished = threading.Event()
        sway, logger = Mock(), Mock()
        worker = g.ActionWorker(sway, logger=logger)
        first = g.Candidate(3, (), ())
        second = g.Candidate(4, (), ())
        sway.geometry.side_effect = RuntimeError("private geometry")

        def handle(candidate):
            if candidate is first:
                raise ValueError("private candidate")
            finished.set()

        sway.handle.side_effect = handle
        worker.start()
        try:
            worker.handle(first)
            worker.handle(second)
            self.assertTrue(finished.wait(2))
            self.assertTrue(worker.thread.is_alive())
        finally:
            worker.close()
        self.assertEqual(sway.handle.call_args_list, [call(first), call(second)])
        self.assertEqual(logger.call_args_list, [
            call("помилка запуску IPC (RuntimeError)"),
            call("помилка обробки дії (ValueError)"),
        ])

    def test_dead_worker_drops_new_gestures_and_logs_once(self):
        sway, logger = Mock(), Mock()
        sway.geometry.side_effect = SystemExit
        worker = g.ActionWorker(sway, logger=logger)
        worker.start()
        worker.thread.join(2)
        try:
            self.assertFalse(worker.thread.is_alive())
            candidate = g.Candidate(3, (), ())
            worker.handle(candidate)
            worker.handle(candidate)
            self.assertTrue(worker.jobs.empty())
            logger.assert_called_once_with("потік IPC sway зупинився; жести пропускаються")
        finally:
            worker.close()

    def test_close_logs_when_worker_outlasts_join(self):
        entered, release = threading.Event(), threading.Event()
        sway, logger = Mock(), Mock()
        worker = g.ActionWorker(sway, logger=logger)

        def geometry():
            entered.set()
            release.wait(5)

        sway.geometry.side_effect = geometry
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            with patch.object(worker, "JOIN_TIMEOUT", 0):
                worker.close()
            logger.assert_called_once_with("потік IPC sway не завершився вчасно")
            sway.close.assert_not_called()
        finally:
            release.set()
            worker.close()
        self.assertFalse(worker.thread.is_alive())
        sway.close.assert_called_once()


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

    def test_repeated_drop_before_report_blocks_recovery(self):
        f, points = self.before_drop()
        f.stream.feed(f.event(140, g.EV_SYN, g.SYN_DROPPED, 0))
        self.assertTrue(f.stream.recoverable)
        self.assertFalse(f.rec.blocked)
        f.stream.feed(f.event(150, g.EV_SYN, g.SYN_DROPPED, 0))
        self.assertFalse(f.stream.recoverable)
        self.assertTrue(f.rec.blocked)
        f.stream.feed(f.event(160, g.EV_SYN, g.SYN_REPORT, 0))
        self.assertTrue(f.stream.needs_snapshot)
        slots = {i: g.Slot(100 + i, x - 220, y) for i, (x, y) in enumerate(points)}
        slots.update({i: g.Slot() for i in range(len(points), 5)})
        f.stream.resync(0, slots, preserve=True)
        self.assertTrue(f.rec.blocked)
        f.move(220, [(x - 320, y) for x, y in points])
        f.up(260, range(3))
        self.assertEqual(f.commands, [])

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
