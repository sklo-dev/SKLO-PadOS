# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure Python tests with temporary homes, fake clocks and no real services."""
from datetime import datetime
import os
from pathlib import Path
import stat
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo
from builtin_programs import (AlarmScheduler, AlarmStore, BUILTIN_IDS, TILES,
    Calculator, Countdown, LocalZone, MAX_NOTES, MAX_TEXT, Notes, ProgramError,
    Stopwatch, WakeAdapter, next_alarm)


class CalculatorTests(unittest.TestCase):
    def test_precedence_and_exact_decimal(self):
        c = Calculator()
        for expr, answer in (("2+3×4", "14"), ("(2+3)×4", "20"),
                             ("8÷2÷2", "2"), ("0.1+0.2", "0.3"),
                             ("−(2+3)", "-5"), ("2×−3", "-6"),
                             ("50%", "0.5"), ("200×15%", "30"),
                             ("1,5+2", "3.5"), ("-0", "0"),
                             (".5 + 2.", "2.5")):
            with self.subTest(expr=expr):
                self.assertEqual(c.evaluate(expr), answer)

    def test_invalid_input_and_limits(self):
        c = Calculator()
        for expr in ("", "1/0", "0/0", "2+", "(1+2", "1 2", "1..2", "2**3",
                     "__import__('os')", "1e10", "3% %", "١+٢", "1\n+2",
                     "("*17+"1"+")"*17, "1"*101, "1+"*80+"1", "9"*61+"×10"):
            with self.subTest(expr=expr), self.assertRaises(ProgramError):
                c.evaluate(expr)
        self.assertEqual(c.history, [])

    def test_history_bounded(self):
        c = Calculator()
        for i in range(40):
            c.evaluate(str(i))
        self.assertEqual(len(c.history), 30)
        self.assertEqual(c.history[0], {"expression": "39", "result": "39"})

    def test_decimal_underflow(self):
        c = Calculator()
        self.assertEqual(c.evaluate("1÷1" + "0"*60), "0." + "0"*59 + "1")
        for expr in ("1÷1" + "0"*61, "1÷1" + "0"*95 + "÷100000"):
            with self.subTest(expr=expr), self.assertRaisesRegex(ProgramError, "Занадто мале число"):
                c.evaluate(expr)

    def test_registry(self):
        self.assertEqual(BUILTIN_IDS, {"sklo-notes", "sklo-calculator", "sklo-stopwatch",
                                      "sklo-timer", "sklo-alarm", "sklo-calendar", "sklo-files", "sklo-terminal",
                                      "sklo-reminders", "sklo-merge", "sklo-mines", "sklo-cards", "sklo-snake",
                                      "sklo-scanner", "sklo-converter", "sklo-vault", "sklo-viewer"})
        self.assertEqual(len({t["icon"] for t in TILES}), 17)
        self.assertTrue(all("command" not in t for t in TILES))


class TempHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)


class NotesTests(TempHome):
    def setUp(self):
        super().setUp()
        self.notes = Notes(self.home)
        self.path = self.home/"Документи/Нотатки"

    def test_permissions_order_and_search(self):
        a = self.notes.create()
        b = self.notes.create()
        self.notes.save(a, "Перший\nТекст для пошуку")
        self.notes.save(b, "Другий\nЩе текст")
        pa, pb = self.path/(a+".txt"), self.path/(b+".txt")
        os.utime(pa, ns=(100, 100))
        os.utime(pb, ns=(200, 200))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(pa.stat().st_mode), 0o600)
        self.assertEqual([r["id"] for r in self.notes.list()], [b, a])
        self.assertEqual([r["id"] for r in self.notes.list("ПОШУКУ")], [a])
        self.assertEqual(self.notes.list("Другий")[0]["title"], "Другий")
        self.assertEqual(self.notes.load(a), "Перший\nТекст для пошуку")

    def test_atomic_replace_failure_preserves_previous(self):
        ident = self.notes.create()
        self.notes.save(ident, "старий")
        with patch("builtin_programs.os.replace", side_effect=OSError("injected")):
            with self.assertRaises(OSError):
                self.notes.save(ident, "новий")
        self.assertEqual(self.notes.load(ident), "старий")
        self.assertEqual(os.listdir(self.path), [ident+".txt"])

    def test_file_symlink_hardlink_and_path_traversal(self):
        ident = self.notes.create()
        target = self.home/"target"
        target.write_text("secret")
        target.chmod(0o600)
        note = self.path/(ident+".txt")
        note.unlink()
        note.symlink_to(target)
        for action in (lambda: self.notes.load(ident), lambda: self.notes.save(ident, "bad"),
                       lambda: self.notes.trash(ident), self.notes.list):
            with self.assertRaises((OSError, ProgramError)):
                action()
        note.unlink()
        os.link(target, note)
        with self.assertRaises(ProgramError):
            self.notes.save(ident, "bad")
        with self.assertRaises(ProgramError):
            self.notes.list()
        with self.assertRaises(ProgramError):
            self.notes.load("../target")
        self.assertEqual(target.read_text(), "secret")

    def test_directory_symlink_and_insecure_mode(self):
        outside = self.home/"elsewhere"
        outside.mkdir(mode=0o700)
        (self.home/"Документи").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(OSError):
            self.notes.create()
        self.assertEqual(list(outside.iterdir()), [])
        (self.home/"Документи").unlink()
        ident = self.notes.create()
        self.path.chmod(0o755)
        with self.assertRaises(ProgramError):
            self.notes.load(ident)

    def test_notes_under_group_writable_documents_with_private_group(self):
        documents = self.path.parent
        documents.mkdir()
        documents.chmod(0o775)
        gid = documents.stat().st_gid
        with (patch("builtin_programs.pwd.getpwuid", return_value=SimpleNamespace(pw_gid=gid)),
              patch("builtin_programs.grp.getgrgid", return_value=SimpleNamespace(gr_mem=[]))):
            ident = self.notes.create()
            self.notes.save(ident, "Текст")
            self.assertEqual(self.notes.load(ident), "Текст")
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o700)
            self.path.chmod(0o775)
            with self.assertRaises(ProgramError):
                self.notes.trash(ident)

    def test_trash_preserves_contents_and_permissions(self):
        ident = self.notes.create()
        self.notes.save(ident, "залишити")
        self.notes.trash(ident)
        self.assertEqual(self.notes.list(), [])
        trash = self.path/".Trash"
        self.assertEqual(stat.S_IMODE(trash.stat().st_mode), 0o700)
        entries = list(trash.iterdir())
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].read_text(), "залишити")
        self.assertEqual(stat.S_IMODE(entries[0].stat().st_mode), 0o600)
        self.assertTrue(entries[0].name.startswith(ident+"-"))

    def test_note_size_and_bad_file_mode(self):
        ident = self.notes.create()
        with self.assertRaises(ProgramError):
            self.notes.save(ident, "x"*(MAX_TEXT+1))
        self.notes.save(ident, "x"*MAX_TEXT)
        (self.path/(ident+".txt")).chmod(0o644)
        with self.assertRaises(ProgramError):
            self.notes.load(ident)

    def test_list_skips_individual_damaged_files_and_searches_full_text(self):
        good = self.notes.create()
        self.notes.save(good, "Назва\n" + "а"*200 + "Шукати")
        for data, mode in ((b"\xff", 0o600), (b"x"*(MAX_TEXT+1), 0o600), (b"x", 0o644)):
            path = self.path / (self.notes.create() + ".txt")
            path.write_bytes(data)
            path.chmod(mode)
        rows, warning = self.notes.listing("ШУКАТИ")
        self.assertEqual([row["id"] for row in rows], [good])
        self.assertNotIn("Шукати", rows[0]["preview"])
        self.assertTrue(warning.endswith(": 3"))

    def test_list_reuses_summaries_and_sees_external_edits(self):
        a = self.notes.create()
        b = self.notes.create()
        self.notes.save(a, "Перший")
        with patch("builtin_programs.read_file", side_effect=AssertionError("unexpected read")):
            self.assertEqual(len(self.notes.list()), 2)
            self.notes.save(b, "Другий")
            self.assertEqual({r["title"] for r in self.notes.list()}, {"Перший", "Другий"})
        (self.path/(a+".txt")).write_text("Змінений", encoding="utf-8")
        self.assertEqual([r["id"] for r in self.notes.list("змінений")], [a])
        with patch("builtin_programs.read_file", side_effect=AssertionError("repeated search read")):
            self.assertEqual([r["id"] for r in self.notes.list("змінений")], [a])

    def test_trash_full_refuses_without_implicit_delete_and_clears(self):
        self.notes.trash_listing();self.notes.clear_trash(dict(self.notes._trash_snapshot))
        trash = self.path/".Trash"
        with patch("builtin_programs.MAX_TRASH", 2):
            ids = [self.notes.create() for _ in range(3)]
            for ident in ids[:2]:
                self.notes.trash(ident)
            with self.assertRaises(ProgramError):self.notes.trash(ids[2])
            self.assertEqual({p.name.split("-")[0] for p in trash.iterdir()},set(ids[:2]))
            self.assertTrue((self.path/(ids[2]+'.txt')).exists())
        self.notes.trash_listing();self.notes.clear_trash(dict(self.notes._trash_snapshot))
        self.assertEqual([p for p in trash.iterdir() if p.suffix==".txt"], [])

    def test_limit_no_silent_overwrite(self):
        with patch("builtin_programs.MAX_NOTES", 2):
            self.notes.create()
            self.notes.create()
            with self.assertRaises(ProgramError):
                self.notes.create()
        self.assertEqual(len(self.notes.list()), 2)


class FakeClock:
    def __init__(self, value=0):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, delta):
        self.value += delta


class ClockTests(unittest.TestCase):
    def test_stopwatch_pause_lap_resume_reset(self):
        clock = FakeClock()
        watch = Stopwatch(clock)
        watch.toggle()
        clock.advance(2.5)
        watch.lap()
        watch.toggle()
        clock.advance(10)
        self.assertEqual(watch.elapsed(), 2.5)
        watch.toggle()
        clock.advance(1.25)
        watch.lap()
        self.assertEqual(watch.laps, [2.5, 3.75])
        watch.reset()
        self.assertEqual(watch.elapsed(), 0)
        self.assertEqual(watch.laps, [])

    def test_timer_deadline_pause_and_one_shot(self):
        clock = FakeClock()
        timer = Countdown(clock)
        timer.start(10)
        clock.advance(3.2)
        timer.toggle()
        clock.advance(100)
        self.assertAlmostEqual(timer.remaining(), 6.8)
        self.assertFalse(timer.tick())
        timer.toggle()
        clock.advance(6.7)
        self.assertFalse(timer.tick())
        clock.advance(0.2)
        self.assertTrue(timer.tick())
        self.assertFalse(timer.tick())
        self.assertEqual(timer.remaining(), 0)
        timer.start(1)
        timer.cancel()
        clock.advance(2)
        self.assertFalse(timer.tick())
        for value in (0, -1, 86400, True, 1.5):
            with self.assertRaises(ProgramError):
                timer.start(value)

    @unittest.skipUnless(hasattr(time, "CLOCK_BOOTTIME"), "Потрібний CLOCK_BOOTTIME")
    def test_countdown_defaults_to_boottime(self):
        with patch("builtin_programs.time.clock_gettime", side_effect=[100, 115]) as read_clock:
            timer = Countdown()
            timer.start(10)
            self.assertTrue(timer.tick())
            self.assertEqual([call.args for call in read_clock.call_args_list], [(time.CLOCK_BOOTTIME,)]*2)

    def test_laps_bounded(self):
        watch = Stopwatch(FakeClock())
        watch.toggle()
        for _ in range(150):
            watch.lap()
        self.assertEqual(len(watch.laps), 100)


def alarm(hour=7, minute=0, days=None, **kw):
    return dict(id="1"*32, hour=hour, minute=minute, days=list(range(7)) if days is None else days,
                enabled=True, last="") | kw


class AlarmTests(TempHome):
    def setUp(self):
        super().setUp()
        self.zone = ZoneInfo("Europe/Berlin")
        self.store = AlarmStore(self.home)
        self.path = self.home/".config/sklo-shell/alarms.json"

    def stamp(self, y, m, d, h, minute, second=0, fold=0):
        return datetime(y,m,d,h,minute,second,tzinfo=self.zone,fold=fold).timestamp()

    def test_weekday_and_strictly_future(self):
        row = alarm(days=[0])
        sunday = self.stamp(2026,12,6,12,0)
        monday = self.stamp(2026,12,7,7,0)
        self.assertEqual(next_alarm(row,sunday,self.zone), monday)
        self.assertEqual(next_alarm(row,monday,self.zone), self.stamp(2026,12,14,7,0))
        self.assertIsNone(next_alarm(dict(row,enabled=False),sunday,self.zone))

    def test_spring_gap_skipped(self):
        before = self.stamp(2026,3,28,12,0)
        self.assertEqual(next_alarm(alarm(2,30,[6]),before,self.zone), self.stamp(2026,4,5,2,30))
        self.assertEqual(next_alarm(alarm(2,30),before,self.zone), self.stamp(2026,3,30,2,30))

    def test_fall_first_fold_only(self):
        row = alarm(2,30,[6])
        first = self.stamp(2026,10,25,2,30,fold=0)
        second = self.stamp(2026,10,25,2,30,fold=1)
        self.assertEqual(second-first,3600)
        self.assertEqual(next_alarm(row,first-1,self.zone),first)
        self.assertEqual(next_alarm(row,first+1,self.zone),self.stamp(2026,11,1,2,30))
        self.assertEqual(next_alarm(dict(row,last="2026-10-25"),first-1,self.zone),self.stamp(2026,11,1,2,30))

    def test_persistence_permissions_and_invalid_rows(self):
        self.assertEqual(self.store.load(), [])
        row = alarm()
        self.store.save([row])
        self.assertEqual(self.store.load(), [row])
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
        for bad in ([row,row], [dict(row,days=[])], [dict(row,days=[True])],
                    [dict(row,hour=24)], [dict(row,last="20261207")]):
            with self.assertRaises((ProgramError, ValueError)):
                self.store.save(bad)
        self.assertEqual(self.store.load(), [row])

    def test_alarm_config_accepts_only_private_primary_group_writes(self):
        config = self.path.parent.parent
        config.mkdir()
        config.chmod(0o775)
        gid = config.stat().st_gid
        with (patch("builtin_programs.pwd.getpwuid", return_value=SimpleNamespace(pw_gid=gid)) as user,
              patch("builtin_programs.grp.getgrgid", return_value=SimpleNamespace(gr_mem=[])) as group):
            self.store.save([alarm()])
            self.assertEqual(self.store.load(), [alarm()])
            self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
            user.assert_called_with(os.getuid())
            group.assert_called_with(gid)

            group.return_value = SimpleNamespace(gr_mem=["another-user"])
            with self.assertRaises(ProgramError):
                self.store.load()
            group.return_value = SimpleNamespace(gr_mem=[])
            user.return_value = SimpleNamespace(pw_gid=gid + 1)
            with self.assertRaises(ProgramError):
                self.store.load()
            user.return_value = SimpleNamespace(pw_gid=gid)
            group.side_effect = KeyError(gid)
            with self.assertRaises(ProgramError):
                self.store.load()
            group.side_effect = None
            user.side_effect = OSError("identity unavailable")
            with self.assertRaises(ProgramError):
                self.store.load()
            user.side_effect = None

            config.chmod(0o777)
            with self.assertRaises(ProgramError):
                self.store.load()
            config.chmod(0o775)
            self.path.parent.chmod(0o775)
            with self.assertRaises(ProgramError):
                self.store.load()

    def test_store_rejects_symlink_and_does_not_replace(self):
        self.store.save([])
        target = self.home/"target"
        target.write_text("private")
        self.path.unlink()
        self.path.symlink_to(target)
        with self.assertRaises(OSError):
            self.store.load()
        with self.assertRaises((OSError,ProgramError)):
            self.store.save([alarm()])
        self.assertEqual(target.read_text(), "private")

    def test_scheduler_fires_once_and_skips_missed(self):
        due = self.stamp(2026,12,7,7,0)
        wall = FakeClock(due-2)
        self.store.save([alarm()])
        s = AlarmScheduler(self.store, lambda:self.zone, wall, monotonic=wall)
        wall.advance(1)
        self.assertEqual(s.tick(), [])
        wall.advance(1)
        self.assertEqual(len(s.tick()), 1)
        self.assertEqual(s.rows[0]["last"], "2026-12-07")
        wall.advance(1)
        self.assertEqual(s.tick(), [])
        wall.value = due-1
        self.assertEqual(s.tick(), [])
        wall.advance(2)
        self.assertEqual(s.tick(), [])
        self.store.save(s.rows)
        restart = AlarmScheduler(self.store, lambda:self.zone, wall, monotonic=wall)
        wall.advance(86400+121)
        self.assertEqual(restart.tick(), [])

    def test_short_discontinuity_catches_due_alarm(self):
        due = self.stamp(2026,12,7,7,0)
        wall, mono = FakeClock(due-2), FakeClock(10)
        self.store.save([alarm()])
        scheduler = AlarmScheduler(self.store,lambda:self.zone,wall,monotonic=mono)
        wall.advance(10)
        mono.advance(1)
        self.assertEqual(len(scheduler.tick()),1)
        self.assertEqual(scheduler.tick(),[])
        self.assertEqual(self.store.load()[0]["last"], "")

    def test_adapter_multiple_occurrences_contract(self):
        class RecordingWake(WakeAdapter):
            def replace(self, entries):
                self.entries = entries
                return False
        wake = RecordingWake()
        wall = FakeClock(self.stamp(2026,12,7,6,0))
        scheduler = AlarmScheduler(self.store,lambda:self.zone,wall,wake)
        scheduler.replace([alarm()])
        from time_client import occurrence_id
        times=[int(self.stamp(2026,12,day,7,0)) for day in (7,8,9)]
        self.assertEqual(wake.entries, [(occurrence_id("a","1"*32,t),t) for t in times])
        self.assertFalse(wake.available)
        from time_client import TimeClient
        self.assertFalse(WakeAdapter(TimeClient(path="/nonexistent/sklo-time.sock")).replace(wake.entries))

    def test_local_zone_reads_rules_and_detects_replacement(self):
        path = self.home/"localtime"
        self.assertIsNone(LocalZone(path)())
        path.write_bytes(Path("/usr/share/zoneinfo/Europe/Berlin").read_bytes())
        provider = LocalZone(path)
        first = provider()
        self.assertIsNotNone(first)
        self.assertIs(provider(), first)
        other = self.home/"utc"
        other.write_bytes(Path("/usr/share/zoneinfo/UTC").read_bytes())
        os.replace(other,path)
        self.assertNotEqual(datetime(2026,7,1,tzinfo=provider()).utcoffset(),datetime(2026,7,1,tzinfo=first).utcoffset())


if __name__ == "__main__":
    unittest.main()
