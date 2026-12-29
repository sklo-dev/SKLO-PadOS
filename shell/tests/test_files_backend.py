# SPDX-License-Identifier: GPL-2.0-or-later
import errno
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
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

    def test_replace_refuses_hardlinked_destination(self):
        source = self.make(data=b'new')
        target = self.make(data=b'old', path=self.dst)
        link = self.dst/'other.txt'
        os.link(target, link)
        row = self.row(self.src, source.name)
        for move in (False, True):
            with self.subTest(move=move), self.assertRaises(FilesError):
                self.store.transfer(self.src, row, self.dst, move=move, policy='replace')
        self.assertEqual(source.read_bytes(), b'new')
        self.assertEqual(target.read_bytes(), b'old')
        self.assertTrue(link.samefile(target))
        self.assertFalse(self.store.trash_root.exists())

    def test_trash_spec_and_permissions(self):
        p=self.make('Їжа 100%.txt'); r=self.row(self.src,p.name)
        ident=self.store.trash(self.src,r); self.assertFalse(p.exists())
        self.assertEqual((self.store.trash_root/'files'/ident).read_bytes(),b'hello')
        meta=self.store.trash_root/'info'/(ident+'.trashinfo'); data=meta.read_text()
        self.assertEqual(unquote(data.splitlines()[1][5:]),str(p)); self.assertIn('[Trash Info]',data)
        self.assertEqual(meta.stat().st_mode & 0o777,0o600)
        for directory in (self.store.trash_root, meta.parent, self.store.trash_root/'files'):
            self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)

    def test_trash_reuses_existing_safe_directories(self):
        trash = self.store.trash_root
        (trash/'files').mkdir(parents=True)
        (trash/'info').mkdir()
        for directory, mode in ((trash.parents[1], 0o775), (trash.parent, 0o775),
                                (trash, 0o755), (trash/'files', 0o775), (trash/'info', 0o755)):
            directory.chmod(mode)
        gid = trash.stat().st_gid
        with (patch('builtin_programs.pwd.getpwuid', return_value=SimpleNamespace(pw_gid=gid)),
              patch('builtin_programs.grp.getgrgid', return_value=SimpleNamespace(gr_mem=[]))):
            source = self.make()
            name = self.store.trash(self.src, self.row(self.src, source.name))
            self.assertEqual(name, 'a.txt')
            self.assertEqual((trash/'files'/name).read_bytes(), b'hello')
            (trash/'info').chmod(0o777)
            source = self.make()
            with self.assertRaises(FilesError):
                self.store.trash(self.src, self.row(self.src, source.name))
            self.assertEqual(source.read_bytes(), b'hello')

    def test_trash_collisions_and_long_utf8_name(self):
        trash = self.store.trash_root
        original = 'ї' * 125 + '.txt'
        # An existing payload without metadata must also reserve its name.
        with self.store.trash_dirs():
            only_data = trash/'files'/'a.txt'
            only_data.write_bytes(b'old orphan')
        data_collision = self.make('a.txt')
        ident = self.store.trash(self.src, self.row(self.src, data_collision.name))
        self.assertNotEqual(ident, data_collision.name)
        self.assertEqual(only_data.read_bytes(), b'old orphan')
        self.assertFalse((trash/'info'/'a.txt.trashinfo').exists())
        self.assertEqual((trash/'files'/ident).read_bytes(), b'hello')
        names = []
        for contents in (b'first', b'second'):
            source = self.make(original, contents)
            name = self.store.trash(self.src, self.row(self.src, original))
            names.append(name)
            self.assertTrue(name.startswith('ї'))
            self.assertTrue(name.endswith('.txt'))
            self.assertEqual((trash/'files'/name).read_bytes(), contents)
            data = (trash/'info'/(name + '.trashinfo')).read_text()
            self.assertEqual(unquote(data.splitlines()[1][5:]), str(source))
        self.assertNotEqual(*names)
        self.assertEqual((trash/'files'/names[0]).read_bytes(), b'first')

    def test_reserved_trash_destination_when_trash_absent(self):
        share = self.store.trash_root.parent
        share.mkdir(parents=True, mode=0o700)
        local_file = self.make('local.txt', path=share)
        source = self.make('Trash')
        row = self.row(self.src, source.name)
        operations = (
            lambda: self.store.mkdir(share, 'Trash'),
            lambda: self.store.rename(share, self.row(share, local_file.name), 'Trash'),
            lambda: self.store.transfer(self.src, row, share),
            lambda: self.store.transfer(self.src, row, share, move=True),
        )
        for operation in operations:
            with self.assertRaisesRegex(FilesError, 'Відкрийте Кошик'):
                operation()
            self.assertFalse(self.store.trash_root.exists())
        self.assertEqual(local_file.read_bytes(), b'hello')
        self.assertEqual(source.read_bytes(), b'hello')

    def test_writes_in_group_writable_directory_require_private_group(self):
        self.dst.chmod(0o775)
        gid = self.dst.stat().st_gid
        with (patch('builtin_programs.pwd.getpwuid', return_value=SimpleNamespace(pw_gid=gid)),
              patch('builtin_programs.grp.getgrgid', return_value=SimpleNamespace(gr_mem=[])) as group):
            self.store.mkdir(self.dst, 'allowed')
            self.assertTrue((self.dst/'allowed').is_dir())
            group.return_value = SimpleNamespace(gr_mem=['another-user'])
            with self.assertRaises(FilesError):
                self.store.mkdir(self.dst, 'shared-group')
            group.return_value = SimpleNamespace(gr_mem=[])
            self.dst.chmod(0o777)
            with self.assertRaises(FilesError):
                self.store.mkdir(self.dst, 'world-writable')

    def test_enospc_during_copy_and_trashinfo_writes(self):
        source = self.make(data=b'new')
        target = self.make(data=b'old', path=self.dst)
        row = self.row(self.src, source.name)
        fdopen = os.fdopen

        def partial_write(fd, mode):
            stream = fdopen(fd, mode)
            if mode != 'wb':
                return stream
            write = stream.write

            def no_space(data):
                write(data[:2])
                stream.flush()
                raise OSError(errno.ENOSPC, 'disk full')

            stream.write = no_space
            return stream

        with patch('files_backend.os.fdopen', side_effect=partial_write):
            with self.assertRaises(OSError) as error:
                self.store.transfer(self.src, row, self.dst, policy='replace')
            self.assertEqual(error.exception.errno, errno.ENOSPC)
            self.assertEqual(list(self.dst.iterdir()), [target])
            self.assertEqual(target.read_bytes(), b'old')
            self.assertFalse(self.store.trash_root.exists())
            with self.assertRaises(OSError) as error:
                self.store.trash(self.src, row)
            self.assertEqual(error.exception.errno, errno.ENOSPC)
        self.assertEqual(source.read_bytes(), b'new')
        for part in ('files', 'info'):
            self.assertEqual(list((self.store.trash_root/part).iterdir()), [])

    def test_staging_is_visible_and_parent_copy_preserves_contents(self):
        stage = self.src/('.sklo-copy-' + 'a' * 32)
        stage.mkdir(mode=0o700)
        (stage/'data').write_bytes(b'partial')
        for hidden in (False, True):
            self.assertEqual(self.store.listing(self.src, hidden)[0]['kind'], 'staging')
        self.assertTrue(self.store.transfer(self.home, self.row(self.home, self.src.name), self.dst))
        self.assertEqual((self.dst/self.src.name/stage.name/'data').read_bytes(), b'partial')
        self.assertEqual((stage/'data').read_bytes(), b'partial')

    def test_bad_date_does_not_hide_entry(self):
        from datetime import datetime

        bad = self.make('bad.txt')
        os.utime(bad, (1, 1))
        self.make('good.txt')

        for exception in (OSError, ValueError, OverflowError):
            def format_date(timestamp):
                if timestamp == 1:
                    raise exception
                return datetime.fromtimestamp(timestamp)

            with patch('files_backend.datetime') as clock:
                clock.fromtimestamp.side_effect = format_date
                self.assertEqual(self.row(self.src, bad.name)['date'], '—')
                self.assertNotEqual(self.row(self.src, 'good.txt')['date'], '—')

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
        p=self.make('-test; a.mp4'); script=self.make('bad.desktop',b'[Desktop Entry]\nExec=anything')
        fake=Mock(); fake.poll.return_value=None
        with patch('files_backend.os.access',return_value=True),patch.dict(os.environ,{'SWAYSOCK':''}),patch('files_backend.subprocess.Popen',return_value=fake) as spawn,patch('files_backend.subprocess.run',return_value=Mock(stdout=b'evil.desktop\n',returncode=0)):
            self.store.open_external(self.src,self.row(self.src,p.name))
            argv=spawn.call_args.args[0]; self.assertEqual(argv[0],'/usr/bin/mpv'); self.assertEqual(argv[-2:],['--',str(p)]); self.assertFalse(spawn.call_args.kwargs['shell'])
            with self.assertRaises(FilesError): self.store.open_external(self.src,self.row(self.src,script.name))
            self.assertEqual(spawn.call_count,1)

    def test_pdf_and_html_use_only_the_allowed_browser(self):
        fake = Mock()
        fake.poll.return_value = 0
        for name in ('-звіт.pdf', '-сторінка.html'):
            source = self.make(name)
            row = self.row(self.src, name)
            with (patch.dict(os.environ, {'SWAYSOCK': ''}),
                  patch('files_backend.os.path.isfile', return_value=True),
                  patch('files_backend.os.access') as executable,
                  patch('files_backend.subprocess.Popen', return_value=fake) as spawn,
                  patch('files_backend.subprocess.run') as query):
                executable.return_value = True
                query.return_value.stdout = b'evil.desktop\n'
                self.store.open_external(self.src, row)
                self.assertEqual(spawn.call_args.args[0],
                                 ['/usr/bin/google-chrome', '--new-window', '--', source.as_uri()])
                self.assertFalse(spawn.call_args.kwargs['shell'])
                executable.side_effect = lambda path, mode: path == '/usr/bin/firefox-esr'
                with self.assertRaises(FilesError):
                    self.store.open_external(self.src, row)
                query.return_value.stdout = b'firefox-esr.desktop\n'
                self.store.open_external(self.src, row)
                self.assertEqual(spawn.call_args.args[0], ['/usr/bin/firefox-esr', '--', source.as_uri()])
                self.assertEqual(spawn.call_count, 2)
    def test_directory_limit_and_mount_guard(self):
        self.make('a.txt'); self.make('b.txt')
        with patch('files_backend.LIMIT',1):
            rows=self.store.listing(self.src)
            self.assertEqual([r['name'] for r in rows],['a.txt'])
            self.assertEqual(rows.total,2)
            rows=self.store.listing(self.src,query='b.TXT')
            self.assertEqual([r['name'] for r in rows],['b.txt'])
            self.assertEqual(rows.total,1)
        with patch('files_backend.mount_id',side_effect=[1,2]):
            with self.assertRaises(FilesError): self.store.mkdir(self.src,'no')

if __name__=='__main__': unittest.main()
