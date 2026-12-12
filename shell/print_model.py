# SPDX-License-Identifier: GPL-2.0-or-later
"""Qt session models for task 049. No external process runs on the GUI thread."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt, QUrl
from files_backend import FileStore
import print_backend as backend


class Worker:
    """Plain implementation mixin. Concrete QObjects declare their own signals."""
    def _init_worker(self):
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="print-scan")
        self._future = None
        self._cancel = None
        self._callback = None
        self._stopped = False
        self._message = ""
        self._done.connect(self._finish, Qt.ConnectionType.QueuedConnection)

    def _submit(self, function, callback):
        if self.busy or self._stopped:
            return False
        self._cancel = Event()
        self._callback = callback
        self._message = ""
        self._future = self._pool.submit(function, self._cancel.is_set)
        self._future.add_done_callback(self._deliver)
        self.changed.emit()
        return True

    def _deliver(self, future):
        try:
            self._done.emit(future)
        except RuntimeError:
            pass

    def _finish_work(self, future):
        if self._stopped or self._future is not future:
            return
        callback = self._callback
        self._future = self._cancel = self._callback = None
        try:
            callback(future.result())
        except backend.Cancelled:
            self._message = "Скасовано"
        except backend.PrintError as error:
            self._message = str(error)
        except Exception:
            # File names and private command output must not enter the journal.
            self._message = "Операцію не завершено. Перевірте файл або пристрій"
        self.changed.emit()

    def _abort_work(self):
        if self._cancel is not None:
            self._cancel.set()

    def stop(self):
        self._stopped = True
        self._abort_work()
        self._pool.shutdown(wait=True, cancel_futures=True)


class PrintModel(QObject, Worker):
    changed = Signal()
    _done = Signal(object)
    def __init__(self, parent, home):
        QObject.__init__(self, parent)
        self._init_worker()
        self.store = FileStore(home)
        self._temp = None
        self._active = False
        self._rows = []
        self._index = -1
        self._source = None
        self._note = None
        self._image = False
        self._pages = 0
        self._media = "A4"
        self._job = ""
        self._stage = ""
        self._options = None
        self._pass = 0
        self._closing = False

    @Property(bool, notify=changed)
    def busy(self): return self._future is not None

    @Property(str, notify=changed)
    def message(self): return self._message

    @Slot()
    def abort(self):
        self._abort_work()

    @Slot(object)
    def _finish(self, future):
        self._finish_work(future)

    @Property(bool, notify=changed)
    def active(self): return self._active

    @Property("QVariantList", notify=changed)
    def printers(self): return self._rows

    @Property(int, notify=changed)
    def selected(self): return self._index

    @Property("QVariantMap", notify=changed)
    def printer(self):
        return self._rows[self._index] if 0 <= self._index < len(self._rows) else {}

    @Property(int, notify=changed)
    def pages(self): return self._pages

    @Property(bool, notify=changed)
    def image(self): return self._image

    @Property(str, notify=changed)
    def media(self): return self._media

    @Property(str, notify=changed)
    def stage(self): return self._stage

    @Property(str, notify=changed)
    def job(self): return self._job

    def _reset(self):
        if self._temp is not None:
            self._temp.cleanup()
        self._temp = None
        self._active = False
        self._source = self._note = None
        self._rows, self._index, self._pages = [], -1, 0
        self._stage, self._job, self._options = "", "", None
        self._pass, self._closing = 0, False

    def _begin(self):
        if self.busy or self._active or self._stopped:
            return False
        self._reset()
        self._active, self._stage = True, "options"
        try:
            self._temp = backend.workspace(self.store.home, "sklo-print-")
        except (OSError, ValueError):
            self._message = "Не вдалося створити приватну теку друку"
            self.changed.emit()
            return False
        self._media, self._image = "A4", False
        self.changed.emit()
        return True

    def _prepared(self, value):
        self._source, self._pages, self._image = value
        self.refresh()

    @Slot(str)
    def beginNote(self, text):
        if not self._begin():
            return
        self._note = text
        path = Path(self._temp.name) / "note.pdf"
        def work(cancel):
            backend.checkpoint(cancel)
            count = backend.note_pdf(text, path, "A4", cancel)
            backend.checkpoint(cancel)
            return path, count, False
        self._submit(work, self._prepared)

    def begin_file(self, store, folder, row):
        if not self._begin():
            return
        suffix = Path(row["name"]).suffix.lower()
        path = Path(self._temp.name) / ("document" + (suffix if suffix in (".pdf", ".jpg", ".jpeg", ".png") else ".bin"))
        def work(cancel):
            suffix = backend.copy_source(store, folder, row, path, cancel)
            return path, backend.pdf_pages(path, cancel) if suffix == ".pdf" else 1, suffix != ".pdf"
        self._submit(work, self._prepared)

    @Slot()
    def refresh(self):
        if self._stage != "options" or self.busy or not self._source:
            return
        previous = self.printer.get("queue")
        def ready(rows):
            self._rows = rows
            self._index = next((i for i, row in enumerate(rows) if row["queue"] == previous),
                               next((i for i, row in enumerate(rows) if row["verified"]), -1))
            self._message = "" if rows else "Домашніх принтерів не знайдено"
        self._submit(backend.discover_printers, ready)

    @Slot(int)
    def select(self, index):
        if self._stage == "options" and not self.busy and 0 <= index < len(self._rows):
            self._index = index
            self.changed.emit()

    @Slot(str)
    def setMedia(self, media):
        if self.busy or self._stage != "options" or media not in backend.MEDIA or media == self._media:
            return
        if self._note is None:
            self._media = media
            self.changed.emit()
            return
        text = self._note
        path = Path(self._temp.name) / ("note-" + media + ".pdf")
        def work(cancel):
            backend.checkpoint(cancel)
            count = backend.note_pdf(text, path, media, cancel)
            backend.checkpoint(cancel)
            return count
        def ready(count):
            self._source, self._pages, self._media = path, count, media
        self._submit(work, ready)

    @Slot(int, str, int, int, bool, bool, bool)
    def printDocument(self, copies, color, first, last, fit, duplex, reverse):
        if self.busy or not self._source or self._stage != "options":
            return
        row = dict(self.printer)
        try:
            if not row.get("verified"):
                raise backend.PrintError("Спочатку виберіть доступний принтер")
            if self._media not in row["media"]:
                raise backend.PrintError("Принтер не підтвердив цей розмір паперу")
            if color == "color" and not row["color"] or color == "monochrome" and not row["mono"]:
                raise backend.PrintError("Режим кольору не підтверджено")
            options = backend.Options(row["queue"], copies, color, self._media, first, last,
                                      fit, duplex, reverse)
            options.validate(self._pages)
        except backend.PrintError as error:
            self._message = str(error)
            self.changed.emit()
            return
        self._options = options
        self._pass = 1 if duplex else 0
        self._submit_print(row, self._pass)

    def _submit_print(self, row, pass_no):
        source, options, pages = self._source, self._options, self._pages
        def work(cancel):
            # Re-discover rather than using a stale selection or old IP.
            current = next((r for r in backend.discover_printers(cancel)
                            if r["queue"] == row["queue"] and r["uri"] == row["uri"]
                            and r["name"] == row["name"] and r["verified"]), None)
            if not current:
                raise backend.PrintError("Принтер змінився або недоступний; оновіть список")
            if options.media not in current["media"] or (
                    options.color == "color" and not current["color"]) or (
                    options.color == "monochrome" and not current["mono"]):
                raise backend.PrintError("Можливості принтера змінилися")
            try:
                return backend.submit(source, options, pages, pass_no, cancel), ""
            except backend.PrintError as error:
                # lp may already have handed off the document; never repeat
                # automatically or expose a second-pass retry on this dialog.
                return "", str(error)
        def ready(result):
            job, error = result
            if error:
                self._stage, self._message = "done", error
            else:
                self._job, self._stage = job, "queued"
                self._message = "Завдання прийнято CUPS"
        self._submit(work, ready)

    @Slot()
    def refreshJob(self):
        if self.busy or self._stage != "queued" or not self._job:
            return
        job = self._job
        def ready(state):
            self._message = {
                "pending": "У черзі", "held": "Призупинено", "processing": "Друкується",
                "stopped": "Зупинено", "completed": "CUPS завершив завдання",
                "aborted": "Друк перервано", "canceled": "Скасовано",
                "unknown": "Стан завдання не підтверджено"
            }.get(state, "Стан завдання не підтверджено")
            if state == "completed":
                self._stage = "reload" if self._pass == 1 else "done"
            elif state in ("aborted", "canceled"):
                self._stage = "done"
        self._submit(lambda cancel: backend.job_state(job, cancel), ready)

    @Property(str, notify=changed)
    def reloadHint(self):
        if self._options is None or self._stage != "reload":
            return ""
        odd, even = backend.page_sets(self._options)
        hint = "Дочекайтеся виходу всіх аркушів. Покладіть стос так, щоб друк ішов на чистий бік. "
        if len(odd) > len(even):
            hint += f"Відкладіть аркуш зі сторінкою {odd[-1]}: він має лишитися однобічним. "
        hint += ("Парні сторінки друкуються у зворотному порядку. " if self._options.reverse_even
                 else "Парні сторінки друкуються у прямому порядку. ")
        return hint + "Перед першим використанням перевірте напрямок подавання на одному аркуші."

    @Slot(bool)
    def printBack(self, confirmed):
        if not confirmed or self.busy or self._stage != "reload":
            return
        self._pass = 2
        self._submit_print(dict(self.printer), 2)

    @Slot()
    def cancelPrint(self):
        if self.busy:
            self.abort()
            return
        if self._stage == "queued" and self._job:
            job = self._job
            def ready(_):
                self._stage, self._message = "queued", "Запит скасування прийнято; перевірте стан"
                self._pass = 0
            self._submit(lambda cancel: backend.cancel_job(job, cancel), ready)
        else:
            self._stage, self._message = "done", "Другий етап не надіслано" if self._stage == "reload" else "Скасовано"
            self.changed.emit()

    @Slot()
    def leaveQueued(self):
        # Explicit user choice: the known CUPS job remains in the queue.
        if not self.busy and self._stage == "queued":
            self._reset()
            self.changed.emit()

    @Slot(result=bool)
    def dismiss(self):
        if self.busy or self._stage in ("queued", "reload"):
            return False
        self._reset()
        self._message = ""
        self.changed.emit()
        return True

    def stop(self):
        Worker.stop(self)
        self._reset()


class ScanModel(QObject, Worker):
    changed = Signal()
    _done = Signal(object)
    folderRequested = Signal(str)
    def __init__(self, parent, home):
        QObject.__init__(self, parent)
        self._init_worker()
        self.store = FileStore(home)
        self._cache = None
        self._temp = None
        self._pages = []
        self._result = ""
        self._active = False
        self._discard_pending = False

    @Property(bool, notify=changed)
    def busy(self): return self._future is not None

    @Property(str, notify=changed)
    def message(self): return self._message

    @Slot()
    def abort(self):
        self._abort_work()

    @Property("QVariantList", notify=changed)
    def scanners(self): return self._cache or []

    @Property(int, notify=changed)
    def count(self): return len(self._pages)

    @Property(QUrl, notify=changed)
    def preview(self): return QUrl.fromLocalFile(str(self._pages[-1])) if self._pages else QUrl()

    @Property(str, notify=changed)
    def result(self): return self._result

    def activate(self):
        self._active = True
        if self._discard_pending:
            self.changed.emit()
            return
        if self._cache is None:
            self.discover()
        self.changed.emit()

    def deactivate(self):
        self._active = False
        self._discard_pending = self.busy
        self.abort()
        # Running worker owns its workspace until finished. Do not remove
        # files beneath scanimage or img2pdf. Its completion cleans up.
        if not self.busy:
            self._clear()
        self.changed.emit()

    def _clear(self):
        self._pages = []
        self._result = ""
        if self._temp is not None:
            self._temp.cleanup()
            self._temp = None

    @Slot(object)
    def _finish(self, future):
        self._finish_work(future)
        if self._discard_pending or not self._active:
            self._discard_pending = False
            self._clear()
            if self._active:
                self.activate()
            self.changed.emit()

    @Slot()
    def discover(self):
        if not self._active or self.busy:
            return
        def ready(rows):
            self._cache = rows
            self._message = "" if rows else "Canon не знайдено"
        self._submit(backend.discover_scanners, ready)

    @Slot(int, int, str)
    def scan(self, index, dpi, mode):
        if not self._active or self.busy or not 0 <= index < len(self.scanners):
            return
        if len(self._pages) >= backend.MAX_PAGES or sum(p.stat().st_size for p in self._pages) >= backend.MAX_SCAN_TOTAL:
            self._message = "Досягнуто межі сканів"
            self.changed.emit()
            return
        if self._temp is None:
            try:
                self._temp = backend.workspace(self.store.home, "sklo-scan-")
            except (OSError, ValueError):
                self._message = "Не вдалося створити приватну теку сканування"
                self.changed.emit()
                return
        path = Path(self._temp.name) / ("page-" + str(len(self._pages) + 1) + ".jpg")
        device = self.scanners[index]["device"]
        current_bytes = sum(p.stat().st_size for p in self._pages)
        def work(cancel):
            backend.scan_page(device, dpi, mode, path, cancel)
            if current_bytes + path.stat().st_size > backend.MAX_SCAN_TOTAL:
                path.unlink(missing_ok=True)
                raise backend.PrintError("Досягнуто межі сканів")
            return path
        def ready(path):
            self._pages.append(path)
            self._result = ""
            self._message = "Сторінку отримано"
        self._submit(work, ready)

    @Slot()
    def removeLast(self):
        if not self.busy and self._pages:
            self._pages.pop().unlink(missing_ok=True)
            self._result = ""
            self.changed.emit()

    @Slot(str)
    def save(self, fmt):
        if not self._active or self.busy or not self._pages:
            return
        paths, workspace = tuple(self._pages), Path(self._temp.name)
        def ready(result):
            self._result = result
            self._message = "Збережено"
        self._submit(lambda cancel: backend.save_scans(self.store, paths, fmt, workspace, cancel), ready)

    @Slot()
    def openResult(self):
        if not self.busy and self._result:
            self.folderRequested.emit(str(Path(self._result).parent))

    def stop(self):
        Worker.stop(self)
        self._clear()
