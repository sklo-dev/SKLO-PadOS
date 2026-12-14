# SPDX-License-Identifier: GPL-2.0-or-later
"""058: isolated real UNIX sockets and synthetic files only."""
from pathlib import Path
import json
import configparser
import os
import runpy
import socket
import stat
import tempfile
import unittest
from unittest.mock import patch

from files_backend import FileStore, FilesError, TRASH_PLACE, LIMIT
from files_open import OpenServer, request, path_argument
from builtin_programs import TILES
from main import load_config, external_settings, migrate_file_apps, HERE
from launcher import installed_settings
from user_dock import UserDock
from recent_apps import RecentApps


class FileFixture(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.home=self.root/'home'
        self.home.mkdir(mode=0o700)
        self.media=self.root/'media'
        self.media.mkdir(mode=0o700)
        self.store=FileStore(self.home,self.media)
        self.src=self.home/'Documents'
        self.src.mkdir(mode=0o700)
        self.dest=self.home/'Alternative'
        self.dest.mkdir(mode=0o700)

    def trash_file(self,name,content=b'fixture',folder=None):
        folder=folder or self.src
        target=folder/name
        target.write_bytes(content)
        row=next(r for r in self.store.listing(folder,True) if r['name']==name)
        ident=self.store.trash(folder,row)
        return next(r for r in self.store.listing(TRASH_PLACE) if r['name']==ident)

    def trash_rows(self):
        return self.store.listing(TRASH_PLACE)


class DirectoryOpenTests(FileFixture):
    def setUp(self):
        super().setUp()
        self.run=self.root/'run'
        self.run.mkdir(mode=0o700)
        self.address=self.run/'files-open.sock'
        self.received=[]
        self.logs=[]
        self.server=OpenServer(lambda p: (self.received.append(p),True)[1],
                               store=self.store,address=self.address,log=self.logs.append)
        self.server.start()
        self.addCleanup(self.server.stop)

    def raw(self,data):
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as c:
            c.settimeout(4)
            c.connect(str(self.address))
            c.sendall(data)
            c.shutdown(socket.SHUT_WR)
            return c.recv(32)

    def test_allowed_path_and_uri(self):
        folder=self.src/'Їжа + 100% #'
        folder.mkdir()
        request(str(folder),self.address)
        request(folder.as_uri(),self.address)
        request(str(self.media),self.address)
        self.assertEqual(self.received,[str(folder),str(folder),str(self.media)])
        self.assertEqual(stat.S_IMODE(self.address.stat().st_mode),0o600)
        self.assertTrue(self.address.is_socket())

    def test_forbidden_symlinks_traversal_malformed_and_oversize(self):
        outside=self.root/'outside'
        outside.mkdir()
        link=self.home/'link'
        link.symlink_to(outside,target_is_directory=True)
        inside=self.home/'inside'
        inside.symlink_to(self.src,target_is_directory=True)
        for payload in (str(outside).encode()+b'\n',str(link).encode()+b'\n',
                        str(inside).encode()+b'\n',str(self.home).encode()+b'/../outside\n',
                        b'relative\n',b'\xff\n',b'x'*4096+b'\n',b'/etc\n/etc\n',
                        str(self.src).encode(),str(self.src).encode()+b'\x00\n'):
            with self.subTest(payload=payload[:80]):
                self.assertEqual(self.raw(payload),b'ERR\n')
        self.assertFalse(self.received)
        self.assertGreaterEqual(len(self.logs),10)
        for value in ('https://example.invalid','file://other/etc','file:///tmp/%ZZ',
                      'file:///tmp/%00','file:///tmp/../etc','file:///tmp?query','file:///tmp/one\ntwo'):
            with self.subTest(value=value), self.assertRaises((ValueError,UnicodeError)):
                path_argument(value)

    def test_socket_absence_helper_nonzero_and_live_server(self):
        other=OpenServer(lambda p:True,store=self.store,address=self.address)
        with self.assertRaises((OSError,ValueError)):
            other.start()
        request(str(self.src),self.address)
        with self.assertRaises(OSError):
            request(str(self.src),self.run/'missing.sock')
        helper=HERE/'bin/sklo-files-open'
        self.assertTrue(helper.stat().st_mode&0o111)
        with patch('sys.argv',[str(helper),str(self.src)]), \
             patch('files_open.request',side_effect=ConnectionRefusedError), \
             patch('sys.stderr'):
            with self.assertRaises(SystemExit) as ex: runpy.run_path(str(helper),run_name='__main__')
            self.assertNotEqual(ex.exception.code,0)

    def test_stale_socket_recovery(self):
        self.server.stop()
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as stale:
            stale.bind(str(self.address))
        other=OpenServer(lambda p:True,store=self.store,address=self.address)
        other.start()
        self.addCleanup(other.stop)
        request(str(self.src),self.address)


class TrashTests(FileFixture):
    def test_restore_percent_encoding_conflicts_and_replacement(self):
        name='Їжа + 100% #.txt'
        row=self.trash_file(name,b'new')
        self.assertEqual(row['origin'],str(self.src/name))
        self.assertTrue(row['restorable'])
        self.assertEqual(row['label'],name)
        self.assertNotEqual(row['date'],'Невідоме походження')
        self.assertEqual(self.store.restore_plan(row),dict(origin=str(self.src/name),missing=False))
        target=self.src/name
        target.write_bytes(b'old')
        self.assertFalse(self.store.restore(row,'skip'))
        self.assertEqual(target.read_bytes(),b'old')
        self.assertTrue(self.store.restore(row,'both'))
        self.assertEqual((self.src/'Їжа + 100% # (1).txt').read_bytes(),b'new')
        self.assertEqual(target.read_bytes(),b'old')
        row=self.trash_file(name,b'newer')
        target.write_bytes(b'old again')
        self.assertTrue(self.store.restore(row,'replace'))
        self.assertEqual(target.read_bytes(),b'newer')
        old=self.trash_rows()[0]
        self.assertEqual((self.store.trash_root/'files'/old['name']).read_bytes(),b'old again')

    def test_061v1_unreadable_files_do_not_block_empty_trash(self):
        tree=self.src/"tree";tree.mkdir(mode=0o700)
        for mode in (0o000,0o200):
            child=tree/str(mode)
            child.write_bytes(b"fixture")
            child.chmod(mode)
        row=next(r for r in self.store.listing(self.src,True) if r["name"]=="tree")
        self.store.trash(self.src,row)
        self.assertFalse(tree.exists())
        rows=self.trash_rows()
        self.assertEqual(rows.all_count,1)
        self.assertIsNotNone(rows.snapshot)
        self.assertEqual(self.store.empty_trash(rows.all_count,rows.snapshot,report=True),(1,0))
        self.assertFalse(list((self.store.trash_root/"files").iterdir()))
        self.assertFalse(list((self.store.trash_root/"info").iterdir()))

    def test_061v1_long_utf8_conflict_restore_both(self):
        for length in (252,254):
            with self.subTest(length=length):
                name="ї"*((length-4)//2)+".txt"
                self.assertEqual(len(name.encode()),length)
                row=self.trash_file(name,b"new")
                original=self.src/name
                original.write_bytes(b"old")
                expected="ї"*123+" (1).txt"
                self.assertTrue(self.store.restore(row,"both"))
                self.assertEqual(original.read_bytes(),b"old")
                self.assertEqual((self.src/expected).read_bytes(),b"new")
                self.assertLessEqual(len(expected.encode()),255)
                (self.src/expected).unlink()
                original.unlink()

    def test_061v1_long_utf8_conflict_uses_destination_limit(self):
        from unittest.mock import patch
        name="ї"*125+".txt"
        row=self.trash_file(name,b"new")
        (self.src/name).write_bytes(b"old")
        with patch("files_backend.os.fpathconf",return_value=254):
            self.assertTrue(self.store.restore(row,"both"))
        expected="ї"*123+" (1).txt"
        self.assertEqual(len(expected.encode()),254)
        self.assertEqual((self.src/expected).read_bytes(),b"new")
        self.assertEqual((self.src/name).read_bytes(),b"old")

    def test_missing_origin_parent_create_or_choose_other(self):
        folder=self.src/'missing'
        folder.mkdir()
        row=self.trash_file('one.txt',folder=folder)
        folder.rmdir()
        self.assertTrue(self.store.restore_plan(row)['missing'])
        with self.assertRaises(FileNotFoundError):
            self.store.restore(row)
        self.assertFalse(folder.exists())
        self.assertTrue(self.store.restore(row,create=True))
        self.assertEqual((folder/'one.txt').read_bytes(),b'fixture')
        row=self.trash_file('one.txt',folder=folder)
        folder.rmdir()
        self.assertTrue(self.store.restore(row,destination=str(self.dest)))
        self.assertFalse(folder.exists())
        self.assertEqual((self.dest/'one.txt').read_bytes(),b'fixture')

    def test_malformed_missing_and_symlink_info_only_delete(self):
        row=self.trash_file('bad.txt')
        trash=self.store.trash_root
        meta=trash/'info'/(row['name']+'.trashinfo')
        outside=self.root/'keep.txt'
        outside.write_bytes(b'untouched')
        for mode in ('malformed','missing','symlink'):
            if mode=='malformed': meta.write_text('[Trash Info]\nPath=/etc/passwd\nDeletionDate=broken\n')
            elif mode=='missing': meta.unlink()
            else: meta.symlink_to(outside)
            row=self.trash_rows()[0]
            self.assertEqual(row['date'],'Невідоме походження')
            self.assertFalse(row['restorable'])
            with self.assertRaises(FilesError): self.store.restore(row)
        self.store.delete_trash(row)
        self.assertEqual(outside.read_bytes(),b'untouched')
        self.assertFalse(meta.is_symlink())
        self.assertFalse(self.trash_rows())
        # A missing entire info directory also does not hide payloads.
        row=self.trash_file('unknown.txt')
        (trash/'info'/(row['name']+'.trashinfo')).unlink()
        (trash/'info').rmdir()
        rows=self.trash_rows()
        self.assertEqual(len(rows),1)
        self.assertFalse(rows[0]['restorable'])
        self.store.delete_trash(rows[0])
        self.assertFalse(self.trash_rows())

    def test_delete_links_not_targets_empty_and_changed_snapshot(self):
        outside=self.root/'outside'
        outside.mkdir()
        keep=outside/'keep.txt'
        keep.write_bytes(b'keep')
        row=self.trash_file('file.txt')
        trash=self.store.trash_root
        tree=trash/'files'/'tree'
        tree.mkdir(mode=0o700)
        (tree/'link').symlink_to(outside,target_is_directory=True)
        (tree/'data').write_bytes(b'data')
        (trash/'files'/'toplink').symlink_to(outside,target_is_directory=True)
        rows=self.trash_rows()
        self.assertEqual(rows.all_count,3)
        (trash/'files'/'new').write_bytes(b'new')
        self.assertEqual(self.store.empty_trash(rows.all_count,rows.snapshot,report=True),(3,1))
        self.assertEqual([p.name for p in (trash/'files').iterdir()],['new'])
        rows=self.store.listing(TRASH_PLACE,query='file')
        self.assertEqual(rows.total,0)
        self.assertEqual(rows.all_count,1)
        self.assertEqual(self.store.empty_trash(rows.all_count,rows.snapshot),1)
        self.assertEqual(keep.read_bytes(),b'keep')
        self.assertFalse(list((trash/'files').iterdir()))
        self.assertFalse(list((trash/'info').iterdir()))

    def test_061_empty_keeps_new_and_replaced_entries_and_metadata(self):
        from unittest.mock import patch
        a=self.trash_file('a.txt'); b=self.trash_file('b.txt'); c=self.trash_file('c.txt')
        trash=self.store.trash_root; data=trash/'files'; meta=trash/'info'
        rows=self.trash_rows()
        original=self.store._delete_tree
        first=[True]
        def interleave(*args,**kwargs):
            result=original(*args,**kwargs)
            if first[0]:
                first[0]=False
                (data/'arrived').write_text('new')
                # Replace a different confirmed entry and its metadata.
                remaining=[n for n in (a['name'],b['name'],c['name']) if (data/n).exists()]
                (data/remaining[0]).unlink()
                (data/remaining[0]).write_text('replacement')
                record=meta/(remaining[1]+'.trashinfo')
                record.write_text(record.read_text()+'\n# changed')
            return result
        with patch.object(self.store,'_delete_tree',side_effect=interleave):
            self.assertEqual(self.store.empty_trash(rows.all_count,rows.snapshot,report=True),(1,3))
        self.assertEqual((data/'arrived').read_text(),'new')
        self.assertIn('replacement',[p.read_text() for p in data.iterdir()])
        self.assertEqual(len(list(data.iterdir())),3)

    def test_061b_uncheckable_entry_counts_and_disables_bulk(self):
        self.trash_file("one.txt")
        data=self.store.trash_root/"files"
        # Linux permits a non-UTF-8 byte in a filename. It cannot safely
        # be represented by the UI and must not disappear from the count.
        raw=os.fsencode(data)+b"/bad-\xff"
        with open(raw,"wb") as stream:stream.write(b"keep")
        rows=self.trash_rows()
        self.assertEqual(rows.all_count,2)
        self.assertIsNone(rows.snapshot)
        with self.assertRaises(FilesError):
            self.store.empty_trash(rows.all_count,rows.snapshot)
        self.assertTrue(os.path.exists(raw))

    def test_061b1_unsafe_metadata_disables_bulk_before_any_deletion(self):
        a=self.trash_file("a.txt")
        b=self.trash_file("b.txt")
        root=self.store.trash_root
        record=root/"info"/(a["name"]+".trashinfo")
        record.unlink()
        record.mkdir()
        (record/"keep").write_text("keep")
        rows=self.trash_rows()
        self.assertEqual(rows.all_count,2)
        self.assertIsNone(rows.snapshot)
        with self.assertRaises(FilesError):
            self.store.empty_trash(rows.all_count,rows.snapshot)
        self.assertTrue((root/"files"/a["name"]).exists())
        self.assertTrue((root/"files"/b["name"]).exists())
        self.assertEqual((record/"keep").read_text(),"keep")

    def test_061b1_metadata_changes_after_payload_removal_continue(self):
        from unittest.mock import patch
        a=self.trash_file("a.txt");b=self.trash_file("b.txt")
        rows=self.trash_rows()
        meta=self.store.trash_root/"info"
        original=self.store._remove_record
        changed=[]
        def race(fd,name,old):
            if not changed:
                record=meta/(name+".trashinfo")
                record.write_text("changed")
                changed.append(record)
            return original(fd,name,old)
        with patch.object(self.store,"_remove_record",side_effect=race):
            self.assertEqual(self.store.empty_trash(rows.all_count,rows.snapshot,report=True),(2,0))
        self.assertEqual(changed[0].read_text(),"changed")
        self.assertEqual(list(meta.iterdir()),changed)

    def test_061b1_confirm_tree_uses_parent_device(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from contextlib import contextmanager
        row=self.trash_file("mount.txt")
        data=self.store.trash_root/"files"
        original=os.scandir
        target=data.stat()
        @contextmanager
        def scan(path):
            with original(path) as entries:
                if isinstance(path,int) and os.fstat(path).st_ino==target.st_ino and os.fstat(path).st_dev==target.st_dev:
                    class Entry:
                        def __init__(self,e):self.e=e;self.name=e.name
                        def stat(self,**kw):
                            st=self.e.stat(**kw)
                            fields={k:getattr(st,k) for k in dir(st) if k.startswith("st_")}
                            fields["st_dev"]=target.st_dev+1
                            return SimpleNamespace(**fields)
                    yield iter(Entry(e) for e in entries)
                else:yield entries
        with patch("files_backend.os.scandir",side_effect=scan):
            rows=self.trash_rows()
            self.assertEqual(rows.all_count,1)
            self.assertIsNone(rows.snapshot)
        self.assertTrue((data/row["name"]).exists())

    def test_061_new_nested_child_not_deleted(self):
        row=self.trash_file('one.txt')
        data=self.store.trash_root/'files'
        deep=data/'tree'/'inner';deep.mkdir(parents=True,mode=0o700);(data/'tree').chmod(0o700)
        (deep/'old').write_text('old')
        rows=self.trash_rows()
        (deep/'new').write_text('keep')
        self.assertEqual(self.store.empty_trash(rows.all_count,rows.snapshot,report=True),(1,1))
        self.assertEqual((deep/'new').read_text(),'keep')
        self.assertEqual((deep/'old').read_text(),'old')

    def test_restore_refuses_unsafe_destination_and_changed_metadata(self):
        row=self.trash_file('file.txt')
        link=self.home/'link'
        link.symlink_to(self.dest,target_is_directory=True)
        with self.assertRaises((OSError,FilesError)):
            self.store.restore(row,destination=str(link))
        with self.assertRaises(FilesError):
            self.store.restore(row,destination=str(self.root))
        meta=self.store.trash_root/'info'/(row['name']+'.trashinfo')
        meta.write_text(meta.read_text().replace('Documents','Alternative'))
        with self.assertRaises(FilesError): self.store.restore(row)
        self.assertFalse((self.dest/'file.txt').exists())
        self.assertTrue((self.store.trash_root/'files'/row['name']).exists())


class LargeDirectoryTests(FileFixture):
    def test_real_4096_limit_sorted_and_filtered(self):
        # Create in reverse order so scandir's order cannot be the answer.
        for i in reversed(range(LIMIT+2)):
            f=self.src/f'{i:05}.txt'
            f.touch()
            with f.open('r+b') as stream: stream.truncate(i)
            os.utime(f,(1000+i,1000+i))
        (self.src/'folder').mkdir()
        (self.src/'.hidden').touch()
        rows=self.store.listing(self.src)
        self.assertEqual(len(rows),LIMIT)
        self.assertEqual(rows.total,LIMIT+3)
        self.assertEqual(rows[0]['name'],'folder')
        self.assertEqual(rows[-1]['name'],f'{LIMIT-2:05}.txt')
        for sort in ('size','date'):
            rows=self.store.listing(self.src,sort=sort)
            self.assertEqual(len(rows),LIMIT)
            self.assertEqual(rows[0]['name'],'folder')
            self.assertEqual(rows[1]['name'],f'{LIMIT+1:05}.txt')
        rows=self.store.listing(self.src,query=f'{LIMIT+1:05}.TXT')
        self.assertEqual(rows.total,1)
        self.assertEqual(rows[0]['name'],f'{LIMIT+1:05}.txt')
        self.assertEqual(self.store.listing(self.src,True).total,LIMIT+4)


class MigrationTests(unittest.TestCase):
    def test_legacy_config_pins_and_history_without_loss(self):
        cfg=load_config(HERE/'tests/legacy-shell.json')
        ext=dict(cfg['apps'][0],app_id='example',name='Example',command=['example'])
        cfg['apps'].append(ext)
        cfg['dock']['apps'].insert(1,ext)
        for flag in (False,True):
            cfg.update(files_in_dock=flag,terminal_in_dock=flag)
            migrated=migrate_file_apps(external_settings(cfg))
            self.assertEqual([x['app_id'] for x in migrated['apps']],['example'])
            self.assertEqual([x['app_id'] for x in migrated['dock']['apps']],
                             ['sklo-terminal','example','sklo-files'])
            self.assertNotIn('files_in_dock',migrated)
            cfg2=installed_settings(migrated,which=lambda cmd: None)
            self.assertEqual([x['app_id'] for x in cfg2['dock']['apps']],['sklo-terminal','sklo-files'])
            with tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(UserDock(migrated,Path(tmp)/"user.json",builtin_tiles=TILES).pins,
                                 ['sklo-terminal','example','sklo-files'])
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'user.json'
            path.write_text(json.dumps({'pinned':['example','pcmanfm-qt','sklo-files','qterminal']}))
            path.chmod(0o600)
            before=path.read_bytes()
            dock=UserDock(migrated,path,builtin_tiles=TILES,log=self.fail)
            self.assertEqual(dock.pins,['example','sklo-files','sklo-terminal'])
            self.assertEqual(path.read_bytes(),before)
            self.assertTrue(dock.toggle('sklo-terminal'))
            self.assertEqual(json.loads(path.read_text()),{'pinned':['example','sklo-files']})
            path.write_text('{"pinned":[]}')
            self.assertEqual(UserDock(migrated,path,builtin_tiles=TILES).pins,[])
            recent=Path(tmp)/'recent.json'
            recent.write_text('{"recent":["pcmanfm-qt","example","sklo-files","qterminal","sklo-notes"]}')
            recent.chmod(0o600)
            history=RecentApps(dock.by_id,recent,log=self.fail)
            self.assertEqual(history.ids,['sklo-files','example','sklo-terminal','sklo-notes'])
            history.flush()
            self.assertEqual(json.loads(recent.read_text())['recent'],history.ids)

    def test_new_config_uses_canonical_pin_only_ids(self):
        config=load_config(HERE/'config/shell.example.json')
        config=migrate_file_apps(external_settings(config))
        self.assertFalse(config['apps'])
        self.assertEqual([x['app_id'] for x in config['dock']['apps']],['sklo-terminal','sklo-files'])
        self.assertTrue(all('command' not in x for x in config['dock']['apps']))


class MimeIntegrationTests(unittest.TestCase):
    def test_desktop_entry_and_single_default(self):
        system=HERE.parent/'system'
        desktop=configparser.ConfigParser(interpolation=None)
        desktop.optionxform=str
        desktop.read(system/'usr/share/applications/sklo-files.desktop',encoding='utf-8')
        entry=desktop['Desktop Entry']
        self.assertEqual(entry['Type'],'Application')
        self.assertEqual(entry['Exec'],'/opt/sklo-shell/shell/bin/sklo-files-open %u')
        self.assertEqual(entry['MimeType'],'inode/directory;')
        self.assertEqual(entry['NoDisplay'],'true')
        self.assertEqual(entry['Terminal'],'false')
        defaults=configparser.ConfigParser(interpolation=None)
        defaults.read(system/'etc/xdg/mimeapps.list',encoding='utf-8')
        self.assertEqual(defaults.sections(),['Default Applications'])
        self.assertEqual(dict(defaults['Default Applications']),{'inode/directory':'sklo-files.desktop;'})
