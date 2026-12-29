# SPDX-License-Identifier: GPL-2.0-or-later
"""Actual abrupt process exit, persistent active ring, same occurrence and ramp."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import os,sys,time
from pathlib import Path
from datetime import datetime,timezone
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from builtin_programs import AlarmStore
from programs_model import ProgramsModel
from time_client import occurrence_id
from alarm_ring import ramp
app=QGuiApplication([])
home=Path(sys.argv[1]);phase=sys.argv[2]
stamp=int(datetime(2026,12,12,7,0,tzinfo=timezone.utc).timestamp())
age=0 if phase=="fire" else 10 if phase in ("ahead","reboot","legacy") else 700 if phase=="back" else int(phase)
clock=[stamp-2 if phase=="fire" else stamp+3600 if phase=="ahead" else stamp+10 if phase=="back" else stamp+age]
mono=[100.0 if phase=="fire" else 102.0+age]
notices=[]
class Player:
    child=None
    error=""
    mode=""
    def __init__(self):self.starts=[]
    def begin(self,name,maximum,*,started=None,preview=False):
        self.mode="ring"
        self.starts.append((name,maximum,started))
    def stop(self):self.mode=""
    def silence(self):pass
    def tick(self):pass
player=Player()
row=dict(id="a"*32,hour=7,minute=0,days=list(range(7)),enabled=True,last="")
store=AlarmStore(home)
if phase=="fire":store.save([row])
if phase in ("reboot","legacy"):
    rows,rings,delivered=store.load_session()
    if phase=="reboot":
        rings[0]["boot_id"]="00000000-0000-0000-0000-000000000000"
    else:
        rings[0].pop("boot_id");rings[0].pop("started_boottime_ns")
    store.save(rows,rings=rings,delivered=delivered)
m=ProgramsModel(home=home,sound=True,alarm_player=player,
    wall=lambda:clock[0],monotonic=lambda:mono[0],countdown_clock=lambda:mono[0],
    zone=lambda:timezone.utc,alarm_clock=lambda:mono[0],
    notify=lambda title,body:notices.append((title,body)) or True)
m._timer.stop()
def until(check):
    deadline=time.monotonic()+3
    while not check():
        assert time.monotonic()<deadline
        QTest.qWait(20)
if phase=="fire":
    clock[0]+=2;mono[0]+=2;m.tick()
    until(lambda:not m.alarmSaving)
    assert m.ringing and len(player.starts)==1 and len(notices)==1
    assert store.load_session()[1][0]["occurrence"]==occurrence_id("a",row["id"],stamp)
    assert store.load_session()[1][0]["started_utc"]==stamp
    os._exit(0) # no stop(), destructors or final flush
elif phase in ("10","ahead"):
    assert m.ringing and len(player.starts)==1 and notices==[]
    assert player.starts[0][2]==mono[0]-10
    assert abs(ramp(mono[0]-player.starts[0][2],80)-ramp(10,80))<1e-10
    assert m.ringingAlarm["occurrence"]==occurrence_id("a",row["id"],stamp)
    os._exit(0)
elif phase in ("700","back","reboot","legacy"):
    assert not m.ringing and not player.starts
    until(lambda:not m.alarmSaving)
    assert notices==[("Будильник","Пропущений будильник 07:00")],notices
    assert not store.load_session()[1]
    os._exit(0)
else:
    m.tick();assert not m.ringing and not player.starts and notices==[]
    m.stop()
'''

@unittest.skipUnless(importlib.util.find_spec("PySide6"),"Потрібний PySide6")
class AlarmCrashTests(unittest.TestCase):
    def test_061_crash_restart_resume_and_expire(self):
        for sequence in (("fire","ahead","back","701"),("fire","reboot"),("fire","legacy")):
            with tempfile.TemporaryDirectory() as h:
                for phase in sequence:
                    with self.subTest(phase=phase):
                        result=subprocess.run([sys.executable,"-B","-c",SCRIPT,h,phase],
                            cwd=SHELL,env={**os.environ,"QT_QPA_PLATFORM":"offscreen"},
                            capture_output=True,text=True,timeout=12)
                        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
