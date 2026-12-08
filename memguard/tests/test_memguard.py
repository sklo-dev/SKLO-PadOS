# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic memory, preferences, windows and process identities only."""
import copy
import json
import os
from pathlib import Path
import runpy
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from policy import (DEFAULTS, History, Memory, Pressure, Snapshot, load_config,
                    read_memory, user_preferences, validate_config, workspace_state)
from guard import Guard, ProcessSignals


def memory(available=158, swap=0, some=30, full=11, total=1000):
    return Memory(available*1024, total*1024, swap*1024, some, full)


def win(id, app="editor", pid=None, **extra):
    return dict(id=id, app_id=app, pid=pid if pid is not None else id+10000,
                type="con", shell="xdg_shell", focused=False,
                name="private page title https://private.invalid/secret",
                sticky=False, scratchpad_state="none", nodes=[], floating_nodes=[], **extra)


def ws(name, windows, visible=False, focused=False, output="eDP-1"):
    if focused and windows:
        windows = [{**windows[0], "focused": True}, *windows[1:]]
    return dict(name=name, visible=visible, focused=focused, output=output), dict(
        type="workspace", name=name, focused=focused and not windows,
        nodes=windows, floating_nodes=[])


def sway_scene(*spaces, scratch=()):
    metadata = []
    outputs = {"__i3": [dict(type="workspace", name="__i3_scratch", focused=False,
                             nodes=[], floating_nodes=list(scratch))]}
    for data, node in spaces:
        metadata.append(data)
        outputs.setdefault(data["output"], []).append(node)
    tree = dict(type="root", nodes=[dict(type="output", name=name, nodes=nodes)
                                   for name, nodes in outputs.items()])
    return metadata, tree


def scene(*spaces, scratch=()):
    metadata, tree = sway_scene(*spaces, scratch=scratch)
    return Snapshot(workspace_state(metadata), tree)


def ordinary(*hidden, current=None, other_visible=()):
    return scene(ws("current", [current or win(1, "chrome-chatgpt")], True, True),
                 ws("hidden", list(hidden)),
                 ws("other-display", list(other_visible), True, output="HDMI-A-1"),
                 ws("дім", [win(99, "python3")]))


class ConfigMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cfg = load_config(ROOT / "memguard.example.json")

    def test_examples_and_invalid_config(self):
        self.assertEqual(self.cfg["cooldown_s"], 15)
        self.assertEqual(self.cfg["sigterm_app_ids"], frozenset())
        for data in ("{}", '{"interval_s":3}', json.dumps(DEFAULTS)):
            path = self.root / "cfg"
            path.write_text(data)
            self.assertEqual(load_config(path)["available_mib"], 200)
        for data in ('{"interval_s":0}', '{"cooldown_s":14}', '{"grace_s":9}',
                     '{"available_mib":true}', '{"psi_some":20,"psi_some_recover":20}',
                     '{"swap_free_percent":20,"swap_recover_percent":10}',
                     '{"psi_full":5,"psi_full_recover":6}', '{"notify":1}',
                     '{"x":1}', '{"interval_s":3,"interval_s":4}', '{"psi_some":NaN}',
                     '{"whitelist":["editor","EDITOR"]}', '{"sigterm_app_ids":["bad; kill"]}',
                     '{"whitelist":[3]}', ' ' * 8193, '{'):
            with self.subTest(data=data[:60]):
                path.write_text(data)
                with self.assertRaises((ValueError, RecursionError)):
                    load_config(path)

    def test_user_private_atomic_reload_and_fail_closed(self):
        directory = self.root / "sklo-shell"
        path = directory / "memguard.json"
        default = {"enabled": True, "available_mib": 200}
        self.assertEqual(user_preferences(path, self.cfg), (default, "missing"))
        directory.mkdir(mode=0o700)
        directory.chmod(0o700)
        self.assertEqual(user_preferences(path, self.cfg), (default, "missing"))
        directory.chmod(0o755)
        self.assertEqual(user_preferences(path, self.cfg), (default, "missing"))
        def replace(data, mode=0o600):
            tmp = directory / ".new"
            tmp.write_text(data)
            tmp.chmod(mode)
            os.replace(tmp, path)
        replace('{"enabled":false,"available_mib":260}')
        self.assertEqual(user_preferences(path, self.cfg), ({"enabled": False, "available_mib": 260}, "valid"))
        replace('{"enabled":true,"available_mib":320}')
        self.assertEqual(user_preferences(path, self.cfg), ({"enabled": True, "available_mib": 320}, "valid"))
        for bad in ('{', '{}', '{"enabled":true,"enabled":false,"available_mib":200}',
                    '{"enabled":true,"available_mib":63}', '{"enabled":1,"available_mib":200}',
                    '{"enabled":true,"available_mib":true}', ' ' * 4097):
            replace(bad)
            self.assertEqual(user_preferences(path, self.cfg), ({**default, "enabled": False}, "invalid"))
        replace(json.dumps(default), 0o644)
        self.assertEqual(user_preferences(path, self.cfg)[1], "invalid")
        replace(json.dumps(default))
        self.assertEqual(user_preferences(path, self.cfg), (default, "valid"))
        for mode in (0o775, 0o757):
            directory.chmod(mode)
            self.assertEqual(user_preferences(path, self.cfg)[1], "invalid")
        directory.chmod(0o700)
        self.assertEqual(user_preferences(path, self.cfg, uid=os.getuid()+1)[1], "invalid")
        path.unlink()
        path.symlink_to(self.root / "other")
        self.assertEqual(user_preferences(path, self.cfg)[1], "invalid")
        path.unlink()
        os.mkfifo(path, 0o600)
        self.assertEqual(user_preferences(path, self.cfg)[1], "invalid")

    def test_proc_parser_missing_invalid_and_no_swap(self):
        (self.root / "pressure").mkdir()
        info = self.root / "meminfo"
        psi = self.root / "pressure/memory"
        info.write_text("MemTotal: 2048000 kB\nMemAvailable: 161792 kB\nSwapTotal: 1777664 kB\nSwapFree: 1024 kB\n")
        psi.write_text("some avg10=30.00 avg60=4.00 avg300=0.00 total=5\nfull avg10=11.25 avg60=1.00 avg300=0.00 total=4\n")
        m = read_memory(self.root)
        self.assertEqual((m.available_kib, m.swap_total_kib, m.swap_free_kib, m.some, m.full),
                         (161792, 1777664, 1024, 30, 11.25))
        info.write_text("MemAvailable: 161792 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
        self.assertEqual(read_memory(self.root).swap_percent, 0)
        for bad in ("MemAvailable: 1 MB\nSwapTotal: 0 kB\nSwapFree: 0 kB",
                    "MemAvailable: 1 kB\nSwapTotal: 0 kB\nSwapFree: 1 kB",
                    "MemAvailable: 1 kB\nMemAvailable: 2 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB",
                    "SwapTotal: 0 kB\nSwapFree: 0 kB"):
            info.write_text(bad)
            with self.assertRaises(ValueError):
                read_memory(self.root)
        info.write_text("MemAvailable: 161792 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
        for bad in ("some avg10=nan\nfull avg10=1", "some avg10=101\nfull avg10=1",
                    "some avg10=1", "some avg10=1 avg10=2\nfull avg10=1",
                    "some avg10=1\nfull avg10=-1"):
            psi.write_text(bad)
            with self.assertRaises(ValueError):
                read_memory(self.root)
        psi.unlink()
        with self.assertRaises(OSError):
            read_memory(self.root)

    def test_pressure_boundaries_and_hysteresis(self):
        p = Pressure()
        c = self.cfg
        # Both memory and swap condition must hold, or either PSI exceeds limit.
        self.assertFalse(p.update(memory(200, 99, 20, 10), c, 200))
        self.assertFalse(p.update(memory(199, 100, 20, 10), c, 200))
        self.assertTrue(p.update(memory(199, 99, 20, 10), c, 200))
        self.assertTrue(p.update(memory(299, 199, 10, 5), c, 200))
        self.assertFalse(p.update(memory(300, 199, 10, 5), c, 200))
        self.assertTrue(p.update(memory(800, 900, 20.01, 0), c, 200))
        self.assertTrue(p.update(memory(800, 900, 10.01, 0), c, 200))
        self.assertFalse(p.update(memory(800, 900, 10, 5), c, 200))
        self.assertTrue(p.update(memory(800, 900, 0, 10.01), c, 200))
        self.assertFalse(p.update(memory(199, 200, 10, 5), c, 200))
        self.assertTrue(p.update(memory(250, 0, 0, 0), c, 260))
        self.assertTrue(p.update(memory(100, 0, 0, 0, total=0), c, 200))

    def test_pressure_triggers_recover_independently(self):
        p = Pressure()
        c = self.cfg
        self.assertFalse(p.update(memory(240, 150, 0, 0), c, 200))
        self.assertTrue(p.update(memory(240, 150, 22, 0), c, 200))
        self.assertFalse(p.update(memory(240, 150, 0, 0), c, 200))
        self.assertTrue(p.update(memory(240, 150, 22, 11), c, 200))
        self.assertTrue(p.update(memory(240, 150, 10, 6), c, 200))
        self.assertFalse(p.psi_some_active)
        self.assertFalse(p.update(memory(240, 150, 11, 5), c, 200))
        self.assertTrue(p.update(memory(199, 99, 22, 0), c, 200))
        self.assertTrue(p.update(memory(240, 150, 0, 0), c, 200))
        self.assertFalse(p.update(memory(240, 200, 0, 0), c, 200))


class WindowTests(unittest.TestCase):
    def test_lru_multiple_outputs_sticky_scratch_shell_whitelist(self):
        c = validate_config({"whitelist": ["keep"]})
        hidden = [win(2, "editor"), win(3, "chrome-claude.ai__-Default"),
                  win(4, "keep"), win(5, "python3"), win(6, "sm.puri.Squeekboard"),
                  {**win(7), "sticky": True}, {**win(8), "scratchpad_state": "changed"},
                  win(9, None), win(10, "bad\napp"), win(11, "editor", pid=10005),
                  {**win(15), "fullscreen_mode": 2}]
        s = scene(ws("active", [win(1)], True, True), ws("hidden", hidden),
                  ws("another visible", [win(12)], True, output="HDMI-A-1"),
                  ws("дім", [win(13)]), scratch=[win(14)])
        self.assertNotIn("__i3_scratch", s.workspaces)
        self.assertEqual(s.windows[14].workspace, "__i3_scratch")
        self.assertEqual([w.id for w in s.windows.values() if s.eligible(w, c)], [3, 2])
        h = History()
        self.assertEqual(h.choose(s, c).id, 2)  # unknown order: numeric ID tie
        h.event("window", {"change": "focus", "container": {"id": 2}}, 20)
        h.event("window", {"change": "focus", "container": {"id": 3}}, 10)
        self.assertEqual(h.choose(s, c).id, 3)
        h.event("window", {"change": "title", "container": {"id": 3, "name": "secret"}}, 99)
        self.assertEqual(h.last_used(s.windows[3]), 10)
        h.event("workspace", {"change": "focus", "current": {"name": "hidden"}}, 30)
        self.assertEqual(h.last_used(s.windows[3]), 30)
        self.assertEqual(h.choose(s, c).id, 2)
        h.event("window", {"change": "close", "container": {"id": 2}}, 40)
        self.assertNotIn(2, h.windows)

    def test_workspace_focus_keeps_window_just_left_newer_than_long_hidden(self):
        h = History()
        h.event("window", {"change": "focus", "container": {"id": 3}}, 5)
        h.event("workspace", {"change": "focus", "old": {"name": "just-left"},
                              "current": {"name": "active"}}, 10)
        snapshot = scene(ws("active", [win(1)], True, True),
                         ws("just-left", [win(2)]), ws("long-hidden", [win(3)]))
        self.assertEqual(h.last_used(snapshot.windows[2]), 10)
        self.assertEqual(h.choose(snapshot, validate_config({})).id, 3)

    def test_invalid_visibility_tree_focus_and_duplicate_ids_rejected(self):
        for state in ([], [{"name": "x", "visible": True, "focused": False}],
                      [{"name": "x", "visible": False, "focused": True}],
                      [{"name": "x", "visible": 1, "focused": True}],
                      [{"name": "x", "visible": True, "focused": True}]*2):
            with self.assertRaises(ValueError):
                workspace_state(state)
        a, t = ws("a", [win(1)], True, True)
        b, u = ws("b", [win(2)])
        meta = workspace_state([a,b])
        for nodes in ([t], [t, {**u, "focused": True}], [t, {**u, "nodes": [win(1)]}],
                      [t, {**u, "nodes": None}]):
            bad = {"type": "root", "nodes": [{"type": "output", "nodes": nodes}]}
            with self.assertRaises(ValueError):
                Snapshot(meta, bad)

    def test_floating_nodes_and_sticky_ancestor(self):
        a, t = ws("a", [win(1)], True, True)
        b, u = ws("b", [])
        u["floating_nodes"] = [{"type":"floating_con","sticky":True,"nodes":[win(2)]},
                                {"type":"floating_con","nodes":[win(3)]}]
        s = scene((a, t), (b, u))
        self.assertFalse(s.eligible(s.windows[2], validate_config({})))
        self.assertTrue(s.eligible(s.windows[3], validate_config({})))


class Signals:
    def __init__(self):
        self.captures, self.terms, self.releases = [], [], []
        self.valid = True

    def capture(self, w):
        self.captures.append(w.id)
        return ("token", w.id) if self.valid else None

    def terminate(self, w, token):
        self.terms.append((w.id, token))
        return self.valid

    def release(self, token):
        if token is not None:
            self.releases.append(token)


class Session:
    def __init__(self, snapshot):
        self.tree = snapshot
        self.commands = []
        self.snapshots = 0
        self.pumps = 0
        self.on_snapshot = None
        self.on_pump = None
        self.ack = True
        self.closed = False

    def snapshot(self, history):
        self.snapshots += 1
        if self.on_snapshot:
            self.on_snapshot(self, history)
        return self.tree

    def pump(self, history):
        self.pumps += 1
        if self.on_pump:
            self.on_pump(self, history)

    def verify(self):
        pass

    def close_window(self, window):
        self.commands.append(window.id)
        if isinstance(self.ack, Exception):
            raise self.ack
        return self.ack

    def close(self):
        self.closed = True


class Fixture:
    def __init__(self, *windows, dry=False, optin=(), snapshot=None):
        self.cfg = validate_config({"sigterm_app_ids": list(optin)})
        self.session = Session(snapshot or ordinary(*windows))
        self.now = 100
        self.memory = memory()
        self.prefs = {"enabled": True, "available_mib": 200}
        self.state = "valid"
        self.signals = Signals()
        self.notices, self.logs = [], []
        self.stopped = False
        self.guard = Guard(self.cfg, self.session, lambda: self.memory,
            lambda: (self.prefs, self.state), dry_run=dry, signals=self.signals,
            notifier=lambda *args: self.notices.append(args), log=self.logs.append,
            clock=lambda: self.now, stopped=lambda: self.stopped)

    def tick(self, dt=0):
        self.now += dt
        self.guard.step()


class GuardTests(unittest.TestCase):
    def test_soft_close_and_rate_limit_no_other_victim_during_grace(self):
        f = Fixture(win(2), win(3))
        f.tick()
        self.assertEqual(f.session.commands, [2])
        self.assertEqual(len(f.notices), 1)
        self.assertIsNotNone(f.guard.pending)
        f.tick(9)
        self.assertEqual(f.session.commands, [2])
        f.session.tree = ordinary(win(3))
        f.tick(1)
        self.assertIsNone(f.guard.pending)
        self.assertTrue(any("більше не відображається" in l for l in f.logs))
        f.tick(4)
        self.assertEqual(f.session.commands, [2])
        f.tick(1)
        self.assertEqual(f.session.commands, [2,3])
        self.assertFalse(f.signals.terms)
        self.assertNotIn("private", " ".join(f.logs))

    def test_chrome_shared_process_only_window_even_if_allowlisted(self):
        chrome = "chrome-claude.ai__-Default"
        f = Fixture(optin=[chrome], snapshot=ordinary(win(2,chrome,pid=20000),
                     current=win(1,"chrome-chatgpt",pid=20000)))
        f.tick()
        self.assertEqual(f.session.commands,[2])
        f.tick(10)
        self.assertIsNone(f.guard.pending)
        self.assertEqual(f.signals.captures,[])
        self.assertEqual(f.signals.terms,[])
        self.assertTrue(any("SIGTERM не дозволено" in l for l in f.logs))
        f.session.tree = ordinary(win(2,chrome,pid=20000))
        f.tick(60)
        f.tick(10)
        self.assertEqual(f.session.commands,[2,2])
        self.assertEqual(f.signals.captures,[])

    def test_optin_pidfd_only_after_grace_and_second_cooldown(self):
        f = Fixture(win(2),win(3),optin=["editor"])
        f.tick()
        self.assertEqual(f.signals.captures,[2])
        f.tick(9)
        self.assertEqual(f.signals.terms,[])
        f.tick(1)
        self.assertEqual(f.signals.terms,[(2,("token",2))])
        self.assertEqual(f.signals.releases,[("token",2)])
        f.tick(14)
        self.assertEqual(f.session.commands,[2])
        f.tick(1)
        self.assertEqual(f.session.commands,[2,3])

    def test_no_term_for_other_windows_same_pid_or_xwayland(self):
        for extra in ("shared","xwayland"):
            candidate = win(2,pid=20000)
            snap = ordinary(candidate, current=win(1,pid=20000)) if extra=="shared" else ordinary({**candidate,"shell":"xwayland"})
            f = Fixture(optin=["editor"],snapshot=snap)
            f.tick()
            self.assertEqual(f.session.commands,[2])
            f.tick(10)
            self.assertEqual(f.signals.captures,[])
            self.assertEqual(f.signals.terms,[])

    def test_focus_changed_in_fresh_snapshot_or_event_no_close(self):
        f = Fixture(win(2))
        def switch(session, _history):
            if session.snapshots==2:
                session.tree=scene(ws("current",[win(1)],True),ws("hidden",[win(2)],True,True))
        f.session.on_snapshot=switch
        f.tick()
        self.assertEqual(f.session.commands,[])
        f = Fixture(win(2))
        def focus(session,history):
            history.event("window",{"change":"focus","container":{"id":2}},f.now)
        f.session.on_pump=focus
        f.tick()
        self.assertEqual(f.session.commands,[])

    def test_signal_cancelled_if_window_seen_even_when_hidden_again(self):
        f = Fixture(win(2), optin=["editor"])
        f.tick()
        f.guard.history.event("workspace",{"change":"focus","current":{"name":"hidden"}},f.now+1)
        f.tick(10)
        self.assertIsNone(f.guard.pending)
        self.assertEqual(f.signals.terms,[])
        self.assertEqual(f.signals.releases,[("token",2)])

    def test_signal_cancelled_if_other_window_appears_or_identity_changes(self):
        for changed in (ordinary(win(2), win(7,pid=10002)),
                        ordinary(win(2,pid=33333)),
                        scene(ws("current",[win(1)],True),ws("hidden",[win(2)],True,True))):
            f = Fixture(win(2),optin=["editor"])
            f.tick()
            f.session.tree=changed
            f.tick(10)
            self.assertIsNone(f.guard.pending)
            self.assertFalse(f.signals.terms)
            self.assertEqual(f.signals.releases,[("token",2)])

    def test_switch_disable_and_pressure_recovery_cancel_pending(self):
        for mode in ("disabled","corrupt","normal","stopping"):
            f = Fixture(win(2), optin=["editor"])
            f.tick()
            if mode=="disabled":
                f.prefs["enabled"]=False
            elif mode=="corrupt":
                f.prefs["enabled"]=False
                f.state="invalid"
            elif mode=="stopping":
                f.stopped=True
            else:
                f.memory=memory(500,500,0,0)
            f.tick(10)
            self.assertIsNone(f.guard.pending)
            self.assertFalse(f.signals.terms)
            self.assertEqual(f.signals.releases,[("token",2)])

    def test_dry_run_no_close_signal_or_notification_rate_limited(self):
        f = Fixture(win(2),win(3),dry=True,optin=["editor"])
        f.tick()
        self.assertIn("dry-run",f.logs[-1])
        count=len(f.logs)
        f.tick(14)
        self.assertEqual(len(f.logs),count)
        f.tick(1)
        self.assertIn("dry-run",f.logs[-1])
        self.assertEqual(f.session.commands,[])
        self.assertEqual(f.signals.captures,[])
        self.assertEqual(f.signals.terms,[])
        self.assertEqual(f.notices,[])

    def test_rejected_close_and_lost_ack_never_signal_or_retry_early(self):
        for ack in (False,TimeoutError("private")):
            f = Fixture(win(2),win(3),optin=["editor"])
            f.session.ack=ack
            if isinstance(ack,Exception):
                with self.assertRaises(TimeoutError): f.tick()
                f.guard.disconnected()
            else:
                f.tick()
            self.assertIsNone(f.guard.pending)
            self.assertEqual(f.signals.releases,[("token",2)])
            f.tick(14)
            self.assertEqual(f.session.commands,[2])
            self.assertFalse(f.signals.terms)
            self.assertFalse(f.notices)
            # Even after reconnect, the just-attempted window is avoided
            # until its retry delay has expired, so the next victim is 3.
            f.session.ack=True
            f.tick(1)
            self.assertEqual(f.session.commands,[2,3])

    def test_no_actions_for_unavailable_sample_or_no_stable_tree(self):
        f = Fixture(win(2))
        f.guard.memory=lambda: (_ for _ in ()).throw(OSError("secret"))
        f.tick()
        f.tick(15)
        self.assertEqual(f.session.commands,[])
        self.assertEqual(f.session.snapshots,0)
        self.assertNotIn("secret"," ".join(f.logs))
        f.guard.memory=lambda: memory()
        f.session.tree=None
        f.tick()
        self.assertEqual(f.session.commands,[])

    def test_dryrun_cli_check_invalid_and_unit_policy(self):
        for valid in (True,False):
            with tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp)/"cfg"
                p.write_text("{}" if valid else '{"interval_s":0}')
                result=subprocess.run([sys.executable,"-B",str(ROOT/"sklo-memguard"),
                        "--config",str(p),"--check"],capture_output=True,text=True,timeout=5)
                self.assertEqual(result.returncode,0 if valid else 2)
        for args in ([],["--config"],["--config","x","--check","--dry-run"],
                     ["--config","x","--config","y"],["--unknown"]):
            result=subprocess.run([sys.executable,"-B",str(ROOT/"sklo-memguard"),*args],
                                  capture_output=True,text=True,timeout=5)
            self.assertEqual(result.returncode,2)
        unit=(ROOT/"sklo-memguard.service").read_text()
        for value in ("User=andriy","After=sklo-shell.service","PartOf=sklo-shell.service",
                      "WantedBy=sklo-shell.service","OOMScoreAdjust=-500",
                      "RestrictAddressFamilies=AF_UNIX","ProtectHome=tmpfs",
                      "RestartPreventExitStatus=2",
                      "BindReadOnlyPaths=-/home/andriy/.config/sklo-shell"):
            self.assertIn(value,unit)


class MainTests(unittest.TestCase):
    def test_main_seeds_history_on_connect_and_reconnect_in_normal_memory(self):
        main = runpy.run_path(str(ROOT / "sklo-memguard"))["main"]
        first = ordinary(win(2))
        second = scene(ws("new", [win(10)], True, True), ws("hidden", [win(11)]))
        connections = []
        snapshots = []
        sampled = []
        handlers = {}
        now = 100

        class ReconnectingSession:
            events = None

            def connect(self):
                connections.append(None)
                snapshots.append(0)
                self.events = object()

            def snapshot(self, history):
                connections[-1] = history
                snapshots[-1] += 1
                if snapshots[-1] == 1:
                    return None
                return first if len(connections) == 1 else second

            def pump(self, history, timeout):
                if len(connections) == 1 and len(sampled) == 3:
                    raise OSError("old subscription disconnected")
                if len(connections) == 2 and len(sampled) == 6:
                    handlers[signal.SIGTERM](signal.SIGTERM, None)
                sleep(timeout)

            def close(self):
                self.events = None

        def sleep(seconds):
            nonlocal now
            now += seconds

        def sample():
            history = connections[-1]
            sampled.append(dict(history.windows) if history is not None else {})
            return memory(800, 900, 0, 0)

        session = ReconnectingSession()
        with patch.dict(main.__globals__, {"Session": lambda *_: session, "read_memory": sample,
                                          "Guard": lambda *args, **kwargs: Guard(
                                              *args, clock=lambda: now, **kwargs),
                                          "user_preferences": lambda *_: ({"enabled": True,
                                              "available_mib": 200}, "valid")}), \
             patch("time.monotonic", side_effect=lambda: now), patch("time.sleep", side_effect=sleep), \
             patch("signal.signal", side_effect=handlers.__setitem__), \
             patch("os.getuid", return_value=1000), patch("builtins.print"):
            self.assertEqual(main(["--config", str(ROOT / "memguard.example.json"), "--dry-run"]), 0)
        self.assertEqual(sampled, [{}, {1: 103}, {1: 103}, {}, {10: 112}, {10: 112}])
        self.assertEqual(snapshots, [2, 2])
        self.assertIsNot(connections[0], connections[1])
        self.assertIsNone(session.events)


class NotificationTests(unittest.TestCase):
    def test_absence_or_remote_bus_is_not_error(self):
        from guard import notify
        with tempfile.TemporaryDirectory() as tmp, \
             patch("guard.os.access",return_value=False), \
             patch("guard.os.posix_spawn") as run:
            notify("editor","message",tmp)
            run.assert_not_called()
        with tempfile.TemporaryDirectory() as tmp, \
             patch("guard.os.access",return_value=True), \
             patch.dict(os.environ,{"DBUS_SESSION_BUS_ADDRESS":"tcp:host=invalid"},clear=True), \
             patch("guard.os.posix_spawn") as run:
            notify("editor","message",tmp)
            run.assert_not_called()
        with tempfile.TemporaryDirectory() as tmp, \
             patch("guard.os.access",return_value=True), \
             patch.dict(os.environ,{},clear=True), \
             patch("guard.os.posix_spawn") as run:
            notify("editor","message",tmp)
            run.assert_not_called()

    def test_local_notification_and_timeout_are_best_effort(self):
        from guard import notify
        with tempfile.TemporaryDirectory() as tmp, \
             patch("guard.os.access",return_value=True), \
             patch.dict(os.environ,{"DBUS_SESSION_BUS_ADDRESS":"unix:path=/fixture/bus"},clear=True), \
             patch("guard.os.posix_spawn", return_value=123) as spawn, \
             patch("guard.os.waitpid", side_effect=[(0, 0), (123, 0)]) as wait, \
             patch("guard.time.monotonic", side_effect=[100, 101]), \
             patch("guard.os.kill") as kill:
            notify("editor","message",tmp)
            args, kwargs = spawn.call_args
            self.assertEqual(args[0], "/usr/bin/notify-send")
            self.assertEqual(args[1],["/usr/bin/notify-send","--app-name=SKLO Memguard",
                "--expire-time=3000","--","Сторож пам'яті","editor: message"])
            self.assertEqual(args[2]["DBUS_SESSION_BUS_ADDRESS"], "unix:path=/fixture/bus")
            self.assertEqual(kwargs["file_actions"], [
                (os.POSIX_SPAWN_OPEN, fd, os.devnull, flags, 0)
                for fd, flags in ((0, os.O_RDONLY), (1, os.O_WRONLY), (2, os.O_WRONLY))])
            self.assertEqual([call.args for call in wait.call_args_list],
                             [(123, os.WNOHANG), (123, 0)])
            kill.assert_called_once_with(123, signal.SIGKILL)

    def test_real_notification_children_exit_or_are_killed_and_reaped(self):
        from guard import notify

        waitpid = os.waitpid
        spawn = os.posix_spawn
        for delay, exit_code in ((0.1, 0), (3, -signal.SIGKILL)):
            with self.subTest(exit_code=exit_code), tempfile.TemporaryDirectory() as tmp:
                program = Path(tmp) / "notify-fixture"
                program.write_text(f"#!{sys.executable}\nimport time\ntime.sleep({delay})\n")
                program.chmod(0o700)
                children = []
                reaped = []

                def track_spawn(*args, **kwargs):
                    pid = spawn(*args, **kwargs)
                    children.append(pid)
                    return pid

                def track_wait(pid, options):
                    result = waitpid(pid, options)
                    if result[0]:
                        reaped.append(result)
                    return result

                try:
                    with patch("guard.NOTIFY_PROGRAM", str(program)), \
                         patch.dict(os.environ, {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/fixture/bus"}), \
                         patch("guard.os.posix_spawn", side_effect=track_spawn), \
                         patch("guard.os.waitpid", side_effect=track_wait):
                        notify("editor", "message", tmp)
                    self.assertEqual(len(children), 1)
                    self.assertEqual(len(reaped), 1)
                    pid, status = reaped[0]
                    self.assertEqual(pid, children[0])
                    self.assertEqual(os.waitstatus_to_exitcode(status), exit_code)
                    with self.assertRaises(ChildProcessError):
                        waitpid(pid, os.WNOHANG)
                finally:
                    for pid in children:
                        try:
                            waitpid(pid, 0)
                        except ChildProcessError:
                            pass


class ProcessTests(unittest.TestCase):
    def test_process_identity_and_pid_reuse_with_mocked_pidfd_signal(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/"76543"
            directory.mkdir()
            uid=os.getuid()
            (directory/"status").write_text(f"Uid:\t{uid}\t{uid}\t{uid}\t{uid}\n")
            def write_stat(start):
                fields=["S"]+["0"]*18+[str(start)]
                (directory/"stat").write_text("76543 (editor ) title) "+" ".join(fields)+"\n")
            write_stat(123)
            (directory/"exe").symlink_to("/usr/bin/editor")
            signals=ProcessSignals(tmp)
            w=ordinary(win(2,pid=76543)).windows[2]
            fd=os.open("/dev/null",os.O_RDONLY)
            with patch("guard.os.pidfd_open",return_value=fd),patch("guard.signal.pidfd_send_signal") as send:
                token=signals.capture(w)
                self.assertEqual(token,(fd,("123","/usr/bin/editor")))
                self.assertTrue(signals.terminate(w,token))
                send.assert_called_once_with(fd,signal.SIGTERM)
                write_stat(456)
                self.assertFalse(signals.terminate(w,token))
                send.assert_called_once()
                signals.release(token)
            (directory/"exe").unlink()
            (directory/"exe").symlink_to("/usr/lib/chromium/chromium")
            self.assertIsNone(signals.capture(w))


if __name__=="__main__":
    unittest.main()
