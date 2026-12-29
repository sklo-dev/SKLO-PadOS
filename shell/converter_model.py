# SPDX-License-Identifier: GPL-2.0-or-later
"""One serial worker; only it reads locale, cache or network."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from pathlib import Path
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt
from builtin_programs import ProgramError
from converter import CATEGORIES, CURRENCY, DEFAULTS, UNITS, RateService, convert, currency_rows, pair_status, short, NAMES

TEMPERATURE_LINES = {('°C', '°F'): '°F = °C × 9/5 + 32', ('°F', '°C'): '°C = (°F − 32) × 5/9',
                     ('°C', 'K'): 'K = °C + 273.15', ('K', '°C'): '°C = K − 273.15',
                     ('°F', 'K'): 'K = (°F − 32) × 5/9 + 273.15', ('K', '°F'): '°F = (K − 273.15) × 9/5 + 32'}


class ConverterModel(QObject):
    changed = Signal()
    unitsChanged = Signal()
    _done = Signal(object)
    _snapshot = Signal(object, object)

    def __init__(self, parent=None, *, home, service=None):
        super().__init__(parent)
        self.service = service if service is not None else RateService(home)
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='currency-rates')
        self._done.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        self._snapshot.connect(self._received, Qt.ConnectionType.QueuedConnection)
        self.job = None
        self._cancel = None
        self._watcher = None
        self._zone_pending = False
        self.active = self.stopped = False
        self._category = CATEGORIES[0]
        self._source, self._target = DEFAULTS[self._category]
        self._amount = '1'
        self._rates = {}
        self._location = ('', 'EUR', 'країну ще не визначено')
        self._last_target = 'UAH'
        self._warning = ''
        self._status = 'Курси ще не отримано'
        self._result = self._error = ''
        self.recompute()

    @Property('QVariantList', constant=True)
    def categories(self):
        return [{'key': key, 'label': key} for key in CATEGORIES]

    @Property('QVariantList', notify=unitsChanged)
    def units(self):
        if self._category == CURRENCY:
            rows = dict(self._rates)
            primary = self._location[1]
            # Keep the actual local currency selectable, but never invent a rate.
            if primary not in rows:
                rows[primary] = {'name': NAMES.get(primary,primary)}
            return currency_rows(rows,primary)
        return [{'key': key, 'label': key} for key, _ in UNITS[self._category]]

    @Property(str, notify=changed)
    def primaryCurrency(self): return 'Основна валюта: '+self._location[1]+' ('+self._location[2]+')'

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

    @Property(str, notify=changed)
    def rateWarning(self): return self._warning

    @Property(bool, notify=changed)
    def busy(self): return self.job is not None

    def _short(self, amount, source, target):
        try:
            return short(convert(amount, self._category, source, target, self._rates))
        except ProgramError:
            return ''

    @Property(str, notify=changed)
    def rateLine(self):
        source, target = self._source, self._target
        if self._category == 'Температура':
            return TEMPERATURE_LINES.get((source, target), '')
        value = self._short('1', source, target)
        return '1 ' + source + ' = ' + value + ' ' + target if value else ''

    @Property('QVariantList', notify=changed)
    def equivalents(self):
        """До трьох інших одиниць категорії для того самого значення."""
        if not self._amount.strip():
            return []
        rows = []
        for unit in self.units:
            key = unit['key']
            if key in (self._source, self._target):
                continue
            value = self._short(self._amount, self._source, key)
            if value:
                rows.append({'key': key, 'value': value})
                if len(rows) == 3:
                    break
        return rows

    @Slot(result=bool)
    def copyResult(self):
        if self._result:
            from PySide6.QtGui import QGuiApplication
            QGuiApplication.clipboard().setText(self._result)
        return bool(self._result)

    def _default_currency_pair(self):
        self._source = self._location[1]
        self._target = self._last_target
        if self._target == self._source:
            self._target = 'EUR' if self._source != 'EUR' else 'USD'

    @Slot(str)
    def setCategory(self, value):
        if value in CATEGORIES and value != self._category:
            self._category = value
            if value == CURRENCY:
                self._default_currency_pair()
            else:
                self._source, self._target = DEFAULTS[value]
            self.unitsChanged.emit()
            self.recompute()
            # A user can leave a converter open for days; entering currencies
            # is another foreground event, not a periodic background timer.
            if value == CURRENCY:
                self.refresh()

    @Slot(str, str)
    def setUnit(self, which, key):
        if which in ('source', 'target') and key in {row['key'] for row in self.units}:
            setattr(self, '_' + which, key)
            if self._category == CURRENCY and which == 'target':
                self._last_target = key
            self.recompute()

    @Slot(str)
    def setAmount(self, text):
        if text != self._amount:
            self._amount = text[:96]
            self.recompute()

    @Slot()
    def swap(self):
        self._source, self._target = self._target, self._source
        if self._category == CURRENCY:
            self._last_target = self._target
        self.recompute()

    def recompute(self):
        self._result = self._error = ''
        if self._amount.strip():
            try:
                self._result = convert(self._amount, self._category, self._source, self._target, self._rates)
            except ProgramError as error:
                self._error = str(error)
        if self._category == CURRENCY:
            self._status = pair_status(self._rates,self._source,self._target,self.service.clock())
            if self.busy:
                self._status += ' · Перевіряємо…'
        self.changed.emit()

    def clear_rates(self):
        # GUI thread, while ProgramsModel holds the storage lock (converter idle and closed).
        self.service.record = None
        self._rates = {}
        self.recompute()

    @Slot()
    def activate(self):
        if self.stopped or self.active:
            return
        self.active = True
        self._watch_zone()
        if self._category == CURRENCY:
            self._default_currency_pair()
        self.recompute()
        self.refresh()

    @Slot()
    def deactivate(self):
        self.active = False
        self._zone_pending = False
        if self._watcher is not None:
            paths = self._watcher.files()+self._watcher.directories()
            if paths:
                self._watcher.removePaths(paths)
        if self._cancel is not None:
            self._cancel.set()

    def _watch_zone(self):
        # Inotify via Qt, no periodic check. /etc catches atomic replacement
        # of localtime; file watches catch in-place edits. Only while visible.
        try:
            from PySide6.QtCore import QFileSystemWatcher
        except ImportError:
            return  # fake Qt tests, or unavailable watcher
        if self._watcher is None:
            self._watcher = QFileSystemWatcher(self)
            self._watcher.directoryChanged.connect(self._zone_changed)
            self._watcher.fileChanged.connect(self._zone_changed)
        watched = self._watcher.files()+self._watcher.directories()
        paths = [p for p in ('/etc','/etc/localtime','/etc/timezone') if p not in watched and Path(p).exists()]
        if paths:
            self._watcher.addPaths(paths)

    @Slot(str)
    def _zone_changed(self, path):
        if not self.active or self.stopped:
            return
        self._watch_zone()
        if self.job is not None:
            self._zone_pending = True
        else:
            self._start(False, True)

    @Slot()
    def refresh(self): self._start(False)

    @Slot()
    def updateRates(self): self._start(True)

    def _start(self, force, zone_change_only=False):
        if self.stopped or not self.active or self.job is not None:
            return
        token = self._cancel = Event()
        self.job = self.worker.submit(self.service.refresh, force, token,
                                      lambda data: self._publish(token, data), zone_change_only)
        self.recompute()
        self.job.add_done_callback(self._deliver)

    def _publish(self, token, data):
        try:
            self._snapshot.emit(token, data)
        except RuntimeError:
            pass

    @Slot(object, object)
    def _received(self, token, data):
        if not self.stopped and token is self._cancel and not token.is_set():
            self._apply(data)
            self.recompute()

    def _apply(self, data):
        location, rates, warning = data
        old_units = self.units
        changed_location = location[:2] != self._location[:2]
        self._location, self._rates, self._warning = location,rates,warning
        if changed_location and self._category == CURRENCY:
            self._default_currency_pair()
        if old_units != self.units:
            self.unitsChanged.emit()

    def _deliver(self, future):
        try:
            self._done.emit(future)
        except RuntimeError:
            pass

    @Slot(object)
    def _complete(self, future):
        if self.stopped or future is not self.job:
            return
        cancelled = self._cancel.is_set()
        self.job = self._cancel = None
        try:
            self._apply(future.result())
        except Exception:
            self._warning = 'Не вдалося перевірити курси'
        self.recompute()
        # Reopening while the old job is cancelling must not lose the new
        # foreground request. No pending queue while the tab is closed.
        pending, self._zone_pending = self._zone_pending, False
        if cancelled and self.active:
            self.refresh()
        elif pending and self.active:
            self._start(False, True)

    def stop(self):
        self.stopped = True
        self.deactivate()
        self.worker.shutdown(wait=False, cancel_futures=True)
