# SPDX-License-Identifier: GPL-2.0-or-later
"""Local-only resolver: synthetic desktop, package, and Chrome sources."""
import hashlib
import os
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest
import zlib
from app_icons import (MAX_FILE, cache_png, icon_sources, resolve_app, resolve_icon,
                       safe_svg, valid_icon)

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" fill="#456"/></svg>'


def png(w=32, h=32):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag+data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress((b'\0'+b'\x45\x67\x89\xff'*w)*h)) + chunk(b'IEND', b''))


class LocalIcons(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root, self.home, self.runtime = (self.base / name for name in ('share','home','run'))
        for p in (self.root,self.home,self.runtime): p.mkdir(mode=0o700)
        self.profile = self.home/'.local/share/sklo-web/chrome/Default'
        self.app = dict(name='Термінал', icon='prompt', app_id='qterminal', command=['qterminal'])
        self.web = dict(name='YouTube', icon='sklo-video', app_id='chrome-youtube', command=[
            'google-chrome', '--user-data-dir='+str(self.profile.parent), '--app=https://www.youtube.com/'])

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def icon(self, name, size='scalable', data=SVG, suffix='svg', root=None):
        return self.write((self.root if root is None else root)/'icons/hicolor'/size/'apps'/(name+'.'+suffix), data)

    def desktop(self, name, exe, icon, suffix=''):
        return self.write(self.root/'applications'/(name+'.desktop'),
                          f'[Desktop Entry]\nType=Application\nExec={exe}\nIcon={icon}\n{suffix}'.encode())

    def resolve(self, app=None):
        return resolve_app(self.app if app is None else app, self.root, home=self.home, runtime=self.runtime)

    def test_precedence_explicit_desktop_package(self):
        explicit = self.icon('explicit')
        declared = self.icon('declared')
        package = self.icon('qterminal')
        self.desktop('qterminal', '/usr/bin/qterminal %F', 'declared')
        self.assertEqual(self.resolve(dict(self.app, icon='explicit')), explicit.as_uri())
        self.assertEqual(self.resolve(dict(self.app, icon=str(explicit))), explicit.as_uri())
        self.assertEqual(self.resolve(), declared.as_uri())
        declared.unlink()
        self.assertEqual(self.resolve(), package.as_uri())
        package.unlink()
        self.assertEqual(self.resolve(), '')

    def test_desktop_match_command_not_filename_or_action(self):
        self.desktop('qterminal', 'not-qterminal', 'wrong')
        self.icon('wrong')
        self.desktop('org.example.Terminal', 'qterminal %U', 'right', '[Desktop Action New]\nIcon=wrong\n')
        expected = self.icon('right')
        self.assertEqual(self.resolve(), expected.as_uri())

    def test_strange_desktop_icon_and_duplicate_ignored(self):
        fallback = self.icon('qterminal')
        for value in ('https://example.test/evil.svg','../bad.svg','x/y.svg','file:///tmp/x.png','%f','x\\nfoo','x\nIcon=evil'):
            with self.subTest(value=value):
                self.desktop('qterminal', 'qterminal', value)
                self.assertEqual(self.resolve(), fallback.as_uri())
        self.desktop('qterminal', 'qterminal', 'evil', 'Hidden=true\n')
        self.icon('evil')
        self.assertEqual(self.resolve(), fallback.as_uri())

    def test_symlinks_size_type_and_svg_resources(self):
        outside = self.write(self.base/'outside.svg', SVG)
        p = self.root/'icons/hicolor/scalable/apps/link.svg'
        p.parent.mkdir(parents=True)
        p.symlink_to(outside)
        self.assertEqual(resolve_icon('link', self.root), '')
        self.assertEqual(resolve_icon(str(p), self.root), '')
        valid = self.icon('valid')
        p.unlink(); p.symlink_to(valid)
        self.assertEqual(resolve_icon('link', self.root), valid.as_uri())
        self.icon('large',data=SVG.ljust(MAX_FILE+1,b' '))
        self.icon('bad',data=b'not an SVG')
        self.icon('wrongtype','256x256',SVG,'png')
        self.icon('huge','2048x2048',png(1025,1),'png')
        for name in ('large','bad','wrongtype','huge'):
            self.assertEqual(resolve_icon(name,self.root),'')
        for body in ('<image href="https://example.test/a.png"/>','<use href="file:///tmp/a.svg#x"/>',
                     '<style>@import "https://example.test/x.css";</style>','<rect fill="url(https://example.test/x)"/>'):
            self.assertFalse(safe_svg(('<svg xmlns="http://www.w3.org/2000/svg">'+body+'</svg>').encode()))
        self.assertTrue(safe_svg(b'<svg xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="g"/></defs><rect fill="url(#g)"/></svg>'))

    def test_desktop_symlink_outside_and_absolute_escape(self):
        outside = self.write(self.base/'outside.desktop',b'[Desktop Entry]\nType=Application\nExec=qterminal\nIcon=evil\n')
        path = self.root/'applications/qterminal.desktop';path.parent.mkdir();path.symlink_to(outside)
        self.icon('evil')
        self.assertEqual(self.resolve(),'')
        path.unlink()
        foreign=self.write(self.base/'outside.svg', SVG)
        self.desktop('qterminal','qterminal',str(foreign))
        self.assertEqual(self.resolve(),'')

    def test_raster_prefers_not_upscaling_then_vector(self):
        small=self.icon('foo','128x128',png(128,128),'png')
        large=self.icon('foo','256x256',png(256,256),'png')
        self.assertEqual(resolve_icon('foo',self.root),large.as_uri())
        self.assertEqual(resolve_icon('foo',self.root,size=110),small.as_uri())
        vector = self.icon('foo')
        self.assertEqual(resolve_icon('foo',self.root),vector.as_uri())

    def test_builtin_and_canonical_identity(self):
        p=self.icon('qterminal'); self.icon('google-chrome')
        other=self.icon('other')
        cfg={'apps':[self.app,dict(self.app,app_id='second',icon='other'),
                     dict(self.app,app_id='sklo-settings',icon='other')],
             'dock':{'apps':[dict(self.app,icon='other')]}}
        self.assertEqual(icon_sources(cfg,root=self.root,home=self.home,runtime=self.runtime),
                         {'app:qterminal':p.as_uri(),'app:second':other.as_uri()})

    def test_web_never_uses_ordinary_chrome_icon(self):
        self.icon('google-chrome');self.desktop('google-chrome','google-chrome %U','google-chrome')
        self.assertEqual(self.resolve(self.web),'')
        self.desktop('wrong-profile', 'google-chrome --app=https://www.youtube.com/', 'wrong')
        self.icon('wrong');self.assertEqual(self.resolve(self.web),'')
        self.desktop('site', ' '.join(self.web['command']), 'local-site')
        expected = self.icon('local-site')
        self.assertEqual(self.resolve(self.web),expected.as_uri())

    def test_chrome_manifest_explicit_id(self):
        ident='a'*32
        app=dict(self.web,command=self.web['command'][:-1]+['--app-id='+ident])
        folder=self.profile/'Web Applications/Manifest Resources'/ident/'Icons'
        self.write(folder/'64.png',png(64,64))
        actual=self.write(folder/'192.png',png(192,192))
        self.write(self.profile/'Web Applications/Manifest Resources'/('b'*32)/'Icons/256.png',png(256,256))
        self.assertEqual(self.resolve(app), actual.as_uri())
        self.assertEqual(self.resolve(dict(app,command=app['command']+['--profile-directory=../Default'])),'')
        self.assertEqual(self.resolve(dict(app,command=['google-chrome','--app-id='+ident])),'')

    def test_favicon_exact_page_readonly_and_private_cache(self):
        self.profile.mkdir(parents=True)
        db=self.profile/'Favicons'
        image=png(192,192)
        with sqlite3.connect(db) as conn:
            conn.executescript('CREATE TABLE icon_mapping(page_url TEXT,icon_id INTEGER);CREATE TABLE favicon_bitmaps(id INTEGER PRIMARY KEY,icon_id INTEGER,image_data BLOB,width INTEGER,height INTEGER);')
            conn.executemany('INSERT INTO icon_mapping VALUES(?,?)',[('https://www.youtube.com/',1),('https://other.example/',2)])
            conn.executemany('INSERT INTO favicon_bitmaps VALUES(?,?,?,?,?)',[(1,1,png(32,32),32,32),(2,1,image,192,192),(3,2,png(256,256),256,256)])
        before=hashlib.sha256(db.read_bytes()).digest()
        target=self.runtime/'sklo-web-icons'/(hashlib.sha256(image).hexdigest()+'.png')
        self.assertEqual(self.resolve(self.web),target.as_uri())
        self.assertEqual(target.read_bytes(),image)
        self.assertEqual(target.stat().st_mode & 0o777,0o600)
        self.assertEqual(target.parent.stat().st_mode & 0o777,0o700)
        self.assertEqual(hashlib.sha256(db.read_bytes()).digest(),before)
        self.assertEqual(self.resolve(dict(self.web,command=self.web['command'][:-1]+['--app=https://www.youtube.com/watch?v=wrong'])),'')
        self.assertEqual(self.resolve(dict(self.web,command=self.web['command'][:-1]+['--app=https://www.youtube.com.evil/'])),'')
        self.runtime.chmod(0o755)
        self.assertEqual(self.resolve(self.web),'')

    def test_cache_refuses_symlink_and_invalid_data(self):
        target=self.base/'other';target.mkdir(mode=0o700)
        (self.runtime/'sklo-web-icons').symlink_to(target,target_is_directory=True)
        self.assertEqual(cache_png(png(),self.runtime),'')
        self.assertEqual(cache_png(b'invalid',self.runtime),'')
        self.assertEqual(list(target.iterdir()),[])

    def test_validation(self):
        for value in ('google-chrome','/tmp/x.svg','/tmp/x y.png','x.png'):
            self.assertTrue(valid_icon(value))
        for value in ('../bad','x/y.png','/tmp/../x.svg','https://x/a.svg','/tmp/a.jpg','x\n',None):
            self.assertFalse(valid_icon(value))

if __name__ == '__main__':
    unittest.main()
