# SPDX-License-Identifier: GPL-2.0-or-later
"""042: real private filesystem, no Qt or user files."""
from pathlib import Path
import errno
import os
import tempfile
import unittest
from unittest.mock import patch
from builtin_programs import Notes,ProgramError,TRASH_DAY_NS,TRASH_RETENTION_NS,TRASH_PURGE_MARKER,TRASH_DATE_WARNING,TRASH_JUMP_NS,TRASH_CLOCK_SKEW_NS

class TrashTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home=Path(self.temp.name)
        self.notes=Notes(self.home)
        self.enterContext(patch("builtin_programs.ntp_synchronized",return_value=True))
        self.path=self.home/"Документи"/"Нотатки"
        self.trash=self.path/".Trash"
    def put(self,text):
        ident=self.notes.create()
        self.notes.save(ident,text)
        self.notes.trash(ident)
        return ident,next(r["id"] for r in self.notes.trash_listing() if r["id"].startswith(ident+"-"))
    def test_empty_and_roundtrip(self):
        self.assertEqual(self.notes.trash_listing(),[])
        ident,name=self.put("Назва\nТекст")
        row,=self.notes.trash_listing()
        self.assertEqual((row["id"],row["title"],row["preview"]),(name,"Назва","Назва\nТекст"))
        self.assertEqual(row["deletedAt"],0)
        self.assertEqual(row["daysLeft"],-1)
        self.assertEqual(self.notes.restore_trash(name),"")
        self.assertEqual(self.notes.load(ident),"Назва\nТекст")
        self.assertEqual(self.notes.trash_listing(),[])
        self.assertEqual((self.path/(ident+".txt")).stat().st_mode&0o777,0o600)
    def test_restore_collision_does_not_overwrite(self):
        ident,name=self.put("old")
        existing=self.path/(ident+".txt")
        existing.write_text("new");existing.chmod(0o600)
        self.notes.restore_trash(name)
        self.assertEqual(existing.read_text(),"new")
        self.assertEqual({self.notes.load(r["id"]) for r in self.notes.list()},{"old","new"})
        self.assertEqual(self.notes.trash_listing(),[])
    def test_restore_limit_and_failure_preserve_source(self):
        ident,name=self.put("safe")
        other=self.notes.create()
        with patch("builtin_programs.MAX_NOTES",1):
            with self.assertRaises(ProgramError):self.notes.restore_trash(name)
        with patch.object(self.notes,"_rename_noreplace",side_effect=OSError(errno.EOPNOTSUPP,"injected")):
            with self.assertRaises(OSError):self.notes.restore_trash(name)
        self.assertEqual((self.trash/name).read_text(),"safe")
        self.assertFalse((self.path/(ident+".txt")).exists())
        self.assertEqual(self.notes.load(other),"")
    def test_restore_fsync_warning_and_no_double_delete(self):
        ident,name=self.put("safe")
        with patch("builtin_programs.os.fsync",side_effect=OSError("injected")):
            self.assertIn("відновлено",self.notes.restore_trash(name))
        self.assertEqual(self.notes.load(ident),"safe")
        self.assertFalse((self.trash/name).exists())
        with self.assertRaises(FileNotFoundError):self.notes.restore_trash(name)
    def test_delete_selected_and_clear(self):
        _,a=self.put("a");_,b=self.put("b");_,c=self.put("c")
        self.notes.delete_trash(b)
        self.assertEqual({r["id"] for r in self.notes.trash_listing()},{a,c})
        self.assertFalse((self.trash/b).exists())
        with self.assertRaises(FileNotFoundError):self.notes.delete_trash(b)
        unrelated=self.trash/"keep.txt";unrelated.write_text("untouched")
        self.notes.clear_trash(dict(self.notes._trash_snapshot))
        self.assertEqual(self.notes.trash_listing(),[])
        self.assertEqual(unrelated.read_text(),"untouched")
    def test_bad_ids_and_unsafe_links(self):
        ident,name=self.put("safe")
        outside=self.home/"outside";outside.write_text("keep");outside.chmod(0o600)
        for value in ("../outside",ident+".txt","",None):
            for fn in (self.notes.restore_trash,self.notes.delete_trash):
                with self.assertRaises(ProgramError):fn(value)
        (self.trash/name).unlink()
        for create in (lambda:(self.trash/name).symlink_to(outside),lambda:os.link(outside,self.trash/name)):
            create()
            for fn in (self.notes.restore_trash,self.notes.delete_trash):
                with self.assertRaises((OSError,ProgramError)):fn(name)
            with self.assertRaises(ProgramError):self.notes.trash_listing()
            (self.trash/name).unlink()
        self.assertEqual(outside.read_text(),"keep")
    def test_corrupt_content_cannot_restore_but_can_remove(self):
        ident,name=self.put("safe")
        (self.trash/name).write_bytes(b"\xff")
        self.assertEqual(self.notes.trash_listing()[0]["title"],"Недоступна нотатка")
        with self.assertRaises(ValueError):self.notes.restore_trash(name)
        self.assertFalse((self.path/(ident+".txt")).exists())
        self.notes.delete_trash(name)
        self.assertEqual(self.notes.trash_listing(),[])
    def test_054_expiry_and_persisted_daily_limit(self):
        now=1800000000000000000
        self.trash.mkdir(parents=True,mode=0o700)
        def note(stamp,ident):
            name=ident*32+"-"+str(stamp)+"-"+"a"*32+".txt"
            path=self.trash/name
            path.write_text("fixture");path.chmod(0o600)
            return name
        old=note(now-TRASH_RETENTION_NS-1,"a")
        boundary=note(now-29*TRASH_DAY_NS,"b")
        recent=note(now-28*TRASH_DAY_NS,"c")
        future=note(now+1,"d")
        legacy="e"*32+"-"+"f"*32+".txt"
        (self.trash/legacy).write_text("legacy");(self.trash/legacy).chmod(0o600)
        # Match the private directory requirements under either umask.
        self.path.chmod(0o700)
        marker=self.trash/TRASH_PURGE_MARKER
        marker.write_text(str(now-TRASH_DAY_NS)+"\n");marker.chmod(0o600)
        with patch("builtin_programs.boot_ns",return_value=TRASH_DAY_NS), patch("builtin_programs.time.time_ns",return_value=now):
            self.assertEqual(self.notes.listing("")[1],"")
            self.assertTrue((self.trash/old).exists())
            self.assertIn(" hold ",marker.read_text())
            self.assertEqual({r["daysLeft"] for r in self.notes.trash_listing()},{-1})
            self.assertEqual(marker.stat().st_mode&0o777,0o600)
        with patch("builtin_programs.boot_ns",return_value=TRASH_DAY_NS+1), patch("builtin_programs.time.time_ns",return_value=now+1):
            restarted=Notes(self.home)
            restarted.trash_listing()
            self.assertTrue((self.trash/old).exists())
        with patch("builtin_programs.boot_ns",return_value=2*TRASH_DAY_NS), patch("builtin_programs.time.time_ns",return_value=now+TRASH_DAY_NS):
            restarted.trash_listing()
            self.assertFalse((self.trash/old).exists())
            self.assertTrue((self.trash/boundary).exists())
            self.assertEqual({r["id"]:r["daysLeft"] for r in restarted.trash_listing()},
                             {boundary:0,recent:1,future:30,legacy:-1})
        with patch("builtin_programs.boot_ns",return_value=3*TRASH_DAY_NS), patch("builtin_programs.time.time_ns",return_value=now+2*TRASH_DAY_NS):
            restarted.trash_listing()
            self.assertFalse((self.trash/boundary).exists())
            self.assertTrue((self.trash/recent).exists())
            self.assertTrue((self.trash/legacy).exists())

    def test_061b1_legacy_baseline_35_day_jump_holds_all(self):
        day=TRASH_DAY_NS;start=1800000000000000000
        self.trash.mkdir(parents=True,mode=0o700);self.path.chmod(0o700)
        names=[]
        for i in range(1,6):
            name=f"{i:032x}-{start-i*day}-"+"a"*32+".txt"
            path=self.trash/name;path.write_text("keep");path.chmod(0o600)
            names.append(name)
        marker=self.trash/TRASH_PURGE_MARKER
        marker.write_text(f"{start}\n");marker.chmod(0o600)
        with patch("builtin_programs.time.time_ns",return_value=start+35*day),patch("builtin_programs.boot_ns",return_value=day):
            self.assertEqual(self.notes.purge_expired(),"")
            self.assertTrue(all((self.trash/n).exists() for n in names))
            self.assertTrue(marker.read_text().startswith(f"{start+35*day} hold "))

    def test_061b1_bad_clock_and_hold_leave_unknown_dates(self):
        day=TRASH_DAY_NS;now=1800000000000000000
        bid="11111111-1111-1111-1111-111111111111"
        with patch("builtin_programs.boot_identity",return_value=bid):
            with patch("builtin_programs.time.time_ns",return_value=now),patch("builtin_programs.boot_ns",return_value=day):
                ident,name=self.put("original")
                self.assertIn("-0-",name)
            marker=self.trash/TRASH_PURGE_MARKER
            marker.write_text(f"{now} {bid} {day}\n")
            with patch("builtin_programs.time.time_ns",return_value=now-60*day),patch("builtin_programs.boot_ns",return_value=day+1):
                self.assertIn("Перевірте дату",self.notes.purge_expired())
                self.assertTrue((self.trash/name).exists())
                _,other=self.put("during hold")
                self.assertIn("-0-",other)
                self.assertTrue((self.trash/name).exists())
                self.assertIn(" hold ",marker.read_text())
            # Verified non-hold baseline permits a new deletion timestamp.
            marker.write_text(f"{now} {bid} {day}\n")
            with patch("builtin_programs.time.time_ns",return_value=now+10**9),patch("builtin_programs.boot_ns",return_value=day+10**9):
                _,trusted=self.put("trusted")
                self.assertIn(f"-{now+10**9}-",trusted)
            # NTP alone is not sufficient after a forward discontinuity.
            with patch("builtin_programs.time.time_ns",return_value=now+2*day),patch("builtin_programs.boot_ns",return_value=day+2*10**9):
                _,bad=self.put("untrusted")
                self.assertIn("-0-",bad)

    def test_061_unverified_and_two_month_jump_preserve_notes(self):
        now=1800000000000000000
        self.trash.mkdir(parents=True,mode=0o700);self.path.chmod(0o700)
        name="a"*32+"-"+str(now-31*TRASH_DAY_NS)+"-"+"b"*32+".txt"
        old=self.trash/name;old.write_text("keep");old.chmod(0o600)
        marker=self.trash/TRASH_PURGE_MARKER
        bid="11111111-1111-1111-1111-111111111111"
        self.enterContext(patch("builtin_programs.boot_identity",return_value=bid))
        baseline=f"{now-TRASH_DAY_NS} {bid} {TRASH_DAY_NS}\n"
        marker.write_text(baseline);marker.chmod(0o600)
        with patch("builtin_programs.ntp_synchronized",return_value=False),patch("builtin_programs.time.time_ns",return_value=now):
            rows=self.notes.trash_listing()
            self.assertEqual(self.notes._purge_warning,"")
            self.assertEqual(rows[0]["daysLeft"],-1)
            self.assertTrue(old.exists())
        self.assertEqual(marker.read_text(),baseline)
        jump=now+60*TRASH_DAY_NS
        with patch("builtin_programs.ntp_synchronized",return_value=True),patch("builtin_programs.time.time_ns",return_value=jump),patch("builtin_programs.boot_ns",return_value=62*TRASH_DAY_NS):
            self.assertIn("Перевірте дату",self.notes.purge_expired())
            self.assertTrue(old.exists())
            restarted=Notes(self.home)
            self.assertIn("Перевірте дату",restarted.purge_expired())
            self.assertTrue(old.exists())
        self.assertTrue(marker.read_text().startswith(str(jump)+" hold alarm "))

    def test_061_missing_baseline_only_records_time(self):
        now=1800000000000000000
        self.trash.mkdir(parents=True,mode=0o700);self.path.chmod(0o700)
        old=self.trash/("a"*32+"-1-"+"b"*32+".txt")
        old.write_text("keep");old.chmod(0o600)
        with patch("builtin_programs.ntp_synchronized",return_value=True),patch("builtin_programs.time.time_ns",return_value=now):
            self.assertEqual(self.notes.purge_expired(),"")
        self.assertTrue(old.exists())

    def test_061b_unknown_start_and_boottime_hold(self):
        day=TRASH_DAY_NS; now=1800000000000000000
        ident=self.notes.create();self.notes.save(ident,"keep")
        with patch("builtin_programs.ntp_synchronized",return_value=False):
            self.notes.trash(ident)
            row,=self.notes.trash_listing()
            self.assertIn("-0-",row["id"]);self.assertEqual(row["daysLeft"],-1)
        with patch("builtin_programs.time.time_ns",return_value=now),patch("builtin_programs.boot_ns",return_value=100):
            row,=self.notes.trash_listing()
            self.assertIn("-0-",row["id"])
            self.assertEqual(row["daysLeft"],-1)
            name=row["id"]
        # Forward wall-clock jump cannot release a monotonic hold.
        with patch("builtin_programs.time.time_ns",return_value=now+2*day),patch("builtin_programs.boot_ns",return_value=200):
            self.assertIn("Перевірте дату",self.notes.purge_expired())
            self.assertTrue((self.trash/name).exists())
        with patch("builtin_programs.time.time_ns",return_value=now+3*day),patch("builtin_programs.boot_ns",return_value=day+200):
            row,=self.notes.trash_listing()
            self.assertIn("-"+str(now+3*day)+"-",row["id"])
            self.assertEqual(row["daysLeft"],30)
            name=row["id"]
        with patch("builtin_programs.time.time_ns",return_value=now+32*day),patch("builtin_programs.boot_ns",return_value=30*day+200):
            self.notes.purge_expired();self.assertTrue((self.trash/name).exists())
        with patch("builtin_programs.time.time_ns",return_value=now+34*day),patch("builtin_programs.boot_ns",return_value=32*day+200):
            self.notes.purge_expired();self.assertFalse((self.trash/name).exists())

    def test_061_3_same_boot_jump_after_hold_preserves_notes(self):
        day=TRASH_DAY_NS;now=1800000000000000000
        boot_id="11111111-1111-1111-1111-111111111111"
        marker=self.trash/TRASH_PURGE_MARKER
        with patch("builtin_programs.boot_identity",return_value=boot_id):
            with patch("builtin_programs.time.time_ns",return_value=now),patch("builtin_programs.boot_ns",return_value=day):
                _,name=self.put("keep")
                self.assertIn(" hold ",marker.read_text())
            # A full real day passes; the initial hold is released.
            with patch("builtin_programs.time.time_ns",return_value=now+day),patch("builtin_programs.boot_ns",return_value=2*day):
                self.assertEqual(self.notes.purge_expired(),"")
                self.assertEqual(marker.read_text(),f"{now+day} {boot_id} {2*day}\n")
                name=self.notes.trash_listing()[0]["id"]
            # UTC now jumps 31 days, but only one further real day passed.
            # NTP still reports synchronized and the 45-day guard alone
            # would accept the jump.
            jumped=now+32*day
            with patch("builtin_programs.time.time_ns",return_value=jumped),patch("builtin_programs.boot_ns",return_value=3*day):
                self.assertIn("Перевірте дату",self.notes.purge_expired())
                self.assertEqual(marker.read_text(),f"{jumped} hold alarm {boot_id} {3*day}\n")
                self.assertEqual((self.trash/name).read_text(),"keep")
                restarted=Notes(self.home)
                row,=restarted.trash_listing()
                self.assertEqual(row["daysLeft"],-1)
            # A new hold is persisted across app restarts and cannot expire
            # before another full day of consistent clocks.
            with patch("builtin_programs.time.time_ns",return_value=jumped+day-1),patch("builtin_programs.boot_ns",return_value=4*day-1):
                self.assertIn("Перевірте дату",restarted.purge_expired())
                self.assertEqual((self.trash/name).read_text(),"keep")

    def test_061_3_small_clock_drift_is_allowed(self):
        day=TRASH_DAY_NS;now=1800000000000000000
        with patch("builtin_programs.time.time_ns",return_value=now),patch("builtin_programs.boot_ns",return_value=day):
            _,name=self.put("keep")
        with patch("builtin_programs.time.time_ns",return_value=now+day+60*10**9),patch("builtin_programs.boot_ns",return_value=2*day):
            self.assertEqual(self.notes.purge_expired(),"")
            self.assertNotIn(" hold ",(self.trash/TRASH_PURGE_MARKER).read_text())
            row,=self.notes.trash_listing()
            self.assertEqual(row["daysLeft"],30)
            self.assertTrue((self.trash/row["id"]).exists())

    def test_061b_hold_reboot_restarts_period(self):
        now=1800000000000000000;day=TRASH_DAY_NS
        _,name=self.put("keep")
        marker=self.trash/TRASH_PURGE_MARKER
        marker.write_text(f"{now} hold 11111111-1111-1111-1111-111111111111 100\\n".replace("\\n","\n"))
        with patch("builtin_programs.boot_identity",return_value="22222222-2222-2222-2222-222222222222"),patch("builtin_programs.boot_ns",return_value=2*day),patch("builtin_programs.time.time_ns",return_value=now+2*day):
            self.assertEqual(self.notes.purge_expired(),"")
        self.assertIn("22222222-2222-2222-2222-222222222222",marker.read_text())
        self.assertTrue((self.trash/name).exists())

    def _clock_fixture(self,now,marker_text):
        self.trash.mkdir(parents=True,mode=0o700,exist_ok=True)
        self.path.chmod(0o700)
        old=self.trash/("a"*32+"-"+str(now-31*TRASH_DAY_NS)+"-"+"b"*32+".txt")
        old.write_text("keep");old.chmod(0o600)
        unknown=self.trash/("c"*32+"-0-"+"d"*32+".txt")
        unknown.write_text("unknown");unknown.chmod(0o600)
        marker=self.trash/TRASH_PURGE_MARKER
        marker.write_text(marker_text);marker.chmod(0o600)
        return old,unknown,marker

    def test_061g1_reboot_silent_hold_then_verified_day_purges(self):
        day=TRASH_DAY_NS;now=1800000000000000000
        prior="11111111-1111-1111-1111-111111111111"
        current="22222222-2222-2222-2222-222222222222"
        old,unknown,marker=self._clock_fixture(now,f"{now-day} {prior} {2*day}\n")
        with patch("builtin_programs.boot_identity",return_value=current):
            for elapsed in (0,1,day-1):
                with patch("builtin_programs.time.time_ns",return_value=now+elapsed),patch("builtin_programs.boot_ns",return_value=100+elapsed):
                    # Normal list and trash list both remain warning-free,
                    # including a new Notes instance after app restart.
                    notes=Notes(self.home)
                    self.assertEqual(notes.listing("")[1],"")
                    rows=notes.trash_listing()
                    self.assertEqual(notes._purge_warning,"")
                    self.assertEqual({r["daysLeft"] for r in rows},{-1})
                    self.assertEqual(old.read_text(),"keep")
                    self.assertEqual(unknown.read_text(),"unknown")
                    self.assertEqual(marker.read_text(),f"{now} hold {current} 100\n")
            with patch("builtin_programs.time.time_ns",return_value=now+day),patch("builtin_programs.boot_ns",return_value=100+day):
                rows=Notes(self.home).trash_listing()
                self.assertFalse(old.exists())
                self.assertFalse(unknown.exists())
                self.assertEqual(len(rows),1)
                self.assertEqual(rows[0]["daysLeft"],30)
                self.assertIn(f"-{now+day}-",rows[0]["id"])
                self.assertEqual(marker.read_text(),f"{now+day} {current} {100+day}\n")

    def test_061g1_legacy_and_existing_silent_hold(self):
        day=TRASH_DAY_NS;now=1800000000000000000
        bid="11111111-1111-1111-1111-111111111111"
        for baseline in (f"{now-day}\n",f"{now-day} hold\n",f"{now-100} hold {bid} 100\n"):
            with self.subTest(baseline=baseline):
                old,unknown,marker=self._clock_fixture(now,baseline)
                with patch("builtin_programs.boot_identity",return_value=bid),patch("builtin_programs.boot_ns",return_value=200),patch("builtin_programs.time.time_ns",return_value=now):
                    notes=Notes(self.home)
                    self.assertEqual(notes.listing("")[1],"")
                    self.assertEqual({r["daysLeft"] for r in notes.trash_listing()},{-1})
                    self.assertEqual(notes._purge_warning,"")
                    self.assertEqual(old.read_text(),"keep")
                    self.assertEqual(unknown.read_text(),"unknown")
                    self.assertNotIn("alarm",marker.read_text())

    def test_061g1_backward_clock_same_boot_and_after_reboot(self):
        day=TRASH_DAY_NS;now=1800000000000000000
        bid="11111111-1111-1111-1111-111111111111"
        for current in (bid,"22222222-2222-2222-2222-222222222222"):
            with self.subTest(current=current):
                old,unknown,marker=self._clock_fixture(now,f"{now+1} {bid} 100\n")
                with patch("builtin_programs.boot_identity",return_value=current),patch("builtin_programs.boot_ns",return_value=200),patch("builtin_programs.time.time_ns",return_value=now):
                    self.assertEqual(self.notes.purge_expired(),TRASH_DATE_WARNING)
                    self.assertEqual(marker.read_text(),f"{now} hold alarm {current} 200\n")
                    restarted=Notes(self.home)
                    self.assertEqual(restarted.listing("")[1],TRASH_DATE_WARNING)
                    self.assertEqual({r["daysLeft"] for r in restarted.trash_listing()},{-1})
                    self.assertEqual(restarted._purge_warning,TRASH_DATE_WARNING)
                    self.assertEqual(old.read_text(),"keep")
                    self.assertEqual(unknown.read_text(),"unknown")

    def test_061g1_large_jump_and_skew_raise_only_with_comparable_boot(self):
        day=TRASH_DAY_NS;now=1800000000000000000
        bid="11111111-1111-1111-1111-111111111111"
        other="22222222-2222-2222-2222-222222222222"
        for delta,elapsed,current,expected in (
                (TRASH_JUMP_NS+1,TRASH_JUMP_NS+1,bid,TRASH_DATE_WARNING),
                (day+TRASH_CLOCK_SKEW_NS+1,day,bid,TRASH_DATE_WARNING),
                (TRASH_JUMP_NS+1,day,other,"")):
            with self.subTest(delta=delta,elapsed=elapsed,current=current):
                old,unknown,marker=self._clock_fixture(now,f"{now-delta} {bid} 100\n")
                with patch("builtin_programs.boot_identity",return_value=current),patch("builtin_programs.boot_ns",return_value=100+elapsed),patch("builtin_programs.time.time_ns",return_value=now):
                    self.assertEqual(self.notes.purge_expired(),expected)
                    self.assertEqual(old.read_text(),"keep")
                    self.assertEqual(unknown.read_text(),"unknown")
                    self.assertEqual(" hold alarm " in marker.read_text(),bool(expected))

    def test_061g1_ntp_unavailable_hides_warning_not_safety(self):
        day=TRASH_DAY_NS;now=1800000000000000000
        bid="11111111-1111-1111-1111-111111111111"
        for state in (""," hold"," hold alarm"):
            baseline=f"{now-day}{state} {bid} 100\n"
            with self.subTest(state=state):
                old,unknown,marker=self._clock_fixture(now,baseline)
                with patch("builtin_programs.boot_identity",return_value=bid),patch("builtin_programs.boot_ns",return_value=100+day),patch("builtin_programs.time.time_ns",return_value=now),patch("builtin_programs.ntp_synchronized",return_value=False):
                    self.assertEqual(self.notes.listing("")[1],"")
                    self.assertEqual({r["daysLeft"] for r in self.notes.trash_listing()},{-1})
                    self.assertEqual(self.notes._purge_warning,"")
                    self.assertEqual(marker.read_text(),baseline)
                    self.assertEqual(old.read_text(),"keep")
                    self.assertEqual(unknown.read_text(),"unknown")
                    ident=self.notes.create()
                    self.notes.trash(ident)
                    self.assertTrue(any(r["id"].startswith(ident+"-0-") for r in self.notes.trash_listing()))

    def test_061b_clear_keeps_unconfirmed_and_changed(self):
        _,a=self.put("a");_,b=self.put("b")
        self.notes.trash_listing()
        confirmed=dict(self.notes._trash_snapshot)
        _,c=self.put("c")
        (self.trash/b).write_text("changed")
        self.assertIn("залишилися",self.notes.clear_trash(confirmed))
        self.assertFalse((self.trash/a).exists())
        self.assertEqual((self.trash/b).read_text(),"changed")
        self.assertEqual((self.trash/c).read_text(),"c")

    def test_054_invalid_marker_is_fail_closed(self):
        ident,name=self.put("safe")
        old=ident+"-1-"+"b"*32+".txt"
        (self.trash/name).rename(self.trash/old)
        marker=self.trash/TRASH_PURGE_MARKER
        marker.write_text("broken");marker.chmod(0o600)
        notes=Notes(self.home)
        self.assertIn("Не вдалося",notes.purge_expired())
        self.assertTrue((self.trash/old).exists())
        self.assertEqual(marker.read_text(),"broken")

    def test_legacy_trash_filename(self):
        ident,name=self.put("legacy")
        old=ident+"-"+"f"*32+".txt"
        (self.trash/name).rename(self.trash/old)
        self.assertEqual(self.notes.trash_listing()[0]["id"],old)
        self.notes.restore_trash(old)
        self.assertEqual(self.notes.load(ident),"legacy")

if __name__=="__main__":unittest.main()
