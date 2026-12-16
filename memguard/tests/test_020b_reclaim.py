# SPDX-License-Identifier: GPL-2.0-or-later
"""020б: fake cgroup kernel and procfs in a private temporary directory.

No host cgroup changes, real process migration, real sway or sound required.
"""
from collections import defaultdict
from dataclasses import replace
import errno
import importlib.machinery
import importlib.util
import json
import time
import os
from pathlib import Path
import shutil
import subprocess
import stat
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from policy import validate_config
from reclaim import (Cgroups, Processes, Process, Reclaimer, SleepGate, View,
                     Window, SESSION, APPS, MIB, CG_PATH, group_for, parse_view, restore_root,
                     plan)
from reclaim_view import audio_pids, snapshot_view, snapshot_epoch, bounded_output
from test_memguard import ordinary,win
from policy import History


# Only owner metadata is simulated: mkdir, modes, umask and fchmod
# operate on real temporary directories without sudo.
_real_fstat=os.fstat


def root_directory_fstat(fd):
    st=_real_fstat(fd)
    if stat.S_ISDIR(st.st_mode):
        return SimpleNamespace(st_mode=st.st_mode,st_dev=st.st_dev,st_uid=0,st_gid=0)
    return st


class FakeKernel(Cgroups):
    def __init__(self, base, proc):
        self.proc=Path(proc)
        self.prefix=CG_PATH
        self.entries={}
        self.calls=[]
        self.fail=None
        super().__init__(os.getuid(),Processes(os.getuid(),proc),base)
        self.make(())
        self.set((),"cgroup.controllers","memory")
        self.set((),"memory.low","0")

    def path(self,group,name=""):
        return self.base.joinpath(*group,name)

    def set(self,group,name,value):
        self.path(group,name).write_text(str(value)+"\n")

    def make(self,group):
        self.path(group).mkdir(parents=True,exist_ok=True)
        for name,value in (("cgroup.type","domain"),("cgroup.procs",""),
                           ("cgroup.controllers","memory"),("cgroup.subtree_control",""),
                           ("memory.low","0"),("memory.current",str(400*MIB)),
                           ("memory.reclaim","")):
            if not self.path(group,name).exists():self.set(group,name,value)
        self.sync()

    def sync(self):
        for d in [self.base,*[p for p in self.base.rglob("*") if p.is_dir()]]:
            group=d.relative_to(self.base).parts
            self.set(group,"cgroup.procs"," ".join(str(p.pid) for p in self.entries.values() if p.group==group))
        for p in self.entries.values():
            d=self.proc/str(p.pid)
            d.mkdir(parents=True,exist_ok=True)
            (d/"status").write_text("Uid:\t"+str(os.getuid())+"\t"+(str(os.getuid())+"\t")*2+str(os.getuid())+"\n")
            fields=["S",str(p.parent)]+["0"]*17+[str(p.start)]
            (d/"stat").write_text(f"{p.pid} ({p.comm}) "+" ".join(fields)+"\n")
            (d/"cgroup").write_text("0::"+self.prefix+("/"+"/".join(p.group) if p.group else "")+"\n")
            if p.shell:
                argv=b"/usr/bin/python3\0/opt/sklo-shell/shell/main.py\0"
            elif p.terminal:
                argv=b"/usr/bin/python3\0-B\0/opt/sklo-shell/shell/terminal_backend.py\0--supervise\0"
            elif p.supervisor:
                argv=(b"/usr/bin/python3\0-B\0/opt/sklo-shell/shell/bin/shell-supervisor.py\0"
                      b"/usr/bin/python3\0/opt/sklo-shell/shell/main.py\0--config\0fixture\0")
            else:argv=b"fixture\0"
            (d/"cmdline").write_bytes(argv)

    def add(self,pid,parent,comm,group=(),shell=False,start=None,terminal=False,supervisor=False):
        self.entries[pid]=Process(pid,start or pid*10,parent,comm,group,shell,terminal,supervisor)
        self.sync()

    def remove(self,pid):
        self.entries.pop(pid)
        shutil.rmtree(self.proc/str(pid))
        self.sync()

    def ensure(self,group):
        self.make(group)
        with patch("reclaim.os.fstat",side_effect=root_directory_fstat):
            super().ensure(group)

    def write(self,group,name,value):
        self.calls.append((group,name,value))
        if self.fail==(group,name):raise OSError(errno.EAGAIN,"synthetic")
        if name=="cgroup.subtree_control":
            if self.pids(group):raise OSError(errno.EBUSY,"internal process")
            self.set(group,name,"memory")
        elif name=="memory.low":self.set(group,name,value)
        elif name=="memory.reclaim":self.set(group,name,value)
        else:raise AssertionError(name)

    def move(self,p,target):
        assert self.entries[p.pid]==p
        assert target!=() and target!=APPS
        assert not self.children(target)
        self.calls.append((p.group,"move",p.pid,target))
        self.entries[p.pid]=replace(p,group=target)
        self.sync()

    def _remove_leaf(self,group):
        assert not self.pids(group)
        assert not self.children(group)
        shutil.rmtree(self.path(group))
        self.calls.append((group,"remove",0))

    def reclaims(self):
        return [call for call in self.calls if call[1]=="memory.reclaim"]


class ReclaimTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        base=Path(t.name)
        self.cg=FakeKernel(base/"cgroup",base/"proc")
        self.cg.add(10,1,"dbus-run-sessio")
        self.cg.add(11,10,"sway")
        self.cg.add(16,11,"sh")
        self.cg.add(17,16,"python3",supervisor=True)
        self.cg.add(12,17,"python3",shell=True)
        self.cg.add(13,10,"pipewire")
        self.cg.add(18,12,"python3",terminal=True)
        self.cg.add(14,18,"bash")
        self.cg.add(15,14,"terminal-child")
        self.cg.add(19,12,"sklo-keyboard-h")
        self.cg.add(20,12,"chrome")
        self.cg.add(21,20,"chrome")
        self.cg.add(22,21,"chrome")
        self.cg.add(30,12,"editor")
        self.now=0.
        self.boot_offset=100.
        self.visible=set()
        self.used={}
        self.playing=[]
        self.power=True
        self.enabled=True
        self.fail_view=False
        self.session=(1,2)
        self.generation=(1,0)
        self.epoch=0
        self.logs=[]
        self.cfg=validate_config({})
        self.gate=SleepGate(30,clock=lambda:self.now,boottime=lambda:self.now+self.boot_offset)
        self.gate.until=0
        self.guard=Reclaimer(self.cfg,self.cg,self.view,lambda:self.playing,
            lambda:self.power,lambda:self.enabled,clock=lambda:self.now,sleep=self.gate,log=self.logs.append,
            epoch=lambda:(self.generation,self.session,self.epoch))
        # Existing focused tests model an already warmed-up service.
        # The restart test below constructs a fresh real gate.
        self.guard.startup_until=0

    def view(self):
        if self.fail_view:return None
        rows=[Window(100,12,"python3",False,0),
              Window(101,20,"google-chrome","chrome" not in self.visible,self.used.get("chrome",0)),
              Window(102,30,"editor","editor" not in self.visible,self.used.get("editor",0))]
        return View(self.session,self.epoch,tuple(rows),self.generation)

    def step(self,now):
        self.now=now
        self.guard.step()

    def test_move_leaves_protect_core_new_children_prune(self):
        self.step(0)
        chrome=group_for("google-chrome")
        editor=group_for("editor")
        self.assertEqual(self.cg.path((),"cgroup.procs").read_text().strip(),"")
        self.assertEqual(self.cg.path(APPS,"cgroup.procs").read_text().strip(),"")
        self.assertEqual(self.cg.entries[20].group,chrome)
        self.assertEqual(self.cg.entries[21].group,chrome)
        self.assertEqual(self.cg.entries[22].group,chrome)
        self.assertEqual(self.cg.entries[30].group,editor)
        for pid in (10,11,12,13,14,15,16,17,18,19):self.assertEqual(self.cg.entries[pid].group,SESSION)
        self.assertEqual(int(self.cg.path(SESSION,"memory.low").read_text()),400*MIB)
        self.assertEqual(int(self.cg.path((),"memory.low").read_text()),400*MIB)
        for group in ((),APPS):
            index=self.cg.calls.index((group,"cgroup.subtree_control","+memory"))
            if group==():
                self.assertEqual(sum(c[1]=="move" and c[0]==() for c in self.cg.calls[:index]),14)
        self.cg.add(23,21,"chrome",SESSION)
        self.step(3)
        self.assertEqual(self.cg.entries[23].group,chrome)
        for pid in (20,21,22,23):self.cg.remove(pid)
        self.fail_view=True
        self.step(6)
        self.assertTrue(self.cg.path(chrome).exists())
        self.fail_view=False
        self.guard.view=lambda:View(self.session,0,(Window(102,30,"editor",True,0),))
        self.step(9)
        self.assertFalse(self.cg.path(chrome).exists())
        self.assertTrue(self.cg.path(SESSION).exists())

    def test_timer_focus_visibility_repeat_and_partial(self):
        self.visible={"editor"}
        self.step(0)
        self.step(179.99)
        self.assertFalse(self.cg.reclaims())
        self.visible.add("chrome")
        self.step(180)
        self.visible.remove("chrome")
        self.step(181)
        self.step(360)
        self.assertFalse(self.cg.reclaims())
        chrome=group_for("google-chrome")
        self.cg.fail=(chrome,"memory.reclaim")
        self.step(361)
        self.assertEqual(self.cg.reclaims(),[(chrome,"memory.reclaim",128*MIB)])
        self.assertIn("запит виконано не повністю; фактичний обсяг невідомий",self.logs[-1])
        self.step(362)
        self.step(660)
        self.assertEqual(len(self.cg.reclaims()),1)
        self.cg.fail=None
        self.cg.set(chrome,"memory.current",100*MIB)
        self.step(661)
        self.assertEqual(self.cg.reclaims()[-1],(chrome,"memory.reclaim",50*MIB))
        self.assertEqual(len(self.cg.reclaims()),2)

    def test_focus_between_samples_and_multiple_windows(self):
        self.visible={"editor"}
        self.step(0)
        self.used["chrome"]=179
        self.step(180)
        self.assertFalse(self.cg.reclaims())
        original=self.view
        self.guard.view=lambda:replace(original(),windows=original().windows+
            (Window(103,20,"google-chrome",False,0),))
        self.step(400)
        self.assertFalse(self.cg.reclaims())
        self.guard.view=original
        self.step(401)
        self.step(581)
        self.assertEqual(len(self.cg.reclaims()),1)

    def test_audio_fail_closed_exclusion_and_final_focus(self):
        self.cfg=validate_config({"reclaim_exclude":["editor"]})
        self.guard.cfg=self.cfg
        self.step(0)
        self.playing=[{21,13}]
        self.step(180)
        self.assertFalse(self.cg.reclaims())
        for at,invalid in ((360,None),(541,[{9999}]),(722,[{13}])):
            self.playing=[]
            if at!=360:self.step(at-180)
            self.playing=invalid
            self.step(at)
            self.assertFalse(self.cg.reclaims())
            self.assertFalse(self.guard.background)
        def focus_during_audio():
            self.visible.add("chrome")
            return []
        self.guard.audio=focus_during_audio
        self.step(723);self.step(903)
        self.assertFalse(self.cg.reclaims())
        self.guard.audio=lambda:[]
        self.visible.clear()
        self.step(904)
        self.step(1084)
        self.assertEqual(len(self.cg.reclaims()),1)
        self.assertEqual(self.cg.entries[30].group,SESSION)

    def test_active_player_does_not_starve_another_app(self):
        self.step(0)
        self.playing=[{30,13}]
        self.step(180)
        self.assertEqual(self.cg.reclaims(),[(group_for("google-chrome"),"memory.reclaim",128*MIB)])
        self.playing=[]
        self.step(181)
        self.assertEqual(len(self.cg.reclaims()),1)
        self.step(240)
        self.assertEqual(len(self.cg.reclaims()),1)
        self.step(360) # first quiet observation, start a new interval
        self.assertEqual(len(self.cg.reclaims()),1)
        self.assertEqual(self.guard.background["editor"][0],360)
        self.step(480) # Chrome may reclaim again; editor still protected
        self.assertFalse(any(c[0]==group_for("editor") for c in self.cg.reclaims()))
        self.step(540) # rolling budget consumed by Chrome, defer editor
        self.step(780)
        self.assertEqual(self.cg.reclaims()[-1],(group_for("editor"),"memory.reclaim",128*MIB))

    def test_missing_memory_controller_and_symlink_are_fail_closed(self):
        self.cg.set((),"cgroup.controllers","cpu")
        self.step(0)
        self.assertFalse(self.cg.calls)
        self.assertTrue(all(p.group==() for p in self.cg.entries.values()))
        self.cg.set((),"cgroup.controllers","memory")
        outside=self.cg.base.parent/"unrelated"
        outside.mkdir()
        (self.cg.base/"session").symlink_to(outside,target_is_directory=True)
        self.step(181)
        self.assertFalse(self.cg.calls)
        self.assertEqual(list(outside.iterdir()),[])

    def test_resume_off_disabled_and_stale_ipc(self):
        self.visible={"editor"}
        self.step(0)
        self.power=False
        self.step(179)
        self.step(180)
        self.power=True
        self.boot_offset+=60
        self.step(181)
        self.step(210)
        self.assertFalse(self.cg.reclaims())
        self.step(211)
        self.step(390)
        self.assertFalse(self.cg.reclaims())
        self.fail_view=True
        self.step(391)
        self.fail_view=False
        self.step(392)
        self.step(572)
        self.assertEqual(len(self.cg.reclaims()),1)
        self.fail_view=True
        self.step(573)
        self.fail_view=False
        self.step(574)
        self.step(754) # repeat cooldown survives failed view
        self.assertEqual(len(self.cg.reclaims()),1)
        self.enabled=False
        self.step(872)
        self.assertEqual(len(self.cg.reclaims()),1)

    def test_delegation_failure_and_unknown_members_no_reclaim(self):
        self.cg.fail=((),"cgroup.subtree_control")
        self.step(0)
        self.step(181)
        self.assertFalse(self.cg.reclaims())
        self.assertEqual(len(self.logs),1)
        self.assertTrue(all(p.group==SESSION for p in self.cg.entries.values()))
        self.cg.fail=None
        self.visible={"editor"}
        self.step(182)
        chrome=group_for("google-chrome")
        self.cg.add(90,1,"unclassified",chrome)
        self.step(362)
        self.assertFalse(self.cg.reclaims())
        self.cg.remove(90)
        self.step(363)
        self.assertEqual(len(self.cg.reclaims()),1)
        self.cg.path(chrome).rename(self.cg.path(APPS+("unexpected",)))
        self.step(700)
        self.assertEqual(len(self.cg.reclaims()),1)

    def test_sleep_preparation_after_final_snapshot_blocks_write(self):
        self.visible={"editor"}
        self.step(0)
        # Change power precisely when memory.current has been read,
        # so the first two power checks have already returned true.
        original_attr=self.cg.get
        def attr(group,name,limit=65536):
            result=original_attr(group,name,limit)
            if name=="memory.current":self.power=False
            return result
        with patch.object(self.cg,"get",side_effect=attr):
            self.step(180)
        self.assertFalse(self.cg.reclaims())
        self.assertFalse(self.guard.background)
        self.power=True
        self.step(210)
        self.step(389)
        self.assertFalse(self.cg.reclaims())
        self.step(390)
        self.assertEqual(len(self.cg.reclaims()),1)

    def test_resume_during_power_query_starts_new_pause(self):
        self.now=200
        def query():
            self.boot_offset+=60
            return True
        self.assertFalse(self.gate.safe(query))
        self.assertEqual(self.gate.until,230)
        self.now=229
        self.assertFalse(self.gate.safe(lambda:True))
        self.now=230
        self.assertTrue(self.gate.safe(lambda:True))

    def test_final_audio_and_focus_and_epoch(self):
        self.visible={"editor"}
        self.step(0)
        calls=[]
        def audio():
            calls.append(1)
            return [] if len(calls)==1 else [{21,13}]
        self.guard.audio=audio
        self.step(180)
        self.assertEqual(len(calls),2)
        self.assertFalse(self.cg.reclaims())
        self.guard.audio=lambda:[]
        self.step(360) # first confirmed silence after final audio caught playback
        self.assertFalse(self.cg.reclaims())
        views=[]
        def view():
            views.append(1)
            if len(views)==2:self.visible.add("chrome")
            return self.view()
        self.guard.view=view
        self.step(540)
        self.assertFalse(self.cg.reclaims())
        self.guard.view=self.view
        self.visible.remove("chrome")
        self.step(541)
        self.guard.epoch=lambda:(self.generation,self.session,self.epoch+1)
        self.step(721)
        self.assertFalse(self.cg.reclaims())
        self.assertFalse(self.guard.background)
        self.guard.epoch=lambda:(self.generation,self.session,self.epoch)
        self.step(722);self.step(902)
        self.assertEqual(len(self.cg.reclaims()),1)

    def test_stale_final_audio_and_view_are_rejected(self):
        self.visible={"editor"}
        self.step(0)
        calls=[]
        def view():
            calls.append(1)
            if len(calls)==2:self.now+=1.01
            return self.view()
        self.guard.view=view
        self.step(180)
        self.assertFalse(self.cg.reclaims())
        self.guard.view=self.view
        def late_epoch():
            self.now+=1.01
            return self.generation,self.session,self.epoch
        self.guard.epoch=late_epoch
        self.step(182)
        self.assertFalse(self.cg.reclaims())
        self.guard.epoch=lambda:(self.generation,self.session,self.epoch)
        self.step(184)
        self.assertEqual(len(self.cg.reclaims()),1)

    def test_generation_loss_and_audio_failure_reset_all_not_cooldown(self):
        self.visible={"editor"}
        self.step(0)
        self.generation=(2,0)
        self.step(180)
        self.step(359)
        self.assertFalse(self.cg.reclaims())
        self.playing=None
        self.step(360)
        self.assertFalse(self.guard.background)
        self.playing=[]
        self.step(361);self.step(541)
        self.assertEqual(len(self.cg.reclaims()),1)
        self.generation=(2,1)  # history lost inside same helper
        self.step(542);self.step(722)
        self.assertEqual(len(self.cg.reclaims()),1)
        self.step(841)
        self.assertEqual(len(self.cg.reclaims()),2)

    def test_five_ready_global_interval_and_rolling_budget(self):
        for pid in (40,50,60):self.cg.add(pid,11,f"app{pid}")
        original=self.view
        self.guard.view=lambda:replace(original(),windows=original().windows+tuple(
            Window(pid+100,pid,f"app{pid}",True,0) for pid in (40,50,60)))
        self.step(0);self.step(180);self.step(239)
        self.assertEqual(len(self.cg.reclaims()),1)
        self.step(240)
        self.assertEqual(len(self.cg.reclaims()),2)
        self.assertEqual(sum(r[2] for r in self.cg.reclaims()),256*MIB)
        for t in (300,360,480,600,779):self.step(t)
        self.assertEqual(len(self.cg.reclaims()),2)
        self.step(780)
        self.assertEqual(len(self.cg.reclaims()),3)
        self.assertEqual(sum(n for _,n in self.guard.requests),256*MIB)

    def test_slow_write_backoff_and_three_fast_recover(self):
        self.visible={"editor"}
        self.step(0)
        original=self.cg.write
        def slow(group,name,value):
            original(group,name,value)
            if name=="memory.reclaim":self.now+=2.1
        with patch.object(self.cg,"write",side_effect=slow):self.step(180)
        self.assertEqual(self.guard.pause,120)
        self.assertTrue(self.guard.reduced)
        self.assertTrue(any("duration_ms=2100" in x for x in self.logs))
        self.visible.clear()
        self.step(183)
        self.step(363)
        self.assertEqual(self.cg.reclaims()[-1][2],64*MIB)
        self.step(483)
        self.assertEqual(self.cg.reclaims()[-1][2],64*MIB)
        self.step(783)
        self.assertEqual(self.cg.reclaims()[-1][2],64*MIB)
        self.assertEqual(self.guard.pause,60)
        self.assertFalse(self.guard.reduced)
        self.step(1083)
        self.assertEqual(self.cg.reclaims()[-1][2],128*MIB)

    def test_protected_children_return_unknown_stays(self):
        self.step(0)
        chrome=group_for("google-chrome")
        self.cg.add(23,21,"pipewire",chrome)
        self.cg.add(24,18,"terminal-child",chrome)
        self.cg.add(25,1,"unknown",chrome)
        self.step(3)
        self.assertEqual(self.cg.entries[23].group,SESSION)
        self.assertEqual(self.cg.entries[24].group,SESSION)
        self.assertEqual(self.cg.entries[25].group,chrome)
        self.step(183)
        self.assertFalse(any(c[0]==chrome for c in self.cg.reclaims()))

    def test_020b3_restart_cannot_bypass_budget_or_adaptive_pause(self):
        self.step(0);self.step(180);self.step(240)
        self.assertEqual(len(self.cg.reclaims()),2)
        self.guard.pause=1800  # previous process may have reached this limit
        self.guard=Reclaimer(self.cfg,self.cg,self.view,lambda:self.playing,
            lambda:self.power,lambda:self.enabled,clock=lambda:self.now,sleep=self.gate,log=self.logs.append,
            epoch=lambda:(self.generation,self.session,self.epoch))
        self.assertEqual(self.guard.startup_until,2040)
        for t in (240,420,839.99,840,1200,2039.99):
            self.step(t)
            self.assertEqual(len(self.cg.reclaims()),2)
        self.step(2040)
        self.assertEqual(len(self.cg.reclaims()),3)
        cfg=validate_config({"reclaim_repeat_s":3600})
        restart=Reclaimer(cfg,self.cg,self.view,lambda:[],lambda:True,lambda:True,
                         clock=lambda:self.now,sleep=self.gate)
        self.assertEqual(restart.startup_until,self.now+3600)
        self.assertEqual(restart._available(),0)

    def test_020b3_final_audio_duration_counts_toward_age(self):
        self.visible={"editor"}
        self.step(0)
        calls=[]
        def audio():
            calls.append(1)
            if len(calls)==2:self.now+=1.2
            return []
        self.guard.audio=audio
        self.step(180)
        self.assertEqual(len(calls),2)
        self.assertFalse(self.cg.reclaims())
        self.assertEqual(self.guard.diag_counts["stale"],1)
        self.assertAlmostEqual(self.guard.diag_ms["audio"],1200)
        self.guard.audio=lambda:[]
        self.step(182)
        self.assertEqual(len(self.cg.reclaims()),1)

    def test_020b3_final_memory_read_caps_and_never_increases_request(self):
        self.visible={"editor"}
        self.step(0)
        group=group_for("google-chrome")
        original=self.cg.get
        for now,initial,final,expected in ((180,400,60,30),(480,60,400,30)):
            reads=[]
            def current(g,name,limit=65536):
                if g==group and name=="memory.current":
                    reads.append(1)
                    return str((initial if len(reads)==1 else final)*MIB)
                return original(g,name,limit)
            with patch.object(self.cg,"get",side_effect=current):
                self.step(now)
            self.assertEqual(len(reads),2)
            self.assertEqual(self.cg.reclaims()[-1],(group,"memory.reclaim",expected*MIB))

    def test_020b3_slow_second_memory_read_or_new_epoch_skips(self):
        self.visible={"editor"}
        self.step(0)
        original=self.cg.get
        reads=[]
        def current(g,name,limit=65536):
            if name=="memory.current":
                reads.append(1)
                if len(reads)==2:self.now+=1.2
            return original(g,name,limit)
        with patch.object(self.cg,"get",side_effect=current):self.step(180)
        self.assertFalse(self.cg.reclaims())
        self.assertEqual(self.guard.diag_counts["stale"],1)
        reads.clear()
        def changed(g,name,limit=65536):
            if name=="memory.current":
                reads.append(1)
                if len(reads)==2:self.epoch+=1
            return original(g,name,limit)
        old=self.epoch
        skipped=self.guard.diag_counts["visibility"]
        self.guard.epoch=lambda:(self.generation,self.session,self.epoch)
        with patch.object(self.cg,"get",side_effect=changed):self.step(182)
        self.assertEqual(self.epoch,old+1)
        self.assertFalse(self.cg.reclaims())
        self.assertEqual(self.guard.diag_counts["visibility"],skipped+1)

    def test_020b3_migration_restore_failure_is_fatal(self):
        import reclaim
        self.step(0)
        process=self.cg.entries[20]
        # All opened controls are fake regular files in the private fixture.
        # A real temporary descriptor stands in for pidfd; no real PID move.
        with self.cg, open(self.cg.path(SESSION,"cgroup.procs"),"rb") as pin:
            with patch.object(reclaim.os,"pidfd_open",side_effect=lambda *_:os.dup(pin.fileno())), \
                 patch.object(reclaim.select,"select",return_value=([],[],[])), \
                 patch.object(reclaim.os,"geteuid",return_value=0), \
                 patch.object(reclaim.os,"getegid",return_value=0), \
                 patch.object(reclaim.os,"setegid"), \
                 patch.object(reclaim.os,"seteuid",side_effect=[None,PermissionError()]), \
                 patch.object(reclaim.os,"_exit",side_effect=SystemExit(2)) as fatal, \
                 patch("builtins.print") as log:
                with self.assertRaises(SystemExit) as exc:
                    Cgroups.move(self.cg,process,SESSION)
                self.assertEqual(exc.exception.code,2)
                fatal.assert_called_once_with(2)
                log.assert_called_once()
        self.assertEqual(self.cg.entries[20],process)

    def test_020b3_python_descendant_stays_but_blocks_reclaim(self):
        self.visible={"editor"}
        self.step(0)
        chrome=group_for("google-chrome")
        self.cg.add(23,21,"python3",chrome)
        self.assertTrue(self.cg.entries[23].protected)
        self.step(180)
        self.assertEqual(self.cg.entries[23].group,chrome)
        self.assertFalse(self.cg.reclaims())
        self.cg.remove(23)
        self.step(181);self.step(361)
        self.assertEqual(len(self.cg.reclaims()),1)

    def test_020b3_diagnostics_aggregated_and_rate_limited(self):
        self.visible={"editor","chrome"}
        self.step(0)
        self.visible.remove("chrome")
        self.step(1)
        self.power=False
        self.step(2)
        self.power=True
        self.step(32)
        self.playing=[{21,13}]
        self.step(212)
        self.playing=[]
        self.guard.startup_until=500
        self.step(392) # due, but global budget/startup gate blocks querying
        self.guard.startup_until=0
        self.step(393) # first confirmed silence, new full interval
        calls=[]
        def audio():
            calls.append(1)
            if len(calls)==2:self.now+=1.2
            return []
        self.guard.audio=audio
        self.step(573)
        self.guard.audio=lambda:[]
        self.step(575)
        self.step(599)
        self.assertFalse(any("діагностика" in x for x in self.logs))
        self.step(600)
        lines=[x for x in self.logs if "діагностика" in x]
        self.assertEqual(len(lines),1)
        fields=dict(field.split("=") for field in lines[0].split()[2:])
        self.assertTrue(all(v.isdecimal() for v in fields.values()))
        for key in ("stale","audio","visibility","sleep","budget","requests","ok"):
            self.assertGreater(int(fields[key]),0,key)
        self.assertEqual(int(fields["audio_max_ms"]),1200)
        self.assertNotIn("google-chrome",lines[0])
        self.step(1199)
        self.assertEqual(len([x for x in self.logs if "діагностика" in x]),1)
        self.step(1200)
        self.assertEqual(len([x for x in self.logs if "діагностика" in x]),2)

    def test_020b5_truncated_core_comm_blocks_plan_and_returns_to_session(self):
        chrome=group_for("google-chrome")
        self.visible={"editor"}
        self.step(0)
        # Real TASK_COMM_LEN-1 forms read through the procfs parser.
        for pid,comm in ((70,"dbus-run-sessio"),(71,"dbus-broker-lau")):
            self.assertEqual(len(comm.encode("ascii")),15)
            self.cg.add(pid,21,comm,chrome)
        with self.cg:
            members=self.cg.members()
        for pid in (70,71):
            self.assertTrue(members[pid].protected)
        self.assertNotIn("google-chrome",plan(self.view(),members,self.cfg))
        self.step(3)
        for pid in (70,71):
            self.assertEqual(self.cg.entries[pid].group,SESSION)
        for pid in (20,21,22):
            self.assertEqual(self.cg.entries[pid].group,chrome)
        self.assertFalse(self.cg.reclaims())

    def test_020b5_restart_limit_in_unit_section(self):
        from configparser import ConfigParser
        unit=ConfigParser(interpolation=None)
        unit.optionxform=str
        unit.read(Path(__file__).resolve().parents[1]/"sklo-memguard-reclaim.service")
        self.assertEqual(unit["Unit"].get("StartLimitIntervalSec"),"300s")
        self.assertEqual(unit["Unit"].get("StartLimitBurst"),"5")
        self.assertNotIn("StartLimitIntervalSec",unit["Service"])
        self.assertNotIn("StartLimitBurst",unit["Service"])
        self.assertEqual(unit["Service"]["Restart"],"on-failure")
        self.assertEqual(unit["Service"]["RestartPreventExitStatus"],"2")
        self.assertEqual(unit["Service"]["RestartSec"],"3s")

    def test_020b5_session_directory_repair_and_delegated_owner(self):
        # Actual chmod on temporary directories, synthetic ownership only.
        cg=Cgroups(os.getuid(),self.cg.processes,self.cg.base)
        session=self.cg.path(SESSION)
        previous=os.umask(0o077)
        try:
            with cg,patch.object(cg,"get",return_value="domain"), \
                 patch("reclaim.os.fstat",side_effect=root_directory_fstat):
                Cgroups.ensure(cg,SESSION)
                self.assertEqual(stat.S_IMODE(session.stat().st_mode),0o755)
                session.chmod(0o700)
                Cgroups.ensure(cg,SESSION)
                self.assertEqual(stat.S_IMODE(session.stat().st_mode),0o755)
                self.assertEqual(os.umask(0o077),0o077)
                # Existing DelegateSubgroup: preserve mode AND owner/group.
                session.chmod(0o700)
                cg.uid=1000
                ino=session.stat().st_ino
                def metadata(fd,uid,gid,wrong_device=False):
                    st=root_directory_fstat(fd)
                    if stat.S_ISDIR(st.st_mode) and _real_fstat(fd).st_ino==ino:
                        st.st_uid=uid
                        st.st_gid=gid
                        if wrong_device:st.st_dev+=1
                    return st
                with patch("reclaim.os.fstat",side_effect=lambda fd:metadata(fd,cg.uid,123)), \
                     patch("reclaim.os.fchmod") as chmod,patch("reclaim.os.fchown") as chown:
                    Cgroups.ensure(cg,SESSION)
                    chmod.assert_not_called();chown.assert_not_called()
                self.assertEqual(stat.S_IMODE(session.stat().st_mode),0o700)
                for uid,gid,wrong_device in ((12345,0,False),(0,0,True)):
                    with self.subTest(uid=uid,wrong_device=wrong_device), \
                         patch("reclaim.os.fstat",side_effect=lambda fd:metadata(fd,uid,gid,wrong_device)), \
                         patch("reclaim.os.fchmod") as chmod,patch("reclaim.os.fchown") as chown:
                        with self.assertRaises(ValueError):Cgroups.ensure(cg,SESSION)
                        chmod.assert_not_called();chown.assert_not_called()
                with patch("reclaim.os.fstat",side_effect=lambda fd:metadata(fd,0,123)), \
                     patch("reclaim.os.fchown") as chown:
                    Cgroups.ensure(cg,SESSION)
                    chown.assert_called_once()
                    self.assertEqual(chown.call_args.args[1:],(-1,0))
                self.assertEqual(stat.S_IMODE(session.stat().st_mode),0o755)
        finally:os.umask(previous)

    def test_020b4_real_launcher_tree_and_terminal_supervisors(self):
        chrome=group_for("google-chrome")
        self.visible={"editor"} # isolate Chrome from the one-request scheduler
        self.step(0)
        # Exact argv identifies the actual script, even though 062 receives
        # main.py as a later argument.
        with self.cg:
            members=self.cg.members()
        self.assertTrue(members[12].shell)
        self.assertTrue(members[17].supervisor)
        self.assertFalse(members[17].shell)
        self.assertTrue(members[18].terminal)
        self.assertFalse(members[18].shell)
        self.assertFalse(members[19].protected) # no window, not a candidate
        view=replace(self.view(),windows=self.view().windows+(
            Window(200,15,"terminal-child",True,0),))
        plans=plan(view,members,self.cfg)
        self.assertEqual(set(plans["google-chrome"][1]),{20,21,22})
        self.assertNotIn("terminal-child",plans)
        self.assertFalse(any(19 in m for _,m in plans.values()))
        # Protected processes in an app group must return, but its actual
        # launcher-descended Chrome processes must stay (no ping-pong).
        for pid in (12,17,18,14,15):
            self.cg.entries[pid]=replace(self.cg.entries[pid],group=chrome)
        self.cg.sync()
        self.cg.calls.clear()
        self.step(3)
        for pid in (12,17,18,14,15,19):
            self.assertEqual(self.cg.entries[pid].group,SESSION)
        self.assertFalse(any(c[1]=="move" and c[2] in (20,21,22) for c in self.cg.calls))
        self.step(180)
        self.assertTrue(any(c[0]==chrome for c in self.cg.reclaims()))

    def test_020b4_script_recognition_does_not_match_arguments(self):
        self.cg.add(70,12,"python3")
        p=self.cg.proc/"70"/"cmdline"
        for argv in (b"python3\0-c\0/opt/sklo-shell/shell/main.py\0",
                     b"python3\0fixture.py\0/opt/sklo-shell/shell/main.py\0",
                     b"python3\0-B\0/opt/sklo-shell/shell/terminal_backend.py\0--other\0--supervise\0"):
            p.write_bytes(argv)
            process=self.cg.processes.get(70)
            self.assertTrue(process.protected)
            self.assertFalse(process.shell or process.terminal or process.supervisor)

    def test_020b4_permissions_real_fs_umask_and_repair(self):
        # Cgroups.ensure itself, not FakeKernel.ensure. Actual mkdir and
        # chmod under service umask; only owner metadata and cgroup.type
        # are simulated because no root or cgroup mount is allowed.
        cg=Cgroups(os.getuid(),self.cg.processes,self.cg.base)
        previous=os.umask(0o077)
        try:
            with cg,patch.object(cg,"get",return_value="domain"), \
                 patch("reclaim.os.fstat",side_effect=root_directory_fstat):
                Cgroups.ensure(cg,APPS)
                leaf=group_for("google-chrome")
                Cgroups.ensure(cg,leaf)
                for group in (APPS,leaf):
                    path=self.cg.path(group)
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o755)
                    path.chmod(0o700)
                    Cgroups.ensure(cg,group)
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o755)
                # Rejected foreign owner: no chmod/chown on this directory.
                self.cg.path(leaf).chmod(0o700)
                def foreign(fd):
                    st=root_directory_fstat(fd)
                    if stat.S_ISDIR(st.st_mode) and _real_fstat(fd).st_ino==self.cg.path(leaf).stat().st_ino:
                        st.st_uid=12345
                    return st
                with patch("reclaim.os.fstat",side_effect=foreign), \
                     patch("reclaim.os.fchmod") as chmod,patch("reclaim.os.fchown") as chown:
                    with self.assertRaises(ValueError):Cgroups.ensure(cg,leaf)
                    chmod.assert_not_called();chown.assert_not_called()
                self.assertEqual(stat.S_IMODE(self.cg.path(leaf).stat().st_mode),0o700)
                with patch("reclaim.os.mkdir",side_effect=OSError(errno.EROFS,"fixture")):
                    with self.assertRaises(OSError):Cgroups.ensure(cg,leaf)
                self.assertEqual(os.umask(0o077),0o077)
        finally:os.umask(previous)

    def test_020b4_move_searchable_directory_as_delegated_uid(self):
        import reclaim
        previous=os.umask(0o077)
        try:self.step(0)
        finally:os.umask(previous)
        chrome=group_for("google-chrome")
        process=self.cg.entries[30]
        uid=[0];checked=[]
        real_open=os.open
        def opening(path,flags,*args,**kwargs):
            if path=="cgroup.procs" and flags&os.O_WRONLY and uid[0]==self.cg.uid:
                fd=kwargs["dir_fd"]
                self.assertEqual(stat.S_IMODE(_real_fstat(fd).st_mode),0o755)
                self.assertEqual(stat.S_IMODE(self.cg.path(APPS).stat().st_mode),0o755)
                checked.append(True)
            return real_open(path,flags,*args,**kwargs)
        with self.cg,open(self.cg.path(SESSION,"cgroup.procs"),"rb") as pin:
            with patch.object(reclaim.os,"pidfd_open",side_effect=lambda *_:os.dup(pin.fileno())), \
                 patch.object(reclaim.select,"select",return_value=([],[],[])), \
                 patch.object(reclaim.os,"geteuid",side_effect=lambda:uid[0]), \
                 patch.object(reclaim.os,"getegid",return_value=0), \
                 patch.object(reclaim.os,"setegid"), \
                 patch.object(reclaim.os,"seteuid",side_effect=lambda x:uid.__setitem__(0,x)), \
                 patch.object(reclaim.os,"open",side_effect=opening):
                Cgroups.move(self.cg,process,chrome)
        self.assertEqual(checked,[True])
        self.assertEqual(uid[0],0)

    def test_020b4_read_only_mount_restarts_not_missing_base(self):
        self.step(0)
        # Actual opened base fd, mocked mount flag.
        with patch("reclaim.os.fstatvfs",return_value=SimpleNamespace(f_flag=os.ST_RDONLY)):
            with self.assertRaises(SystemExit) as exc:self.step(180)
            self.assertEqual(exc.exception.code,1)
        self.assertIsNone(self.cg.fd)
        self.assertFalse(self.cg.reclaims())
        self.assertIn("перезапуск служби",self.logs[-1])
        # Writable mount reported but a control write/mkdir returns EROFS.
        with patch.object(self.cg,"prepare",side_effect=OSError(errno.EROFS,"fixture")):
            with self.assertRaises(SystemExit) as exc:self.step(181)
            self.assertEqual(exc.exception.code,1)
        self.assertIsNone(self.cg.fd)
        self.assertFalse(self.cg.reclaims())
        # Absent base: normal fail-closed retry, not a restart storm.
        with patch.object(self.cg,"base",self.cg.base/"absent"):
            self.step(182)
        self.assertTrue(self.guard.error)
        self.assertFalse(self.guard.background)

    def test_020b4_audio_four_minutes_short_pause_no_reclaim(self):
        self.visible={"editor"}
        self.playing=[{21,13}]
        self.step(0)
        with patch.object(self.guard,"audio",wraps=self.guard.audio) as audio:
            self.step(180)
            for t in range(183,241,3):self.step(t)
            self.assertEqual(audio.call_count,1)
            self.playing=[]
            self.step(242) # two seconds of silence after four minutes playback
            self.assertFalse(self.cg.reclaims())
            self.assertEqual(audio.call_count,1)
            self.playing=[{21,13}]
            self.step(243)
            self.step(360) # playback resumed, one bounded new audio query
            self.assertEqual(audio.call_count,2)
            self.assertFalse(self.cg.reclaims())
            self.playing=[]
            self.step(538)
            self.step(540) # first observed silence (not necessarily 180 s ago)
            self.assertEqual(audio.call_count,3)
            self.assertEqual(self.guard.background["google-chrome"][0],540)
            self.step(719.99)
            self.assertFalse(self.cg.reclaims())
            self.step(720)
            self.assertEqual(len(self.cg.reclaims()),1)
            self.assertEqual(audio.call_count,5) # early and final before write

    def test_020b4_members_disappeared_retry_then_skip_preserves_history(self):
        self.visible={"editor"}
        self.step(0)
        before=dict(self.guard.background)
        original=self.cg.pids
        for times in (1,2):
            stale=[times]
            def pids(group):
                value=original(group)
                if group==SESSION and stale[0]:
                    stale[0]-=1
                    return value|{999999}
                return value
            with patch.object(self.cg,"pids",side_effect=pids):
                self.step(100+times)
            self.assertEqual(stale[0],0)
            self.assertEqual(self.guard.background,before)
            self.assertFalse(self.guard.error)
            self.assertFalse(self.cg.reclaims())
        self.assertEqual(self.guard.diag_counts["membership"],1)
        self.step(180)
        self.assertEqual(len(self.cg.reclaims()),1)

    def test_020b4_foreign_uid_or_wrong_group_still_resets(self):
        self.step(0)
        original=self.cg.processes.get
        for reason in ("uid","group"):
            with self.subTest(reason=reason):
                def get(pid,**kw):
                    p=original(pid,**kw)
                    if pid!=20:return p
                    return None if reason=="uid" else replace(p,group=SESSION)
                with patch.object(self.cg.processes,"get",side_effect=get):
                    self.step(10)
                self.assertTrue(self.guard.error)
                self.assertFalse(self.guard.background)
                self.assertFalse(self.cg.reclaims())
                self.step(11)
                self.assertFalse(self.guard.error)

    def test_dry_run_never_mutates(self):
        self.guard.dry_run=True
        self.step(0)
        self.step(200)
        self.assertFalse(self.cg.calls)


class ReaderTests(unittest.TestCase):
    def test_audio_parser_running_vs_idle_and_unmapped(self):
        def client(pid,secure=88):
            return {"id":5,"type":"PipeWire:Interface:Client","info":{"props":{
                "application.process.id":str(pid),"pipewire.sec.pid":secure}}}
        def node(state="running",media="Stream/Output/Audio",client_id=5):
            return {"id":6,"type":"PipeWire:Interface:Node","info":{"state":state,
                "props":{"media.class":media,"client.id":client_id}}}
        self.assertEqual(audio_pids([client(20),node()]),[[20,88]])
        self.assertEqual(audio_pids([client(20),node("idle")]),[])
        self.assertEqual(audio_pids([client(20),node(media="Audio/Sink")]),[])
        for bad in ([],[client(20)],[node()],[client("bad"),node()],[client(20),node("error")],
                    [client(20),node("creating")],
                    [client(20),node(media="Stream/Output/Unknown")]):
            with self.subTest(bad=bad),self.assertRaises(ValueError):audio_pids(bad)

    def test_sway_snapshot_user_history_no_title(self):
        snap=ordinary(win(2,"google-chrome"),current=win(1,"google-chrome"))
        class IPC:
            events=True
            identity=(12,34)
            def snapshot(self,h):return snap
        data=snapshot_view(IPC(),History())
        parsed=parse_view(data)
        self.assertEqual(parsed.session,(12,34))
        rows=[w for w in parsed.windows if w.app=="google-chrome"]
        self.assertEqual(len(rows),2)
        self.assertEqual({w.hidden for w in rows},{True,False})
        self.assertEqual(set(data),{"session","epoch","windows","history_generation"})

    def test_epoch_pumps_queued_events_and_never_reconnects(self):
        history=History()
        class IPC:
            events=True
            identity=(12,34)
            count=0
            def verify(self):pass
            def pump(self,h):
                self.count+=1
                if self.count==2:
                    h.event("window",{"change":"focus","container":{"id":7}},42)
        ipc=IPC()
        self.assertEqual(snapshot_epoch(ipc,history,3),[3,12,34,1])
        self.assertEqual(history.windows[7],42)
        ipc.events=None
        with self.assertRaises(OSError):snapshot_epoch(ipc,history,3)

    def test_reader_view_and_epoch_share_child_generation(self):
        reader=self.entry().Reader(SimpleNamespace(pw_uid=1000))
        data={"session":[12,34],"epoch":5,"history_generation":2,"windows":[]}
        reader.generation=7
        with patch.object(reader,"query",side_effect=[data,[2,12,34,5]]):
            view=reader.view()
            self.assertEqual(reader.epoch(),(view.generation,view.session,view.epoch))
        reader.generation=8
        with patch.object(reader,"query",return_value=data):
            self.assertNotEqual(reader.view().generation,view.generation)

    def test_fake_pw_dump_command_and_bounded_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            executable=Path(tmp)/"pw-dump"
            graph=[{"id":1,"type":"PipeWire:Interface:Client","info":{"props":{
                "application.process.id":"20"}}},
                {"id":2,"type":"PipeWire:Interface:Node","info":{"state":"running",
                "props":{"media.class":"Stream/Output/Audio","client.id":1}}}]
            executable.write_text("#!/usr/bin/python3\nprint("+repr(json.dumps(graph))+")\n")
            executable.chmod(0o700)
            self.assertEqual(audio_pids(json.loads(bounded_output([str(executable)]))),[[20]])
            executable.write_text("#!/usr/bin/python3\nimport time; time.sleep(2)\n")
            with self.assertRaises(TimeoutError):bounded_output([str(executable)],timeout=.1)

    def entry(self):
        loader=importlib.machinery.SourceFileLoader("reclaim_entry",str(Path(__file__).resolve().parents[1]/"sklo-memguard-reclaim"))
        spec=importlib.util.spec_from_loader(loader.name,loader)
        entry=importlib.util.module_from_spec(spec);loader.exec_module(entry)
        return entry

    def test_reader_retains_unconfirmed_child_and_signals_as_user(self):
        entry=self.entry()
        log=[]
        reader=entry.Reader(SimpleNamespace(pw_uid=1000),log.append)
        child=Mock()
        child.stdin.closed=False
        child.wait.side_effect=subprocess.TimeoutExpired("fixture",.5)
        child.poll.return_value=None
        reader.child=child
        uid=[0];signals=[]
        def setuid(value):uid[0]=value
        def kill():
            signals.append(uid[0])
            raise PermissionError("fixture")
        child.kill.side_effect=kill
        with patch.object(entry.os,"geteuid",side_effect=lambda:uid[0]),patch.object(entry.os,"seteuid",side_effect=setuid),patch.object(entry.os,"getegid",return_value=0),patch.object(entry.os,"setegid"),patch.object(reader,"start") as start:
            self.assertFalse(reader.close())
            self.assertIs(reader.child,child)
            self.assertIsNone(reader.query(b"view\n",.1))
            start.assert_not_called()
            self.assertEqual(uid[0],0)
            self.assertEqual(signals,[1000,1000])
            self.assertEqual(len(log),1)
            child.wait.side_effect=None
            child.wait.return_value=0
            self.assertTrue(reader.close())
            self.assertIsNone(reader.child)

    def test_reader_hung_child_is_reaped_before_replacement(self):
        entry=self.entry()
        reader=entry.Reader(SimpleNamespace(pw_uid=os.getuid()))
        child=subprocess.Popen([sys.executable,"-B","-c","import time; time.sleep(20)"],
                               stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        reader.child=child
        try:
            # Actual child is owned by this unprivileged test runner.
            # Root restoration itself is exercised with mocked IDs below.
            with patch.object(entry,"restore_root") as restore:
                self.assertTrue(reader.close())
                restore.assert_called_once()
            self.assertIsNotNone(child.returncode)
            self.assertIsNone(reader.child)
            self.assertTrue(child.stdout.closed)
        finally:
            if child.poll() is None:child.kill();child.wait()
            child.stdin.close();child.stdout.close()

    def test_020b3_restore_root_failure_is_fatal(self):
        import reclaim
        for failure in ("uid","gid","wrong_uid","wrong_gid"):
            with self.subTest(failure=failure):
                logs=[]
                with patch.object(reclaim.os,"seteuid",side_effect=PermissionError() if failure=="uid" else None), \
                     patch.object(reclaim.os,"setegid",side_effect=PermissionError() if failure=="gid" else None), \
                     patch.object(reclaim.os,"geteuid",return_value=1000 if failure=="wrong_uid" else 0), \
                     patch.object(reclaim.os,"getegid",return_value=1000 if failure=="wrong_gid" else 0), \
                     patch.object(reclaim.os,"_exit",side_effect=SystemExit(2)) as fatal:
                    with self.assertRaises(SystemExit) as exc:restore_root(0,0,logs.append)
                    self.assertEqual(exc.exception.code,2)
                    fatal.assert_called_once_with(2)
                    self.assertEqual(len(logs),1)

    def test_020b3_reader_restore_failure_does_not_resume_query(self):
        entry=self.entry()
        logs=[]
        reader=entry.Reader(SimpleNamespace(pw_uid=1000),logs.append)
        child=Mock()
        child.stdin.closed=False
        child.wait.side_effect=subprocess.TimeoutExpired("fixture",.5)
        reader.child=child
        reader.retiring=True
        with patch.object(entry.os,"geteuid",return_value=0), \
             patch.object(entry.os,"getegid",return_value=0), \
             patch.object(entry.os,"seteuid",side_effect=[None,PermissionError()]), \
             patch.object(entry.os,"_exit",side_effect=SystemExit(2)) as fatal, \
             patch.object(reader,"start") as start:
            with self.assertRaises(SystemExit):reader.query(b"view\n",.1)
            fatal.assert_called_once_with(2)
            child.kill.assert_called_once()
            start.assert_not_called()
            self.assertIs(reader.child,child)
            self.assertEqual(len(logs),1)

    def test_screen_transition_and_logind_unknown(self):
        loader=importlib.machinery.SourceFileLoader("reclaim_entry",str(Path(__file__).resolve().parents[1]/"sklo-memguard-reclaim"))
        spec=importlib.util.spec_from_loader(loader.name,loader)
        entry=importlib.util.module_from_spec(spec);loader.exec_module(entry)
        with patch.object(entry,"read_small",side_effect=[b"0",b"0"]):
            self.assertFalse(entry.screen_on())
        with patch.object(entry,"screen_on",return_value=True),patch.object(entry,"bounded_output",return_value=b"b true"):
            self.assertFalse(entry.power_safe())
        with patch.object(entry,"screen_on",side_effect=[True,False]),patch.object(entry,"bounded_output",return_value=b"b false"):
            self.assertFalse(entry.power_safe())
        with patch.object(entry,"screen_on",return_value=True),patch.object(entry,"bounded_output",return_value=b"unknown"):
            self.assertFalse(entry.power_safe())

    def test_config_020b_bounds(self):
        cfg=validate_config({})
        self.assertEqual((cfg["reclaim_after_s"],cfg["reclaim_percent"],cfg["reclaim_max_mib"],
                          cfg["session_low_mib"],cfg["reclaim_resume_s"]),(180,50,128,400,30))
        for patch in ({"reclaim_percent":0},{"reclaim_percent":51},{"reclaim_max_mib":129},
                      {"reclaim_after_s":179},{"reclaim_repeat_s":299},
                      {"reclaim_global_interval_s":59},{"reclaim_budget_mib":257},
                      {"session_low_mib":1024},{"reclaim_enabled":1},
                      {"reclaim_exclude":["foo","FOO"]}):
            with self.assertRaises(ValueError):validate_config(patch)
        self.assertEqual(validate_config({"reclaim_percent":1,"reclaim_max_mib":1})["reclaim_max_mib"],1)
