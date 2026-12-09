# SPDX-License-Identifier: GPL-2.0-or-later
"""Small Qt bridge; only the worker touches disk or the network."""
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt
from builtin_programs import ProgramError
from converter import CATEGORIES, CURRENCY, DEFAULTS, UNITS, RateService, convert, currency_rows, kyiv_date


class ConverterModel(QObject):
    changed = Signal()
    _done = Signal(object)

    def __init__(self, parent=None, *, home, service=None):
        super().__init__(parent)
        self.service = service if service is not None else RateService(home)
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='nbu-rates')
        self._done.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        self.job = None
        self.stopped = False
        self._category = CATEGORIES[0]
        self._source, self._target = DEFAULTS[self._category]
        self._amount = '1'
        self._rates = {}
        self._status = 'Курси НБУ ще не отримано'
        self._result = self._error = ''
        self.recompute()

    @Property('QVariantList', constant=True)
    def categories(self):
        return [{'key': key, 'label': key} for key in CATEGORIES]

    @Property('QVariantList', notify=changed)
    def units(self):
        if self._category == CURRENCY:
            return currency_rows(self._rates)
        return [{'key': key, 'label': key} for key, _ in UNITS[self._category]]

    @Property(str, notify=changed)
    def category(self): return self._category

    @Property(str, notify=changed)
    def source(self): return self._source

    @Property(str, notify=changed)
    def target(self): return self._target

    @Property(str, notify=changed)
    def amount(self): return self._amount

    @Property(str, notify=changed)
    def result(self): return self._result

    @Property(str, notify=changed)
    def error(self): return self._error

    @Property(str, notify=changed)
    def rateStatus(self): return self._status

    @Property(bool, notify=changed)
    def busy(self): return self.job is not None

    @Slot(str)
    def setCategory(self, value):
        if value in CATEGORIES and value != self._category:
            self._category = value
            self._source, self._target = DEFAULTS[value]
            self.recompute()

    @Slot(str, str)
    def setUnit(self, which, key):
        if which in ('source', 'target') and key in {row['key'] for row in self.units}:
            setattr(self, '_' + which, key)
            self.recompute()

    @Slot(str)
    def setAmount(self, text):
        if text != self._amount:
            self._amount = text[:96]
            self.recompute()

    @Slot()
    def swap(self):
        self._source, self._target = self._target, self._source
        self.recompute()

    def recompute(self):
        self._result = self._error = ''
        if self._amount.strip():
            try:
                self._result = convert(self._amount, self._category, self._source, self._target, self._rates)
            except ProgramError as error:
                self._error = str(error)
        self.changed.emit()

    @Slot()
    def refresh(self):
        if self.stopped or self.job is not None:
            return
        self._status = 'Перевіряємо курси НБУ…' + (' · ' + self._status if self._rates else '')
        self.job = self.worker.submit(self.service.refresh)
        self.changed.emit()
        self.job.add_done_callback(self._deliver)

    def _deliver(self, future):
        try:
            self._done.emit(future)
        except RuntimeError:
            # QObject may have been destroyed during bounded network work.
            pass

    @Slot(object)
    def _complete(self, future):
        if self.stopped or future is not self.job:
            return
        self.job = None
        try:
            record, warning = future.result()
            self._rates = record['rates']
            day = record['date']
            today = kyiv_date(self.service.clock()).isoformat()
            if self._rates:
                self._status = ('Збережений курс НБУ · ' if record['failed'] or day != today else 'Курс НБУ · ') + day
            else:
                self._status = 'Курси НБУ недоступні'
            if record['failed']:
                self._status += ' · не вдалося оновити'
            if warning:
                self._status += ' · ' + warning
        except Exception:
            self._status = 'Не вдалося перевірити курси НБУ' + (' · ' + self._status if self._rates else '')
        self.recompute()

    def stop(self):
        self.stopped = True
        self.worker.shutdown(wait=False, cancel_futures=True)
