# SPDX-License-Identifier: GPL-2.0-or-later
"""PipeWire desktop state as seen by Qt models and their file reader."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from audio_backend import AudioError, SPEAKER, unavailable, write_state

try:
    from PySide6.QtCore import QCoreApplication
except ImportError:
    QCoreApplication = None

USB = 'alsa_output.usb-test'
OUTPUTS = [dict(name=SPEAKER, label='Динаміки', kind='speaker'),
           dict(name=USB, label='USB', kind='usb')]


def state(**kwargs):
    audio = dict(unavailable(''), volume=8, active=SPEAKER, outputs=OUTPUTS)
    return {**audio, **kwargs}


@unittest.skipUnless(QCoreApplication, 'Потрібний PySide6')
class AudioModelsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_pipewire_actions_and_signal_counts(self):
        from settings_model import SettingsModel

        send, power = Mock(), Mock()
        with patch.dict(os.environ, SKLO_AUDIO_PIPEWIRE='1'):
            model = SettingsModel(power=power, bus=Mock(), audio_send=send)
        self.addCleanup(model.stop)
        desktop, outputs = Mock(), Mock()
        model.desktopChanged.connect(desktop)
        model.audioOutputsChanged.connect(outputs)

        def sample(**kwargs):
            model.desktopSample(dict(event=None, audio=state(**kwargs)))

        self.assertTrue(model.audioEnabled)
        sample()
        outputs.assert_called_once()
        desktop.reset_mock()
        model.setMute(True)
        send.assert_called_with('mute', True)
        sample(muted=True, ui=True)
        self.assertTrue(model.muted)
        self.assertFalse(model.popup)
        desktop.assert_called_once()

        desktop.reset_mock()
        model.setVolume(5)
        send.assert_called_with('volume', 5)
        sample(volume=5, muted=False, ui=True)
        self.assertEqual(model.volume, 5)
        self.assertFalse(model.muted)
        self.assertFalse(model.popup)
        desktop.assert_called_once()

        model.setOutput(USB)
        send.assert_called_with('output', USB)
        sample(active=USB, volume=10, ui=True)
        self.assertEqual(model.audioActive, USB)
        self.assertFalse(model.popup)
        model.setOutput('nonexistent')
        self.assertEqual(send.call_count, 3)
        outputs.assert_called_once()
        power.set_volume.assert_not_called()

        desktop.reset_mock()
        sample(active=USB, volume=11, muted=True)
        self.assertTrue(model.popup)
        self.assertEqual(model.popupStartVolume, 10)
        desktop.assert_called_once()

    def test_send_error_remains_visible_on_file_reader_tick(self):
        from settings_model import SettingsModel

        send = Mock(side_effect=AudioError('Помилка надсилання'))
        model = SettingsModel(audio_enabled=True, bus=Mock(), audio_send=send)
        self.addCleanup(model.stop)
        model.desktopSample(dict(event=None, audio=state()))
        model.setVolume(5)
        model.desktopSample(dict(event=None, audio=state(volume=9, error='Інша помилка')))
        self.assertEqual(model.audioError, 'Помилка надсилання')
        self.assertTrue(model._audio_error_timer.isActive())
        self.assertEqual(model._audio_error_timer.interval(), 3000)
        send.side_effect = None
        model.setMute(True)
        send.assert_called_with('mute', True)
        self.assertFalse(model._audio_error_timer.isActive())
        self.assertEqual(model.audioError, 'Інша помилка')

    def test_fixture_does_not_activate_pipewire(self):
        from settings_model import SettingsModel

        with patch.dict(os.environ, SKLO_AUDIO_PIPEWIRE='0'):
            legacy = SettingsModel(fixture=True, bus=Mock())
            preview = SettingsModel(fixture=True, bus=Mock(), audio_enabled=True)
        self.addCleanup(legacy.stop)
        self.addCleanup(preview.stop)
        self.assertFalse(legacy.audioEnabled)
        legacy.desktopSample(dict(event=None, volume=9))
        self.assertEqual(legacy.volume, 9)
        self.assertTrue(legacy.popup)
        self.assertTrue(preview.audioEnabled)
        preview.setMute(True)
        preview.setVolume(9)
        self.assertFalse(preview.muted)
        self.assertFalse(preview.popup)

    def test_file_reader_uses_session_audio_in_pipewire_mode(self):
        from desktop_runtime import FileReader

        with (tempfile.TemporaryDirectory() as tmp,
              patch.dict(os.environ, SKLO_AUDIO_PIPEWIRE='1'),
              patch('desktop_runtime.volume_level') as legacy_volume):
            root = Path(tmp)
            runtime = root/'run/sklo-shell'
            runtime.mkdir(parents=True)
            write_state(runtime, state(volume=7, muted=True, ui=True))
            preferences = Mock()
            preferences.load.return_value = {}
            reader = FileReader(root, preferences, preferences)
            samples = []
            reader.sample.connect(samples.append)
            try:
                reader.start()
                self.assertEqual(samples[-1]['audio'], state(volume=7, muted=True, ui=True))
                self.assertEqual(samples[-1]['volume'], 7)
                self.assertIn(str(runtime), reader.watcher.directories())
                write_state(runtime, state(volume=12))
                reader.read()
                self.assertEqual(samples[-1]['audio'], state(volume=12))
                (runtime/'audio.json').unlink()
                reader.read()
                self.assertEqual(samples[-1]['audio'], unavailable())
                self.assertEqual(samples[-1]['volume'], -1)
                legacy_volume.assert_not_called()
            finally:
                reader.timer.stop()
                reader.debounce.stop()
