# SPDX-License-Identifier: GPL-2.0-or-later
"""Local-only resolver: synthetic desktop, package, and Chrome sources."""
import os
from pathlib import Path
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch

import app_icons
from app_icons import (MAX_FILE, MAX_SVG_USES, MIN_QTERMINAL_PACKAGE_PX, icon_sources,
                       resolve_app, resolve_icon, safe_svg, valid_icon)
from icon_fixtures import SVG, png

class LocalIcons(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root, self.home = (self.base / name for name in ('share', 'home'))
        for p in (self.root, self.home):
            p.mkdir()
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
        return resolve_app(self.app if app is None else app, self.root, home=self.home)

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
        self.assertEqual(icon_sources(cfg,root=self.root,home=self.home),
                         {'app:qterminal':p.as_uri(),'app:second':other.as_uri()})

    def test_chrome_url_uses_fallback_without_searching_other_sources(self):
        self.icon('google-chrome')
        self.desktop('google-chrome', 'google-chrome %U', 'google-chrome')
        self.desktop('site', ' '.join(self.web['command']), 'local-site')
        self.icon('local-site')
        with (patch('app_icons.desktop_candidates') as desktop,
              patch('app_icons.profile_for') as profile):
            self.assertEqual(self.resolve(self.web), '')
            self.assertEqual(self.resolve(dict(self.web, command=self.web['command'] +
                                              ['--app-id=invalid'])), '')
            desktop.assert_not_called()
            profile.assert_not_called()

    def test_ordinary_chrome_ignores_web_desktop_entry(self):
        web_icon = self.icon('local-site')
        self.desktop('chrome-youtube', ' '.join(self.web['command']), 'local-site')
        expected = self.icon('google-chrome')
        command = ['google-chrome']
        self.assertEqual(self.resolve(dict(self.web, command=command)), expected.as_uri())
        self.assertEqual(self.resolve(dict(self.web, icon=str(web_icon))), web_icon.as_uri())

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

    def test_desktop_bom_whitespace_and_double_quotes(self):
        actual = self.icon('quoted')
        self.write(self.root / 'applications/qterminal.desktop',
                   b'\xef\xbb\xbf[Desktop Entry]\n Type = Application \n'
                   b' Exec = "/usr/bin/qterminal" "a b" %F \n Icon = quoted \n')
        self.assertEqual(self.resolve(), actual.as_uri())
        self.desktop('qterminal', "'/usr/bin/qterminal' %F", 'quoted')
        self.assertEqual(self.resolve(), '')
        self.assertEqual(app_icons.option(['chrome', '--app', 1], '--app'), '')

    def test_svg_limits_and_local_fragments(self):
        def svg(body='', attrs=''):
            return (f'<svg xmlns="http://www.w3.org/2000/svg" '
                    f'xmlns:xlink="http://www.w3.org/1999/xlink" {attrs}>{body}</svg>').encode()

        self.assertTrue(safe_svg(svg(
            '<rect id="r"/><use xlink:href="#r"/><style>rect{fill:url("#r")}</style>',
            'width="64PX" height="auto" viewBox="-32, -24, 64, 48"')))
        self.assertTrue(safe_svg(svg(
            '<svg width="20000" viewBox="0 0 20000 20000"><rect height="inherit"/></svg>',
            'width="16MM" height="32px" viewBox="0 0 64 64"')))
        invalid = (
            svg('<style><x/>@import url(https://example.test/x);</style>'),
            svg('<style><x/>rect{fill:url(https://example.test/x)}</style>'),
            svg('<filter/>'), svg('<feGaussianBlur/>'), svg('<foreignObject/>'),
            svg('<script/>'), svg('<rect onload="anything"/>'),
            svg('<use xlink:href="https://example.test/x.svg#r"/>'),
            svg('<rect id="r"/><use id="u" href="#r"/><use href="#u"/>'),
            svg('<rect id="r"/><g id="g"><use href="#r"/></g><use href="#g"/>'),
            svg('<g id="g"><use href="#g"/></g>'),
            svg('<use href="#r"/>' * (MAX_SVG_USES + 1)),
            svg('<rect/>' * 4096),
            svg(attrs='width="4097"'), svg(attrs='height="100IN"'),
            svg(attrs='viewBox="0 0 1e100 64"'), svg(attrs='viewBox="-4097 0 64 64"'),
            b'<!DOCTYPE svg>' + svg(), b'<!ENTITY x "x">' + svg(),
        )
        for data in invalid:
            with self.subTest(svg=data[:160]):
                self.assertFalse(safe_svg(data))

    def test_qterminal_package_raster_threshold_with_configured_name(self):
        app = dict(self.app, icon='qterminal', fallback_icon='prompt')
        small = self.icon('qterminal', '64x64', png(64, 64), 'png')
        self.desktop('qterminal', 'qterminal', 'qterminal')
        self.assertEqual(self.resolve(app), '')
        px = MIN_QTERMINAL_PACKAGE_PX
        preferred = self.icon('qterminal', f'{px}x{px}', png(px, px), 'png')
        self.assertEqual(self.resolve(app), preferred.as_uri())
        self.assertEqual(self.resolve(dict(app, icon=str(small))), small.as_uri())

    def test_io_caches_hicolor_and_skips_duplicate_candidates(self):
        missing = dict(self.app, icon='qterminal')
        other = self.icon('other')
        config = {'apps': [missing, dict(self.app, app_id='other', icon='other')], 'dock': {'apps': []}}
        self.icon('other', '256x256', png(256, 256), 'png')
        with (patch('app_icons.entries', wraps=app_icons.entries) as scan,
              patch('app_icons.resolve_icon', wraps=app_icons.resolve_icon) as lookup,
              patch('app_icons.image_info', wraps=app_icons.image_info) as opened):
            self.assertEqual(icon_sources(config, root=self.root, home=self.home),
                             {'app:other': other.as_uri()})
        hicolor = [args[0] for args, _ in scan.call_args_list if args[0].name == 'hicolor']
        self.assertEqual(len(hicolor), 2)
        self.assertEqual(len(set(hicolor)), 2)
        self.assertEqual([args[0] for args, _ in lookup.call_args_list].count('qterminal'), 1)
        self.assertFalse(any(args[0].name == 'other.png' for args, _ in opened.call_args_list))

    def test_manifest_png_reads_only_the_header_and_returns_original_uri(self):
        ident = 'a' * 32
        app = dict(self.web, command=self.web['command'] + ['--app-id=' + ident])
        path = self.write(self.profile / 'Web Applications/Manifest Resources' / ident /
                          'Icons/192.png', png(192, 192))
        read_sizes = []
        open_local = app_icons.open_local

        class ReadSpy:
            def __init__(self, stream):
                self.stream = stream

            def read(self, size):
                read_sizes.append(size)
                return self.stream.read(size)

        @contextmanager
        def spy(*args, **kwargs):
            with open_local(*args, **kwargs) as (resolved, stream, info):
                yield resolved, ReadSpy(stream), info

        with (patch('app_icons.open_local', spy),
              patch('app_icons.desktop_candidates') as desktop):
            self.assertEqual(self.resolve(app), path.as_uri())
            desktop.assert_not_called()
        self.assertEqual(read_sizes, [24])

    def test_file_replacement_during_open_and_fifo(self):
        path = self.write(self.base / 'picked.svg', SVG)
        target = self.write(self.base / 'other.svg', SVG)
        open_fd = os.open

        def replace_before_open(name, flags):
            path.unlink()
            path.symlink_to(target)
            return open_fd(name, flags)

        with patch('app_icons.os.open', replace_before_open):
            self.assertEqual(resolve_icon(str(path), self.root), '')
        path.unlink()
        os.mkfifo(path)
        self.assertEqual(resolve_icon(str(path), self.root), '')

    def test_validation(self):
        for value in ('google-chrome','/tmp/x.svg','/tmp/x y.png','x.png'):
            self.assertTrue(valid_icon(value))
        for value in ('../bad','x/y.png','/tmp/../x.svg','https://x/a.svg','/tmp/a.jpg','x\n',None):
            self.assertFalse(valid_icon(value))

if __name__ == '__main__':
    unittest.main()
