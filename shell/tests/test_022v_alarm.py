# SPDX-License-Identifier: GPL-2.0-or-later
"""Alarm playback, secure persistence and sleep-aware scheduling without Qt."""
from datetime import datetime, timezone, timedelta
import fcntl
import os
from pathlib import Path
import struct
import tempfile
import unittest
import wave

from alarm_ring import AlarmSound, RingQueue, ramp, melody_choices, key_fd, keys_captured
from builtin_programs import AlarmStore, AlarmScheduler, ProgramError, next_alarm, alarm_occurrences
from time_client import occurrence_id


class Clock:
    def __init__(self, value=0):
        self.value = value

    def __call__(self):
        return self.value


class Child:
    def __init__(self):
        self.code = None

    def poll(self):
        return self.code

    def kill(self):
        self.code = -9

    def wait(self, timeout=None):
        return self.code


class PlaybackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.theme = Path(self.tmp.name)
        self.clock = Clock()
        self.calls = []
        self.children = []
        self.sound = AlarmSound(self.clock, theme=self.theme,
                                which=lambda name: '/fake/'+name if name == 'pw-play' else None,
                                popen=self.play)
        self.addCleanup(self.sound.stop)

    def play(self, args, **kwargs):
        self.assertTrue(all(c.poll() is not None for c in self.children))
        self.calls.append(args)
        child = Child()
        self.children.append(child)
        return child

    def repeat(self, t):
        self.sound.child.code = 0
        self.clock.value = t-.25
        self.sound.tick()
        self.clock.value = t
        self.sound.tick()

    def test_loop_and_gain_without_master_volume(self):
        (self.theme/'alarm-clock-elapsed.oga').touch()
        self.sound.begin('alarm-clock-elapsed', 80)
        self.assertAlmostEqual(float(self.calls[-1][1].split('=')[1]), .16)
        self.repeat(15)
        self.assertAlmostEqual(float(self.calls[-1][1].split('=')[1]), .48)
        self.repeat(30)
        self.assertAlmostEqual(float(self.calls[-1][1].split('=')[1]), .8)
        self.assertTrue(all(c[0] == '/fake/pw-play' for c in self.calls))
        self.sound.stop()
        self.assertIsNone(self.sound.child)
        self.assertEqual(self.children[-1].poll(), -9)
        self.clock.value = 31
        self.sound.tick()
        self.assertEqual(len(self.calls), 3)

    def test_deadline_kills_active_child(self):
        self.sound.begin('beep', 80)
        self.clock.value = 600
        self.sound.tick()
        self.assertFalse(self.sound.mode)
        self.assertIsNone(self.sound.child)
        self.assertEqual(self.children[-1].poll(), -9)

    def test_preview_once_and_cutoff(self):
        self.sound.begin('beep', 50, preview=True)
        self.assertAlmostEqual(float(self.calls[-1][1].split('=')[1]), .5)
        self.sound.child.code = 0
        self.sound.tick()
        self.clock.value = 1
        self.sound.tick()
        self.assertEqual(len(self.calls), 1)
        self.sound.begin('beep', 50, preview=True)
        self.clock.value = 6
        self.sound.tick()
        self.assertFalse(self.sound.mode)
        self.assertIsNone(self.sound.child)

    def test_missing_file_generated_pcm(self):
        self.sound.which = lambda name: '/fake/aplay' if name == 'aplay' else None
        self.sound.begin('alarm-clock-elapsed', 100)
        path = Path(self.calls[-1][-1])
        with wave.open(str(path), 'rb') as stream:
            self.assertEqual(stream.getnframes(), 16000)
            pcm = stream.readframes(16000)
        samples = struct.unpack('<16000h', pcm)
        self.assertGreater(max(samples), 1000)
        self.assertLessEqual(max(samples), 3200)
        self.sound.stop()
        self.assertFalse(path.exists())

    def test_failed_melody_uses_fallback(self):
        (self.theme/'bell.oga').touch()
        self.sound.begin('bell', 80)
        self.sound.child.code = 1
        self.sound.tick()
        self.clock.value = .4
        self.sound.tick()
        self.assertEqual(Path(self.calls[-1][-1]).name, 'beep.wav')

    def test_mute_does_not_end_ring(self):
        self.sound.begin('beep', 80)
        self.sound.silence()
        self.clock.value = 3
        self.sound.tick()
        self.assertEqual(self.sound.mode, 'ring')
        self.assertTrue(self.sound.muted)
        self.assertEqual(len(self.calls), 1)

    def test_no_player_reported(self):
        self.sound.which = lambda name: None
        self.sound.begin('beep', 80)
        self.assertTrue(self.sound.error)
        self.assertEqual(self.calls, [])

    def test_choices_only_existing_and_ramp_bounds(self):
        (self.theme/'bell.oga').touch()
        self.assertEqual([x['id'] for x in melody_choices(self.theme)], ['bell','beep'])
        self.assertAlmostEqual(ramp(-10,80), .16)
        self.assertAlmostEqual(ramp(100,80), .8)

    def test_live_lock_and_stale_file(self):
        self.assertFalse(keys_captured(self.theme))
        fd = key_fd(self.theme, create=True)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertTrue(keys_captured(self.theme))
        finally:
            os.close(fd)
        self.assertFalse(keys_captured(self.theme))

    def test_queue_dedup_and_missed(self):
        ring = RingQueue(self.clock)
        ring.add([{'id':'a'},{'id':'b'},{'id':'a'}])
        ring.muted = True
        self.assertEqual(ring.dismiss()['id'], 'a')
        self.assertFalse(ring.muted)
        self.assertEqual(ring.current['id'], 'b')
        self.clock.value = 599
        self.assertEqual(ring.expire(), [])
        self.clock.value = 600
        self.assertEqual([r['id'] for r in ring.expire()], ['b'])
        self.assertIsNone(ring.current)


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = AlarmStore(Path(self.tmp.name))
        self.zone = timezone.utc
        self.when = int(datetime(2026,12,12,7,tzinfo=self.zone).timestamp())
        self.row = dict(id='a'*32,hour=7,minute=0,days=list(range(7)),enabled=True,last='')

    def test_legacy_roundtrip_and_validation(self):
        self.store.save([self.row])
        self.assertEqual(self.store.load(), [self.row])
        for fields in (dict(melody='../bad'),dict(snooze_minutes=8),dict(alarm_volume=101),dict(snooze_count=-1),dict(title='')):
            with self.assertRaises(ProgramError):
                self.store.save([dict(self.row, **fields)])

    def test_061b_new_or_rescheduled_alarm_does_not_ring_retroactively(self):
        wall,mono=Clock(self.when-1),Clock(0)
        old=dict(self.row,hour=8)
        self.store.save([old])
        s=AlarmScheduler(self.store,lambda:self.zone,wall=wall,monotonic=mono)
        self.assertEqual(s.tick(),[])
        wall.value=self.when;mono.value=1
        new=dict(self.row,id="b"*32)
        s.replace([self.row,new])
        self.assertEqual(s.tick(),[])
        self.assertEqual(s.delivered,[])
        wall.value+=86400;mono.value+=86400
        self.assertEqual(len(s.tick()),2)

    def test_061b1_edit_floor_survives_ticks_and_clock_jumps(self):
        for delta in (-1,10):
            with self.subTest(delta=delta):
                self.store.save([])
                wall,mono=Clock(self.when+2),Clock(0)
                s=AlarmScheduler(self.store,lambda:self.zone,wall=wall,monotonic=mono)
                s.replace([self.row])
                wall.value+=1;mono.value+=1
                self.assertEqual(s.tick(),[])
                self.assertIn(self.row["id"],s._edit_floor)
                wall.value+=3;mono.value+=3
                self.assertEqual(s.tick(),[])
                # A backward NTP step or a discontinuity after four seconds
                # must not bring back 07:00, before creation at 07:00:02.
                wall.value+=delta;mono.value+=1
                self.assertEqual(s.tick(),[])
                self.assertEqual(s.delivered,[])
                wall.value=self.when+122;mono.value+=130
                self.assertEqual(s.tick(),[])
                self.assertNotIn(self.row["id"],s._edit_floor)

    def test_061b1_floor_in_future_during_ntp_backward(self):
        wall,mono=Clock(self.when+1),Clock(0)
        self.store.save([])
        s=AlarmScheduler(self.store,lambda:self.zone,wall=wall,monotonic=mono)
        s.replace([self.row])
        wall.value-=1;mono.value+=1
        self.assertEqual(s.tick(),[])
        self.assertEqual(s.delivered,[])

    def test_061b1_duplicate_regular_does_not_reset_snooze(self):
        row=dict(self.row,snooze_count=3,snooze_until=self.when+540)
        key=occurrence_id("a",row["id"],self.when)
        self.store.save([row],rings=[],delivered=[key])
        wall,mono=Clock(self.when-1),Clock(0)
        s=AlarmScheduler(self.store,lambda:self.zone,wall=wall,monotonic=mono)
        wall.value+=2;mono.value+=2
        self.assertEqual(s.tick(),[])
        self.assertEqual(s.rows,[row])
        # Mixed duplicate regular + fresh snooze: only snooze is consumed.
        row=dict(row,snooze_until=self.when+30)
        self.store.save([row],rings=[],delivered=[key])
        wall.value=self.when-1
        s=AlarmScheduler(self.store,lambda:self.zone,wall=wall,monotonic=mono)
        wall.value=self.when+30;mono.value+=31
        due=s.tick()
        self.assertEqual(due,[dict(row,snooze_until=0)])
        self.assertEqual(s.fired[row["id"]],self.when+30)

    def test_061b_rows_only_save_keeps_session_v2(self):
        import json
        key=occurrence_id("a",self.row["id"],self.when)
        ring=dict(row=self.row,occurrence=key,utc=self.when,started_utc=self.when,
                  ring_time="07:00",boot_id="11111111-1111-1111-1111-111111111111",
                  started_boottime_ns=1)
        self.store.save([self.row],rings=[ring],delivered=[key])
        updated=dict(self.row,hour=8)
        self.store.save([updated])
        self.assertEqual(self.store.load_session(),([updated],[ring],[key]))
        path=Path(self.tmp.name)/".config/sklo-shell/alarms.json"
        self.assertEqual(json.loads(path.read_bytes())["version"],2)

    def test_snooze_persist_and_wake_plan(self):
        stamp = self.when+9*60
        row = dict(self.row,last='2026-12-12',snooze_until=stamp,snooze_count=1,snooze_minutes=9)
        self.store.save([row])
        self.assertEqual(self.store.load(), [row])
        plan = alarm_occurrences(self.store.load(),self.when,self.zone)
        self.assertEqual(plan[0],(occurrence_id('a',row['id'],stamp),stamp))
        self.assertEqual(plan[1][1],self.when+86400)
        self.assertEqual(next_alarm(dict(row,enabled=False),self.when,self.zone),None)

    def test_snooze_after_sleep_and_no_duplicate(self):
        stamp = self.when+540
        row = dict(self.row,last='2026-12-12',snooze_until=stamp,snooze_count=1)
        self.store.save([row])
        wall,mono,boot = Clock(self.when+10),Clock(0),Clock(0)
        s = AlarmScheduler(self.store,lambda:self.zone,wall=wall,monotonic=mono,resume_clock=boot)
        self.assertEqual(s.tick(),[])
        wall.value = stamp+2
        boot.value = 532
        mono.value = 1
        due = s.tick()
        self.assertEqual(len(due),1)
        self.assertEqual(due[0]['snooze_count'],1)
        self.assertEqual(due[0]['snooze_until'],0)
        self.store.save(s.rows)
        wall.value += 1
        mono.value += 1
        boot.value += 1
        self.assertEqual(s.tick(),[])
        restarted = AlarmScheduler(self.store,lambda:self.zone,wall=wall,monotonic=mono,resume_clock=boot)
        self.assertEqual(restarted.tick(),[])

    def test_061_clock_jump_history_persists_across_restart(self):
        wall,mono=Clock(self.when-2),Clock(0)
        self.store.save([self.row])
        s=AlarmScheduler(self.store,lambda:self.zone,wall=wall,monotonic=mono)
        wall.value+=8;mono.value+=1
        self.assertEqual(len(s.tick()),1)
        first=s.delivered[0]
        self.store.save(s.rows,rings=[],delivered=s.delivered)
        wall.value+=86400;mono.value+=1
        s=AlarmScheduler(self.store,lambda:self.zone,wall=wall,monotonic=mono)
        wall.value-=86400;mono.value+=1
        self.assertEqual(s.tick(),[])
        wall.value+=86400;mono.value+=1
        self.assertEqual(len(s.tick()),1)
        self.assertEqual(len(s.delivered),2)
        wall.value-=86400;mono.value+=1
        self.assertEqual(s.tick(),[])
        wall.value+=86400;mono.value+=1
        self.assertEqual(s.tick(),[])
        self.assertIn(first,s.delivered)

    def test_061_timezone_change_rechecks_nearby_occurrence(self):
        wall,mono=Clock(self.when+6),Clock(0)
        self.store.save([self.row])
        zones=[timezone(timedelta(hours=1))]
        s=AlarmScheduler(self.store,lambda:zones[0],wall=wall,monotonic=mono)
        zones[0]=timezone.utc
        self.assertEqual(len(s.tick()),1)
        self.assertEqual(s.tick(),[])

    def test_regular_resets_snooze_count(self):
        self.store.save([dict(self.row,last='2026-12-11',snooze_count=4,snooze_until=0)])
        wall,mono = Clock(self.when-1),Clock(0)
        s = AlarmScheduler(self.store,lambda:self.zone,wall=wall,monotonic=mono)
        wall.value += 1
        mono.value += 1
        due = s.tick()
        self.assertEqual(due[0]['snooze_count'],0)
        self.assertEqual(due[0]['last'],'2026-12-12')


if __name__ == '__main__':
    unittest.main()
