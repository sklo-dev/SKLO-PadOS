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
            self._message = self._cancel_message()
        except backend.PrintError as error:
            self._message = str(error)
        except Exception:
            # File names and private command output must not enter the journal.
            self._message = "Операцію не завершено. Перевірте файл або пристрій"
        self.changed.emit()

    def _cancel_message(self):
        return "Скасовано"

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
        self._preview = None
        self._title = ""
        self._image = False
        self._pages = 0
        self._media = "A4"
        self._job = ""
        self._stage = ""
        self._options = None
        self._pass = 0
        self._closing = False
        self._route = None
        self._cancel_intent = False
        self._operation = ""
        self._auto_poll = True
        self._cancel_warning = ""
        self._job_message = ""
        self._cancel_sent = False
        self._finishing_operation = ""

    @Property(bool, notify=changed)
    def busy(self): return self._future is not None

    @Property(str, notify=changed)
    def message(self): return self._message

    @Property(str, notify=changed)
    def jobMessage(self):
        return ". ".join(filter(None, (self._job_message, self._cancel_warning)))

    def _cancel_message(self):
        if self._finishing_operation == "poll":
            if self._cancel_intent:
                return "Перевірку стану припинено. Підтвердження скасування не отримано"
            return "Перевірку стану припинено. Друк не скасовано"
        if self._finishing_operation == "submit":
            return "Надсилання припинено. Перевірте чергу CUPS перед повтором"
        return super()._cancel_message()

    @Slot()
    def abort(self):
        if self._operation == "poll":
            self._auto_poll = False
        if self._operation != "cancel":
            self._abort_work()
            self.changed.emit()

    @Property(bool, notify=changed)
    def autoPoll(self): return self._auto_poll

    @Property(bool, notify=changed)
    def cancelRequested(self): return self._cancel_intent

    @Property(bool, notify=changed)
    def polling(self): return self._operation == "poll" and self.busy

    @Property(bool, notify=changed)
    def cancelling(self): return self._operation == "cancel" or self._cancel_intent and not self._cancel_sent

    @Slot(object)
    def _finish(self, future):
        if self._future is not future or self._stopped:
            return
        operation = self._operation
        self._operation = ""
        self._finishing_operation = operation
        self._finish_work(future)
        self._finishing_operation = ""
        if operation == "poll" and not self._auto_poll and not self._cancel_intent:
            self._message = "Перевірку стану припинено. Друк не скасовано"
            self.changed.emit()
        if operation == "poll" and self._cancel_intent and not self._cancel_sent:
            self._send_cancel()
        elif operation == "cancel" and not self._cancel_sent:
            self._cancel_sent = True
            self._cancel_warning = "Результат скасування невідомий"
            self.changed.emit()
        elif operation == "poll" and self._cancel_intent and self._message and self._auto_poll:
            self._cancel_warning = "Результат скасування невідомий"
            self.changed.emit()
        elif operation == "submit" and self._stage == "submitting":
            self._stage = "done"
            self.changed.emit()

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
    def title(self): return self._title

    @Property(QUrl, notify=changed)
    def preview(self): return QUrl.fromLocalFile(str(self._preview)) if self._preview else QUrl()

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
        self._source = self._note = self._preview = None
        self._title = ""
        self._rows, self._index, self._pages = [], -1, 0
        self._stage, self._job, self._options = "", "", None
        self._pass, self._closing = 0, False
        self._route, self._cancel_intent, self._operation = None, False, ""
        self._auto_poll, self._cancel_warning = True, ""
        self._job_message, self._cancel_sent = "", False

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
        self._source, self._pages, self._image, self._preview = value
        self.refresh()

    def _prepare(self, work):
        def with_preview(cancel):
            value = work(cancel)
            return (*value, backend.page_preview(value[0], cancel))
        self._submit(with_preview, self._prepared)

    @Slot(str)
    def beginNote(self, text):
        if not self._begin():
            return
        self._note = text
        self._title = next((line.strip() for line in text[:4096].splitlines() if line.strip()), "Нотатка")[:80]
        path = Path(self._temp.name) / "note.pdf"
        def work(cancel):
            backend.checkpoint(cancel)
            count = backend.note_pdf(text, path, "A4", cancel)
            backend.checkpoint(cancel)
            return path, count, False
        self._prepare(work)

    def begin_file(self, store, folder, row):
        if not self._begin():
            return
        suffix = Path(row["name"]).suffix.lower()
        path = Path(self._temp.name) / ("document" + (suffix if suffix in (".pdf", ".jpg", ".jpeg", ".png") else ".bin"))
        def work(cancel):
            suffix = backend.copy_source(store, folder, row, path, cancel)
            return path, backend.pdf_pages(path, cancel) if suffix == ".pdf" else 1, suffix != ".pdf"
        self._title = row["name"]
        self._prepare(work)

    def begin_scan(self, paths):
        if not paths or not self._begin():
            return
        self._title = "Скановані сторінки"
        folder = Path(self._temp.name)
        def work(cancel):
            path, count = backend.scan_pdf(paths, folder, cancel)
            return path, count, False
        self._prepare(work)

    @Slot()
    def refresh(self):
        if self._stage != "options" or self.busy or not self._source:
            return
        previous = self.printer.get("queue")
        def work(cancel):
            warnings = []
            return backend.discover_printers(cancel, warnings=warnings), warnings
        def ready(result):
            rows, warnings = result
            self._rows = rows
            self._index = next((i for i, row in enumerate(rows) if row["queue"] == previous),
                               next((i for i, row in enumerate(rows) if row["verified"]), -1))
            self._message = ". ".join(warnings) if warnings else "" if rows else "Домашніх принтерів не знайдено"
        self._submit(work, ready)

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
        import uuid
        path = Path(self._temp.name) / ("note-" + media + "-" + uuid.uuid4().hex + ".pdf")
        def work(cancel):
            backend.checkpoint(cancel)
            count = backend.note_pdf(text, path, media, cancel)
            backend.checkpoint(cancel)
            return count, backend.page_preview(path, cancel)
        def ready(value):
            old, picture = self._source, self._preview
            self._source, self._media = path, media
            self._pages, self._preview = value
            if picture is not None and picture != old:
                picture.unlink(missing_ok=True)
            if old is not None and old != path:
                old.unlink(missing_ok=True)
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
        self._route = row
        self._cancel_intent = self._cancel_sent = False
        self._cancel_warning = ""
        self._pass = 1 if duplex else 0
        self._submit_print(row, self._pass)

    def _submit_print(self, row, pass_no):
        source, options, pages = self._source, self._options, self._pages
        self._job, self._stage, self._operation = "", "submitting", "submit"
        self._job_message = self._cancel_warning = ""
        def work(cancel):
            # Re-discover rather than using a stale selection or old IP.
            current = next((r for r in backend.discover_printers(cancel)
                            if r["queue"] == row["queue"] and r["uri"] == row["uri"]
                            and r["queue_uri"] == row["queue_uri"]
                            and r["name"] == row["name"] and r["verified"]), None)
            if not current:
                return "", "Принтер змінився або недоступний; оновіть список"
            if options.media not in current["media"] or (
                    options.color == "color" and not current["color"]) or (
                    options.color == "monochrome" and not current["mono"]):
                return "", "Можливості принтера змінилися"
            try:
                return backend.submit(source, options, pages, pass_no, cancel, expected_uri=row["queue_uri"]), ""
            except backend.Cancelled:
                raise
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
                self._job_message = "Завдання прийнято CUPS"
        def guarded(cancel):
            try:
                return work(cancel)
            except backend.Cancelled:
                raise
            except backend.PrintError as error:
                return "", str(error)
        self._submit(guarded, ready)

    @Slot()
    def refreshJob(self):
        if self.busy or self.cancelling or self._stage != "queued" or not self._job:
            return
        job = self._job
        self._operation = "poll"
        self._auto_poll = True
        def ready(state):
            self._job_message = {
                "pending": "У черзі", "held": "Призупинено", "processing": "Друкується",
                "stopped": "Зупинено", "completed": "CUPS завершив завдання",
                "aborted": "Друк перервано", "canceled": "Скасовано",
                "completed-errors": "CUPS завершив із помилками або попередженнями; перевірте аркуші",
                "unknown": "Стан завдання не підтверджено"
            }.get(state, "Стан завдання не підтверджено")
            if self._cancel_intent and not self._cancel_sent:
                return
            if self._cancel_intent:
                if state == "canceled":
                    self._cancel_warning = ""
                elif state in ("completed", "completed-errors"):
                    self._cancel_warning = "Друк завершився попри скасування"
                elif state in ("unknown", "aborted"):
                    self._cancel_warning = "Результат скасування невідомий"
            if state == "completed":
                self._stage = "reload" if self._pass == 1 and not self._cancel_intent else "done"
            elif state in ("aborted", "canceled", "completed-errors"):
                self._stage = "done"
            if self._stage == "done":
                self._cancel_intent = False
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
        self._submit_print(dict(self._route), 2)

    @Slot()
    def cancelPrint(self):
        if self.cancelling or self._cancel_intent:
            return
        if self._stage == "queued" and self._job:
            self._cancel_intent = True
            self._cancel_sent = False
            self._pass = 0  # irrevocable: never offer the back pass
            if self.busy:
                self._abort_work()
                self.changed.emit()
            else:
                self._send_cancel()
        elif self._stage == "reload":
            self._pass = 0
            self._stage, self._message = "done", "Другий етап не надіслано"
            self.changed.emit()
        elif self.busy:
            self.abort()
        else:
            self._stage, self._message = "done", "Скасовано"
            self.changed.emit()

    def _send_cancel(self):
        job = self._job
        self._operation = "cancel"
        self._auto_poll = True
        def work(cancel):
            try:
                backend.cancel_job(job, cancel)
                return True
            except backend.PrintError:
                return False
        def ready(ok):
            self._cancel_sent = True
            self._stage = "queued"
            self._cancel_warning = ("Скасування прийнято, чекаю підтвердження" if ok
                                    else "Результат скасування невідомий")
        self._submit(work, ready)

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
    exitReady = Signal(bool)
    printRequested = Signal(object)
    def __init__(self, parent, home):
        QObject.__init__(self, parent)
        self._init_worker()
        self.store = FileStore(home)
        self._cache = None
        self._temp = None
        self._pages = []
        self._info = {}
        self._serial = 0
        self._activity = ""
        self._result = ""
        self._active = False
        self._close_pending = False
        self._dirty = False
        self._unconfirmed = None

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

    @Property("QVariantList", notify=changed)
    def pages(self):
        # The query changes after a turn, so the picture is read again.
        return [dict(self._info[p], url=QUrl.fromLocalFile(str(p)).toString() + "?r=" + str(self._info[p]["turns"]))
                for p in self._pages]

    @Property(str, notify=changed)
    def activity(self): return self._activity if self.busy else ""

    @Property(str, notify=changed)
    def result(self): return self._result

    @Property(bool, notify=changed)
    def unsaved(self): return self._dirty or self._unconfirmed is not None

    @Property(bool, notify=changed)
    def unconfirmed(self): return self._unconfirmed is not None

    @Property(bool, notify=changed)
    def closePending(self): return self._close_pending

    def activate(self):
        self._active = True
        if self._cache is None and not self.busy:
            self.discover()
        self.changed.emit()

    def prepare_close(self):
        if not self.busy and not self.unsaved:
            return True
        self._close_pending = True
        self.changed.emit()
        return False

    @Slot()
    def returnToScan(self):
        self._close_pending = False
        self.changed.emit()
        self.exitReady.emit(False)

    @Slot()
    def discardAndClose(self):
        if not self._close_pending or self.busy:
            return
        self._close_pending = False
        self._clear()
        self.changed.emit()
        self.exitReady.emit(True)

    @Slot(str)
    def saveAndClose(self, fmt):
        if self._close_pending and not self.busy:
            if self.unsaved:
                self.save(fmt)
            else:
                self._close_pending = False
                self.exitReady.emit(True)

    def deactivate(self):
        self._active = False
        # Defensive: a bypass of prepare_close cannot destroy the workset.
        if not self.busy and not self.unsaved:
            self._clear()
        self._close_pending = False
        self.changed.emit()

    def _clear(self):
        self._pages = []
        self._info = {}
        self._result = ""
        self._dirty = False
        self._unconfirmed = None
        if self._temp is not None:
            self._temp.cleanup()
            self._temp = None

    @Slot(object)
    def _finish(self, future):
        if self._future is not future or self._stopped:
            return
        self._finish_work(future)
        if self._close_pending and not self.unsaved and not self.busy:
            self._close_pending = False
            self.changed.emit()
            self.exitReady.emit(True)
        elif not self._active and not self.unsaved:
            self._clear()
        self.changed.emit()

    @Slot()
    def discover(self):
        if not self._active or self.busy:
            return
        def ready(rows):
            self._cache = rows
            self._message = "" if rows else "Canon не знайдено"
        self._activity = "discover"
        self._submit(backend.discover_scanners, ready)

    @Slot(int, int, str)
    def scan(self, index, dpi, mode):
        if not self._active or self.busy or self.unconfirmed or not 0 <= index < len(self.scanners):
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
        self._serial += 1
        path = Path(self._temp.name) / ("page-" + str(self._serial) + ".jpg")
        device = self.scanners[index]["device"]
        current_bytes = sum(p.stat().st_size for p in self._pages)
        def work(cancel):
            backend.scan_page(device, dpi, mode, path, cancel)
            if current_bytes + path.stat().st_size > backend.MAX_SCAN_TOTAL:
                path.unlink(missing_ok=True)
                raise backend.PrintError("Досягнуто межі сканів")
            return path
        def ready(path):
            self._info[path] = dict(dpi=dpi, mode=mode, turns=0)
            self._pages.append(path)
            self._dirty = True
            self._result = ""
            self._message = "Сторінку отримано"
        self._activity = "scan"
        self._submit(work, ready)

    @Slot()
    def removeLast(self):
        self.removePage(len(self._pages) - 1)

    @Slot(int)
    def removePage(self, index):
        if not self.busy and not self.unconfirmed and 0 <= index < len(self._pages):
            path = self._pages.pop(index)
            self._info.pop(path, None)
            path.unlink(missing_ok=True)
            self._dirty = bool(self._pages)
            self._result = ""
            self.changed.emit()

    @Slot(int)
    def rotatePage(self, index):
        if not self._active or self.busy or self.unconfirmed or not 0 <= index < len(self._pages):
            return
        path = self._pages[index]
        def ready(_):
            self._info[path]["turns"] += 1
            self._dirty = True
            self._result = ""
            self._message = "Сторінку повернуто"
        self._activity = "rotate"
        self._submit(lambda cancel: backend.rotate_jpeg(path, cancel), ready)

    @Slot()
    def printScan(self):
        if self._active and not self.busy and not self._close_pending and self._pages:
            self.printRequested.emit(tuple(self._pages))

    @Slot(str)
    def save(self, fmt):
        if not self._active or self.busy or not self._pages or not self.unsaved:
            return
        def ready(result):
            self._result = str(result)
            if isinstance(result, backend.UnconfirmedSave):
                self._unconfirmed = result
                self._message = "Збережено, але не підтверджено — перевірте теку Скани"
            else:
                self._unconfirmed = None
                self._dirty = False
                self._message = "Збережено"
        self._activity = "save"
        if self._unconfirmed is not None:
            result = self._unconfirmed
            self._submit(lambda cancel: backend.confirm_save(self.store, result, cancel), ready)
            return
        paths, workspace = tuple(self._pages), Path(self._temp.name)
        self._submit(lambda cancel: backend.save_scans(self.store, paths, fmt, workspace, cancel), ready)

    @Slot(str)
    def saveNew(self, fmt):
        # Explicit recovery only. Never remove the first publication or
        # discard the working pages, even if the new save fails.
        if not self._active or self.busy or not self._pages or not self.unconfirmed:
            return
        self._unconfirmed = None
        self._result = ""
        self._dirty = True
        self.save(fmt)

    @Slot()
    def openResult(self):
        if not self.busy and not self.unsaved and not self._close_pending and self._result:
            self.folderRequested.emit(str(Path(self._result).parent))

    def stop(self):
        Worker.stop(self)
        self._clear()
