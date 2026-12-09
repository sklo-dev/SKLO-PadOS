# SPDX-License-Identifier: GPL-2.0-or-later
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from urllib.parse import unquote
from files_backend import FileStore, FilesError, Cancelled


class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.home=self.root/'home'; self.home.mkdir(mode=0o700)
        self.media=self.root/'media'; self.media.mkdir(mode=0o700)
        self.src=self.home/'src'; self.src.mkdir(mode=0o700)
        self.dst=self.home/'dst'; self.dst.mkdir(mode=0o700)
        self.store=FileStore(self.home,self.media)
    def row(self,path,name):
        return next(r for r in self.store.listing(path,True) if r['name']==name)
    def make(self,name='a.txt',data=b'hello',path=None):
        p=(path or self.src)/name; p.write_bytes(data); return p
    def test_listing_sort_hidden_and_xdg(self):
        self.make('b.txt',b'x'); self.make('a.txt',b'xxxxx'); self.make('.hidden')
        (self.src/'folder').mkdir(); (self.home/'.config').mkdir()
        (self.home/'.config/user-dirs.dirs').write_text('XDG_DOCUMENTS_DIR="$HOME/src"\nXDG_DOWNLOAD_DIR="/etc"\nXDG_MUSIC_DIR="$(touch /tmp/never)"\n')
        self.assertEqual([x['name'] for x in self.store.listing(self.src)],['folder','a.txt','b.txt'])
        self.assertEqual([x['name'] for x in self.store.listing(self.src,True,'size')],['folder','.hidden','a.txt','b.txt'])
        self.assertIn('Документи',[x['name'] for x in self.store.places()])
        self.assertNotIn('/etc',[x['path'] for x in self.store.places()])
    def test_create_rename_no_overwrite(self):
        self.store.mkdir(self.src,'Нова тека'); self.assertTrue((self.src/'Нова тека').is_dir())
        p=self.make(); self.make('b.txt',b'old'); r=self.row(self.src,p.name)
        with self.assertRaises(FileExistsError): self.store.rename(self.src,r,'b.txt')
        self.store.rename(self.src,r,'new.txt'); self.assertEqual((self.src/'new.txt').read_bytes(),b'hello')
        self.assertEqual((self.src/'b.txt').read_bytes(),b'old')
    def test_copy_both_skip_replace_recoverable(self):
        p=self.make(data=b'new'); old=self.make(data=b'old',path=self.dst); r=self.row(self.src,p.name)
        self.assertFalse(self.store.transfer(self.src,r,self.dst,policy='skip'))
        self.assertTrue(self.store.transfer(self.src,r,self.dst,policy='both'))
        self.assertEqual((self.dst/'a (1).txt').read_bytes(),b'new')
        self.assertTrue(self.store.transfer(self.src,r,self.dst,policy='replace'))
        self.assertEqual(old.read_bytes(),b'new'); self.assertEqual(p.read_bytes(),b'new')
        self.assertEqual([x.read_bytes() for x in (self.store.trash_root/'files').iterdir()],[b'old'])
    def test_move_no_copy_delete_and_conflict(self):
        p=self.make(); self.make(data=b'old',path=self.dst); r=self.row(self.src,p.name)
        self.assertTrue(self.store.transfer(self.src,r,self.dst,move=True,policy='both'))
        self.assertFalse(p.exists()); self.assertEqual((self.dst/'a (1).txt').read_bytes(),b'hello')
        self.assertEqual((self.dst/'a.txt').read_bytes(),b'old')
    def test_move_replace_recoverable(self):
        p=self.make(data=b'new'); self.make(data=b'old',path=self.dst)
        self.assertTrue(self.store.transfer(self.src,self.row(self.src,p.name),self.dst,move=True,policy='replace'))
        self.assertFalse(p.exists()); self.assertEqual((self.dst/'a.txt').read_bytes(),b'new')
        self.assertEqual([x.read_bytes() for x in (self.store.trash_root/'files').iterdir()],[b'old'])
    def test_trash_spec_and_permissions(self):
        p=self.make('Їжа 100%.txt'); r=self.row(self.src,p.name)
        ident=self.store.trash(self.src,r); self.assertFalse(p.exists())
        self.assertEqual((self.store.trash_root/'files'/ident).read_bytes(),b'hello')
        meta=self.store.trash_root/'info'/(ident+'.trashinfo'); data=meta.read_text()
        self.assertEqual(unquote(data.splitlines()[1][5:]),str(p)); self.assertIn('[Trash Info]',data)
        self.assertEqual(meta.stat().st_mode & 0o777,0o600)
        self.assertEqual(self.store.trash_root.stat().st_mode & 0o777,0o700)
    def test_cancel_keeps_source_and_no_partial_target(self):
        p=self.make(data=b'a'*(1024*1024)); r=self.row(self.src,p.name); cancel=[False]
        def progress(n): cancel[0]=True
        with self.assertRaises(Cancelled): self.store.transfer(self.src,r,self.dst,cancel=lambda:cancel[0],progress=progress)
        self.assertEqual(p.stat().st_size,1024*1024); self.assertEqual(list(self.dst.iterdir()),[])
    def test_tree_copy_and_self_copy(self):
        folder=self.src/'tree'; folder.mkdir(); self.make(path=folder); (folder/'child').mkdir(); self.make('b.txt',b'b',folder/'child')
        r=self.row(self.src,'tree')
        with self.assertRaises(FilesError): self.store.transfer(self.src,r,folder)
        self.assertTrue(self.store.transfer(self.src,r,self.dst)); self.assertEqual((self.dst/'tree/child/b.txt').read_bytes(),b'b')
        self.assertEqual((self.dst/'tree/a.txt').stat().st_mode & 0o777,0o600)
    def test_symlink_refusal_copy_trash_rename_and_nested(self):
        outside=self.root/'outside'; outside.mkdir(); keep=self.make(path=outside)
        link=self.src/'link'; link.symlink_to(outside,target_is_directory=True); r=self.row(self.src,'link')
        with self.assertRaises(OSError): self.store.listing(link)
        for op in (lambda:self.store.transfer(self.src,r,self.dst),lambda:self.store.trash(self.src,r),lambda:self.store.rename(self.src,r,'new')):
            with self.assertRaises(FilesError): op()
        tree=self.src/'tree'; tree.mkdir(); (tree/'link').symlink_to(outside,target_is_directory=True)
        with self.assertRaises(FilesError): self.store.transfer(self.src,self.row(self.src,'tree'),self.dst)
        self.assertEqual(list(self.dst.iterdir()),[]); self.assertEqual(keep.read_bytes(),b'hello')
        # Renaming a containing directory moves the link itself, never its target.
        self.store.trash(self.src,self.row(self.src,'tree')); self.assertEqual(keep.read_bytes(),b'hello')
    def test_media_read_only(self):
        p=self.make(path=self.media); r=self.row(self.media,p.name)
        self.assertTrue(self.store.transfer(self.media,r,self.dst)); self.assertTrue(p.exists())
        for op in (lambda:self.store.trash(self.media,r),lambda:self.store.rename(self.media,r,'new'),lambda:self.store.mkdir(self.media,'new'),lambda:self.store.transfer(self.media,r,self.dst,move=True)):
            with self.assertRaises(FilesError): op()
    def test_no_traversal_or_unsafe_permissions(self):
        for p in (self.home/'..',self.root):
            with self.assertRaises(FilesError): self.store.listing(p)
        for n in ('../oops','a/b','.','..','\nxx','.sklo-copy-fake'):
            with self.assertRaises(FilesError): self.store.mkdir(self.src,n)
        self.dst.chmod(0o777)
        with self.assertRaises(FilesError): self.store.mkdir(self.dst,'no')
    def test_stale_selection_and_replace_race(self):
        p=self.make(data=b'original'); r=self.row(self.src,p.name); p.write_bytes(b'changed')
        with self.assertRaises(FilesError): self.store.trash(self.src,r)
        self.assertEqual(p.read_bytes(),b'changed')
        old=self.make(data=b'old',path=self.dst); r=self.row(self.src,p.name)
        with self.assertRaises(FilesError): self.store.transfer(self.src,r,self.dst,policy='replace',progress=lambda n:old.write_bytes(b'newer'))
        self.assertEqual(old.read_bytes(),b'newer'); self.assertFalse(self.store.trash_root.exists())
    def test_trash_symlink_fails_closed(self):
        p=self.make(); outside=self.root/'outside'; outside.mkdir()
        (self.home/'.local').symlink_to(outside,target_is_directory=True)
        with self.assertRaises(OSError): self.store.trash(self.src,self.row(self.src,p.name))
        self.assertTrue(p.exists()); self.assertEqual(list(outside.iterdir()),[])
    def test_text_size_unicode_and_special(self):
        p=self.make(data='Привіт'.encode()); self.assertEqual(self.store.read_text(self.src,self.row(self.src,p.name)),'Привіт')
        p.write_bytes(b'x'*65537)
        with self.assertRaises(FilesError): self.store.read_text(self.src,self.row(self.src,p.name))
        os.mkfifo(self.src/'pipe'); r=self.row(self.src,'pipe')
        with self.assertRaises(FilesError): self.store.transfer(self.src,r,self.dst)
    def test_external_allowlist_no_shell(self):
        p=self.make('test; a.mp4'); script=self.make('bad.desktop',b'[Desktop Entry]\nExec=anything')
        fake=Mock(); fake.poll.return_value=None
        with patch('files_backend.os.access',return_value=True),patch.dict(os.environ,{'SWAYSOCK':''}),patch('files_backend.subprocess.Popen',return_value=fake) as spawn,patch('files_backend.subprocess.run',return_value=Mock(stdout=b'evil.desktop\n',returncode=0)):
            self.store.open_external(self.src,self.row(self.src,p.name))
            argv=spawn.call_args.args[0]; self.assertEqual(argv[0],'/usr/bin/mpv'); self.assertEqual(argv[-1],str(p)); self.assertFalse(spawn.call_args.kwargs['shell'])
            with self.assertRaises(FilesError): self.store.open_external(self.src,self.row(self.src,script.name))
            self.assertEqual(spawn.call_count,1)
    def test_directory_limit_and_mount_guard(self):
        self.make('a.txt'); self.make('b.txt')
        with patch('files_backend.LIMIT',1):
            with self.assertRaises(FilesError): self.store.listing(self.src)
        with patch('files_backend.mount_id',side_effect=[1,2]):
            with self.assertRaises(FilesError): self.store.mkdir(self.src,'no')

if __name__=='__main__': unittest.main()
