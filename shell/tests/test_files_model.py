# SPDX-License-Identifier: GPL-2.0-or-later
import errno
from pathlib import Path
import tempfile
from threading import Event
import time
import unittest

from builtin_programs import ProgramError
from files_backend import FileStore, STAGE_MESSAGE

try:
    from PySide6.QtCore import QCoreApplication, QSize
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from files_model import FilesModel, PreviewProvider, error_message
except ImportError:
    QCoreApplication = None


class PausedStore(FileStore):
    def __init__(self, home):
        super().__init__(home, home/'media')
        self.second_item = Event()
        self.resume = Event()
        self.failure = None

    def transfer(self, source, row, *args, **kwargs):
        if row['name'] == 'b.txt':
            self.second_item.set()
            if not self.resume.wait(5):
                raise TimeoutError('Test did not resume the transfer')
            if self.failure:
                raise self.failure
        return super().transfer(source, row, *args, **kwargs)


@unittest.skipUnless(QCoreApplication, 'Потрібний PySide6')
class FilesModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.store = PausedStore(self.home)
        self.model = FilesModel(store=self.store)
        self.addCleanup(self.model.worker.shutdown)
        self.addCleanup(self.model.stop)
        self.addCleanup(self.store.resume.set)

    def until(self, condition):
        deadline = time.monotonic() + 5
        while not condition():
            self.assertLess(time.monotonic(), deadline, 'FilesModel timed out')
            QTest.qWait(5)

    def begin_batch(self):
        destination = self.home/'dst'
        destination.mkdir(mode=0o700)
        names = ('a.txt', 'b.txt', 'c.txt')
        for name in names:
            (self.home/name).write_text(name, encoding='utf-8')
        self.model.activate()
        self.until(lambda: not self.model.busy)
        for name in names:
            self.model.select(name)
        self.model.stage(False)
        self.model.navigate(str(destination))
        self.until(lambda: not self.model.busy)
        return destination

    def assert_partial(self, destination):
        self.assertEqual([path.name for path in destination.iterdir()], ['a.txt'])
        self.assertEqual([row['name'] for row in self.model.rows], ['a.txt'])
        self.assertFalse(self.model.canPaste)
        for name in ('a.txt', 'b.txt', 'c.txt'):
            self.assertEqual((self.home/name).read_text(encoding='utf-8'), name)

    def test_batch_cancel_and_progress_signals(self):
        destination = self.begin_batch()
        changes = []
        for signal in ('rowsChanged', 'placesChanged', 'crumbsChanged', 'selectionChanged', 'progressChanged'):
            getattr(self.model, signal).connect(lambda s=signal: changes.append(s))
        self.model.paste('skip')
        self.until(lambda: self.store.second_item.is_set() and self.model._bytes > 0)
        self.assertEqual(changes, ['progressChanged', 'progressChanged'])
        self.model.cancel()
        self.store.resume.set()
        self.until(lambda: not self.model.busy)
        self.assertIn('Скасовано', self.model.error)
        self.assert_partial(destination)

    def test_batch_error_keeps_completed_items_and_refreshes(self):
        destination = self.begin_batch()
        self.store.failure = PermissionError(errno.EACCES, 'test')
        self.store.resume.set()
        self.model.paste('skip')
        self.until(lambda: not self.model.busy)
        self.assertEqual(self.model.error, 'Немає прав для цієї дії')
        self.assertIn('частково', self.model.status)
        self.assert_partial(destination)

    def test_select_and_step_over_unsupported_image(self):
        photo = QImage(24, 16, QImage.Format.Format_RGB32)
        photo.fill(0xff224466)
        for name in ('a.png', 'c.png'):
            self.assertTrue(photo.save(str(self.home/name)))
        (self.home/'b.svg').write_text('<svg/>', encoding='utf-8')
        stage = '.sklo-copy-' + 'a' * 32
        (self.home/stage).mkdir(mode=0o700)
        self.model.activate()
        self.until(lambda: not self.model.busy)
        changes = []
        self.model.rowsChanged.connect(lambda: changes.append('rows'))
        self.model.selectionChanged.connect(lambda: changes.append('selection'))
        self.model.select('a.png')
        self.assertEqual(changes, ['selection'])
        self.model.clearSelection()
        self.model.open(stage)
        self.assertEqual(self.model.error, STAGE_MESSAGE)
        self.model.open('a.png')
        self.until(lambda: self.model.previewName == 'a.png')
        self.model.stepImage(1)
        self.until(lambda: self.model.previewName == 'c.png')
        self.model.stepImage(-1)
        self.until(lambda: self.model.previewName == 'a.png')

    def test_thumbnail_cache_evicts_least_recently_used(self):
        photo = QImage(24, 16, QImage.Format.Format_RGB32)
        photo.fill(0xff224466)
        for i in range(25):
            self.assertTrue(photo.save(str(self.home/f'{i:02}.png')))
        rows = self.store.listing(self.home)
        provider = PreviewProvider()
        provider.set_rows(self.store, str(self.home), rows)
        keys = [row['thumb'].removeprefix('image://sklo-files/') for row in rows]
        for key in keys[:24]:
            self.assertEqual(provider.requestImage(key, None, QSize()).size(), QSize(24, 16))
        provider.requestImage(keys[0], None, QSize())
        provider.requestImage(keys[24], None, QSize())
        self.assertEqual(list(provider.cache), keys[2:24] + [keys[0], keys[24]])

    def test_specific_errors(self):
        self.assertEqual(error_message(FileExistsError()), 'Назва вже існує')
        self.assertEqual(error_message(OSError(errno.ENOSPC, 'test')), 'Недостатньо місця на диску')
        self.assertEqual(error_message(ProgramError('Небезпечний файл')), 'Небезпечний файл')
