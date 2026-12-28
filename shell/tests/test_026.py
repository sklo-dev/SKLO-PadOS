# SPDX-License-Identifier: GPL-2.0-or-later
"""026: isolated local data, no real home, mount, package, or application."""
from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote
from builtin_programs import TILES, ProgramError
from files_backend import FilesError, mount_id
from app_storage import AppStorage, Visibility, catalog, NOTES, RATES, ALARMS, CHROME, HIDDEN_NAME, HIDDEN_PARTS

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.home=self.root/"home"
        self.home.mkdir(mode=0o700)
        self.storage=AppStorage(self.home)
        self.note=NOTES+("a"*32+".txt",)
        self.outside=self.root/"outside"
        self.outside.write_bytes(b"untouched")

    def write(self,parts,data=b"hello"):
        path=self.home.joinpath(*parts)
        path.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o600)
        return path

    def test_catalog_distinct_and_types(self):
        apps=[dict(app_id=i,name=i,color="#123456",icon="prompt") for i in ("chrome","qterminal","custom")]
        rows=catalog({"apps":apps,"dock":{"apps":[apps[1]]}},TILES)
        by_id={r["app_id"]:r for r in rows}
        self.assertEqual(len(by_id),len(rows))
        self.assertEqual(len(rows),len(TILES)+3)
        self.assertEqual(by_id["qterminal"]["kind"],"Зовнішня")
        self.assertEqual(by_id["sklo-notes"]["kind"],"Вбудована")
        self.assertFalse(by_id["chrome"]["canData"])
        self.assertTrue(by_id["sklo-notes"]["canData"])
        self.assertTrue(by_id["sklo-converter"]["canCache"])
        self.assertFalse(by_id["sklo-calculator"]["canCache"])
        self.assertFalse(by_id["custom"]["package"])

    def test_visibility_preserves_user_pins(self):
        pin=self.write(HIDDEN_PARTS+("user.json",),b'{"pinned":["chrome"]}')
        state=Visibility(self.home,["chrome","qterminal","sklo-notes","sklo-settings"])
        self.assertEqual(state.load(),[])
        state.save(["qterminal","chrome"])
        self.assertEqual(Visibility(self.home,["chrome","qterminal"]).load(),["chrome","qterminal"])
        self.assertEqual(Visibility(self.home,["chrome"]).load(),["chrome"])
        self.assertEqual(pin.read_bytes(),b'{"pinned":["chrome"]}')
        path=self.home.joinpath(*HIDDEN_PARTS,HIDDEN_NAME)
        self.assertEqual(path.stat().st_mode&0o777,0o600)
        for bad in (["sklo-notes"],["sklo-settings"],["../../etc"],["chrome","chrome"]):
            with self.assertRaises(ValueError):state.save(bad)
        state.save([])
        self.assertEqual(state.load(),[])

    def test_visibility_atomic_failure_and_link(self):
        state=Visibility(self.home,["chrome"])
        state.save(["chrome"])
        path=self.home.joinpath(*HIDDEN_PARTS,HIDDEN_NAME)
        with patch("builtin_programs.os.replace",side_effect=OSError("test")):
            with self.assertRaises(OSError):state.save([])
        self.assertEqual(state.load(),["chrome"])
        path.unlink()
        path.symlink_to(self.outside)
        with self.assertRaises((OSError,ValueError)):state.save([])
        with self.assertRaises((OSError,ValueError)):state.load()
        self.assertEqual(self.outside.read_bytes(),b"untouched")

    def test_note_sizes_and_freedesktop_trash(self):
        note=self.write(self.note,b"note")
        unknown=self.write(NOTES+("personal.txt",),b"personal")
        old=self.write(NOTES+(".Trash","b"*32+"-"+"c"*32+".txt"),b"old")
        self.assertEqual(self.storage.size("sklo-notes","data"),7)
        plan=self.storage.plan("sklo-notes","data")
        self.assertEqual(len(plan),1)
        self.assertEqual(self.storage.apply("sklo-notes","data",plan),1)
        self.assertFalse(note.exists())
        self.assertEqual(unknown.read_bytes(),b"personal")
        self.assertEqual(old.read_bytes(),b"old")
        trash=self.home/".local/share/Trash"
        files=list((trash/"files").iterdir())
        self.assertEqual(len(files),1)
        self.assertEqual(files[0].read_bytes(),b"note")
        info=trash/"info"/(files[0].name+".trashinfo")
        self.assertEqual(unquote(info.read_text().splitlines()[1][5:]),str(note))
        for p in (trash,trash/"files",trash/"info"):
            self.assertEqual(p.stat().st_mode&0o777,0o700)
        self.assertEqual(info.stat().st_mode&0o777,0o600)

    def test_notes_link_hardlink_and_ancestor(self):
        note=self.home.joinpath(*self.note)
        note.parent.mkdir(parents=True,mode=0o700)
        note.symlink_to(self.outside)
        self.assertIsNone(self.storage.size("sklo-notes","data"))
        with self.assertRaises(ValueError):self.storage.plan("sklo-notes","data")
        note.unlink()
        os.link(self.outside,note)
        with self.assertRaises(ValueError):self.storage.plan("sklo-notes","data")
        self.assertEqual(self.outside.read_bytes(),b"untouched")
        note.unlink()
        note.parent.rmdir()
        note.parent.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises((OSError,ValueError)):self.storage.plan("sklo-notes","data")

    def test_mount_id_blocks_file_even_same_device(self):
        note=self.write(self.note)
        real=mount_id
        def fake(fd):
            return real(fd)+1 if os.readlink(f"/proc/self/fd/{fd}")==str(note) else real(fd)
        with patch("app_storage.mount_id",side_effect=fake):
            self.assertIsNone(self.storage.size("sklo-notes","data"))
            with self.assertRaises(ValueError):self.storage.plan("sklo-notes","data")
        self.assertTrue(note.exists())

    def test_rate_cache_only(self):
        path=self.write(RATES,b"rates")
        unrelated=self.write(RATES[:-1]+("other.json",),b"keep")
        alarms=self.write(ALARMS,b"alarms")
        self.assertEqual(self.storage.size("sklo-converter","cache"),5)
        self.assertEqual(self.storage.size("sklo-alarm","data"),6)
        plan=self.storage.plan("sklo-converter","cache")
        self.assertEqual(self.storage.apply("sklo-converter","cache",plan),1)
        self.assertFalse(path.exists())
        self.assertEqual(unrelated.read_bytes(),b"keep")
        self.assertEqual(alarms.read_bytes(),b"alarms")
        for app,kind in (("sklo-alarm","data"),("chrome","data"),("keepassxc","data"),
                         ("sklo-files","data"),("sklo-notes","cache"),("sklo-calculator","cache"),("../","cache")):
            with self.assertRaises(ValueError):self.storage.plan(app,kind)

    def test_changed_plan_rejected(self):
        note=self.write(self.note,b"original")
        plan=self.storage.plan("sklo-notes","data")
        note.write_bytes(b"modified")
        with self.assertRaises(ValueError):self.storage.apply("sklo-notes","data",plan)
        self.assertEqual(note.read_bytes(),b"modified")
        self.assertFalse((self.home/".local/share/Trash").exists())

    def test_added_file_invalidates_whole_plan(self):
        note=self.write(self.note)
        plan=self.storage.plan("sklo-notes","data")
        new=self.write(NOTES+("b"*32+".txt",))
        with self.assertRaises(ValueError):self.storage.apply("sklo-notes","data",plan)
        self.assertTrue(note.exists() and new.exists())

    def test_private_primary_group_and_private_leaf(self):
        note=self.write(self.note)
        self.home.chmod(0o775)
        with patch("builtin_programs.is_private_group",return_value=False), patch("files_backend.is_private_group",return_value=False):
            with self.assertRaises(ValueError):self.storage.plan("sklo-notes","data")
            with self.assertRaises(ValueError):Visibility(self.home,["chrome"]).save(["chrome"])
        with patch("builtin_programs.is_private_group",return_value=True), patch("files_backend.is_private_group",return_value=True):
            self.assertEqual(len(self.storage.plan("sklo-notes","data")),1)
            Visibility(self.home,["chrome"]).save(["chrome"])
        note.parent.chmod(0o775)
        with self.assertRaises(ValueError):self.storage.plan("sklo-notes","data")

    def test_timeout_cancel_and_batch(self):
        note=self.write(self.note)
        other=self.write(NOTES+("b"*32+".txt",))
        clock=[0]
        def now():
            clock[0]+=.05
            return clock[0]
        self.assertIsNone(AppStorage(self.home,clock=now).size("sklo-notes","data",seconds=.01))
        self.assertIsNone(self.storage.size("sklo-notes","data",cancel=lambda:True))
        with self.assertRaises(ValueError):self.storage.plan("sklo-notes","data",lambda:True)
        with patch("app_storage.MAX_BATCH",1):
            with self.assertRaises(ValueError):self.storage.plan("sklo-notes","data")
        self.assertTrue(note.exists() and other.exists())

    def test_unsafe_trash_never_falls_back_to_unlink(self):
        note=self.write(self.note)
        trash=self.home/".local/share/Trash"
        trash.mkdir(parents=True,mode=0o700)
        trash.chmod(0o755)
        plan=self.storage.plan("sklo-notes","data")
        with self.assertRaises(ValueError):self.storage.apply("sklo-notes","data",plan)
        self.assertTrue(note.exists())

    def test_external_size_known_paths_only(self):
        profile=self.write(CHROME+("Default","History"),b"abc")
        self.assertEqual(self.storage.size("chrome","data"),3)
        self.assertIsNone(self.storage.size("custom","data"))
        self.assertIsNone(self.storage.size("sklo-files","data"))
        (profile.parent/"link").symlink_to(self.outside)
        self.assertIsNone(self.storage.size("chrome","data"))
        self.assertEqual(profile.read_bytes(),b"abc")

if __name__=="__main__":unittest.main()
