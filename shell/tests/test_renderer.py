# SPDX-License-Identifier: GPL-2.0-or-later
"""Renderer environment at the first Qt import, without requiring Qt."""
import builtins
import contextlib
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SHELL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SHELL))
from main import load_config, main, run_qt


class BeforeQt(Exception):
    pass


class RendererTests(unittest.TestCase):
    def at_qt_import(self, renderer, env, screenshot=None):
        config = load_config(SHELL / 'config/shell.example.json')
        config['renderer'] = renderer
        original_import = builtins.__import__
        observed = {}

        def intercept(name, *args, **kwargs):
            if name.startswith('PySide6'):
                observed.update(os.environ)
                raise BeforeQt
            return original_import(name, *args, **kwargs)

        log = io.StringIO()
        with patch.dict(os.environ, env, clear=True), contextlib.redirect_stderr(log):
            with patch('builtins.__import__', side_effect=intercept):
                with self.assertRaises(BeforeQt):
                    run_qt(config, 'home', screenshot)
        return observed, log.getvalue()

    def test_live_selection_before_import(self):
        for renderer in ('software', 'gpu', 'opengl'):
            with self.subTest(renderer=renderer):
                env, log = self.at_qt_import(renderer, {})
                self.assertEqual(env.get('QT_QUICK_BACKEND'),
                                 'software' if renderer == 'software' else None)
                self.assertEqual(log, f'Рендер: {renderer}\n')
                self.assertEqual(env.get('QSG_RHI_BACKEND'),
                                 'opengl' if renderer == 'opengl' else None)

    def test_explicit_opengl_pins_rhi_while_gpu_allows_environment(self):
        for renderer, expected in [('opengl', 'opengl'), ('gpu', 'vulkan')]:
            env, _ = self.at_qt_import(renderer, {'QSG_RHI_BACKEND': 'vulkan'})
            self.assertEqual(env['QSG_RHI_BACKEND'], expected)

    def test_existing_environment_wins(self):
        for renderer in ('software', 'gpu', 'opengl'):
            for backend in ('software', 'opengl', ''):
                with self.subTest(renderer=renderer, backend=backend):
                    env, log = self.at_qt_import(renderer, {'QT_QUICK_BACKEND': backend})
                    self.assertEqual(env['QT_QUICK_BACKEND'], backend)
                    self.assertNotIn('QSG_RHI_BACKEND', env)
                    self.assertEqual(log, f'Рендер: QT_QUICK_BACKEND={backend} (з оточення)\n')

    def test_screenshot_still_forces_software_and_scale(self):
        for renderer in ('software', 'gpu', 'opengl'):
            with self.subTest(renderer=renderer):
                env, log = self.at_qt_import(renderer, {
                    'QT_QUICK_BACKEND': 'opengl', 'QT_QPA_PLATFORM': 'wayland',
                    'QT_SCALE_FACTOR': '2', 'QT_SCREEN_SCALE_FACTORS': '2',
                    'QT_FONT_DPI': '192'}, Path('unused.png'))
                self.assertEqual(env['QT_QUICK_BACKEND'], 'software')
                self.assertEqual(env['QT_QPA_PLATFORM'], 'offscreen')
                self.assertEqual(env['QT_SCALE_FACTOR'], '1')
                self.assertNotIn('QT_SCREEN_SCALE_FACTORS', env)
                self.assertNotIn('QT_FONT_DPI', env)
                self.assertEqual(log, '')

    def test_validate_only_does_not_configure_renderer(self):
        with patch.dict(os.environ, {}, clear=True), patch('main.run_qt') as run:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(['--config', str(SHELL / 'config/shell.example.json'),
                                       '--validate-only']), 0)
            run.assert_not_called()
            self.assertNotIn('QT_QUICK_BACKEND', os.environ)
