# SPDX-License-Identifier: GPL-2.0-or-later
"""File contracts and the menu state machine, no real system paths."""
import json,os,stat,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from desktop_state import (DEFAULT_ICONS,IconPreferences,PowerMenuState,
                           volume_level,power_event,bluetooth_state)


class StateTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.volume=self.root/"var/lib/sklo/volume"
        self.event=self.root/"run/sklo-powerkey/power-menu"
        for path in (self.volume,self.event):path.parent.mkdir(parents=True)
    def test_volume_file(self):
        self.assertEqual(volume_level(self.root),-1)
        for v in range(17):
            self.volume.write_text(str(v))
            self.assertEqual(volume_level(self.root),v)
        for data in ("-1","17","true","1.5","1_0","11"*20,"","0x1"):
            self.volume.write_text(data)
            self.assertEqual(volume_level(self.root),-1,data)
        self.volume.unlink()
        self.volume.symlink_to(self.event)
        self.event.write_text("4")
        self.assertEqual(volume_level(self.root),-1)
    def test_event_strict_and_bounded(self):
        self.assertIsNone(power_event(self.root))
        for kind in ("open","up","down","confirm","close"):
            obj=dict(seq=12345678,event=kind)
            for ending in ("","\n"):
                self.event.write_text(json.dumps(obj)+ending)
                self.assertEqual(power_event(self.root),obj)
        for obj in (dict(seq=True,event="open"),dict(seq=1.5,event="open"),
                    dict(seq=-1,event="open"),dict(seq=2**53,event="open"),
                    dict(seq=1,event="invalid"),dict(seq=1,event="open",extra=True),[]):
            self.event.write_text(json.dumps(obj)+"\n")
            self.assertIsNone(power_event(self.root),obj)
        for data in ('{"seq":1,"seq":2,"event":"open"}\n','{"seq":1,\n"event":"open"}',
                     '{"seq":1,\r"event":"open"}','{"seq":1,"event":"open"}\r\n',
                     '{"seq":1,"event":"open"}\n\n'," "*300):
            self.event.write_text(data)
            self.assertIsNone(power_event(self.root),data)
        self.event.unlink()
        self.event.symlink_to(self.volume)
        self.volume.write_text('{"seq":1,"event":"open"}\n')
        self.assertIsNone(power_event(self.root))
    def test_power_sequence(self):
        model=PowerMenuState()
        def event(seq,kind):return model.accept(dict(seq=seq,event=kind))
        self.assertIsNone(event(100,"open"))
        self.assertFalse(model.opened)
        for seq in (99,100):self.assertIsNone(event(seq,"confirm"))
        self.assertFalse(model.opened)
        event(101,"confirm")
        self.assertFalse(model.opened)
        event(102,"open")
        self.assertTrue(model.opened)
        self.assertEqual(model.selected,2)
        event(103,"up")
        self.assertEqual(model.selected,1)
        event(103,"up")
        self.assertEqual(model.selected,1)
        self.assertEqual(event(104,"confirm"),"reboot")
        self.assertTrue(model.opened)
        self.assertIsNone(event(104,"confirm"))
        event(105,"open");event(106,"down")
        self.assertEqual(event(107,"confirm"),"poweroff")
        self.assertTrue(model.opened)
        event(108,"open");event(109,"close")
        self.assertFalse(model.opened)
        self.assertIsNone(event(110,"confirm"))
        event(111,"open")
        self.assertEqual(event(112,"confirm"),"cancel")
        self.assertFalse(model.opened)
    def test_bluetooth_requires_powered_and_rfkill(self):
        objects={"/a":{"org.bluez.Adapter1":{"Powered":True}}}
        for radio,expected in (("on","on"),("off","off"),("absent","off"),("unknown","unknown")):
            self.assertEqual(bluetooth_state(radio,objects),expected)
        objects["/a"]["org.bluez.Adapter1"]["Powered"]=False
        self.assertEqual(bluetooth_state("on",objects),"off")
        self.assertEqual(bluetooth_state("on",{}),"absent")
    def test_preferences_atomic_mode_and_corruption(self):
        path=self.root/"config/status.json"
        prefs=IconPreferences(path)
        self.assertEqual(prefs.load(),DEFAULT_ICONS)
        first=dict(DEFAULT_ICONS,volume=False)
        prefs.save(first)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode),0o700)
        self.assertEqual(IconPreferences(path).load(),first)
        replace=os.replace
        second=dict(first,wifi=False)
        def check(src,dst):
            self.assertEqual(Path(dst).read_text(),json.dumps(first,separators=(",",":"))+"\n")
            self.assertEqual(stat.S_IMODE(Path(src).stat().st_mode),0o600)
            replace(src,dst)
        with patch("desktop_state.os.replace",side_effect=check):prefs.save(second)
        self.assertEqual(prefs.load(),second)
        with patch("desktop_state.os.replace",side_effect=OSError):
            with self.assertRaises(OSError):prefs.save(first)
        self.assertEqual(prefs.load(),second)
        self.assertEqual(list(path.parent.iterdir()),[path])
        for data in ("{bad", " "*4097, '{"volume":false,"volume":true}',json.dumps(dict(DEFAULT_ICONS,percent=1))):
            path.write_text(data)
            self.assertEqual(prefs.load(),DEFAULT_ICONS)
        with self.assertRaises(ValueError):prefs.save(dict(DEFAULT_ICONS,foo=True))
        path.unlink()
        path.symlink_to(self.volume)
        self.volume.write_text("unchanged")
        with self.assertRaises(ValueError):prefs.save(first)
        self.assertEqual(self.volume.read_text(),"unchanged")

    def test_preferences_load_rejects_unsafe_file_and_directory(self):
        path=self.root/"config/status.json"
        prefs=IconPreferences(path)
        custom=dict(DEFAULT_ICONS,volume=False)
        prefs.save(custom)
        path.chmod(0o644)
        self.assertEqual(prefs.load(),DEFAULT_ICONS)
        path.chmod(0o600)
        path.parent.chmod(0o755)
        self.assertEqual(prefs.load(),DEFAULT_ICONS)
        path.parent.chmod(0o700)
        target=path.with_name("valid.json")
        path.rename(target)
        self.assertEqual(IconPreferences(target).load(),custom)
        path.symlink_to(target)
        self.assertEqual(prefs.load(),DEFAULT_ICONS)

    def test_preferences_directory_cloexec_and_cleanup_error(self):
        path=self.root/"config/status.json"
        prefs=IconPreferences(path)
        with patch("desktop_state.os.open",wraps=os.open) as opened:
            prefs.save(DEFAULT_ICONS)
        flags=next(call.args[1] for call in opened.call_args_list if call.args[0]==path.parent)
        self.assertTrue(flags & os.O_CLOEXEC)
        with (patch("desktop_state.os.replace",side_effect=OSError("replace failed")),
              patch("desktop_state.os.unlink",side_effect=OSError("cleanup failed"))):
            with self.assertRaisesRegex(OSError,"replace failed"):
                prefs.save(DEFAULT_ICONS)


if __name__=="__main__":unittest.main()
