# SPDX-License-Identifier: GPL-2.0-or-later
"""047: a disposable game page model; timers run only in presented games."""
import time
import sys
from PySide6.QtCore import QObject, Property, Signal, Slot, QTimer
from games_logic import ENGINES, KINDS, SNAKE_W, SNAKE_H, MAX_SCORE
from games_store import GamesStore


class GamesModel(QObject):
    changed = Signal()

    def __init__(self, parent=None, *, home, screen_on=lambda: True, monotonic=time.monotonic):
        super().__init__(parent)
        self.store = GamesStore(home)
        self.records, self.games = self.store.load()
        self._warning = self.store.warning
        self._kind = ""
        self._presented = False
        self._screen = False
        self._screen_on = screen_on
        self._dirty = False
        self._closed = False
        self._save_failed = False
        self._discard = False
        self._clock = monotonic
        self._mine_stamp = None
        self._mine_fraction = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._step)

    @Property(str, notify=changed)
    def kind(self):
        return self._kind

    @Property(str, notify=changed)
    def warning(self):
        return self._warning

    @Property(bool, notify=changed)
    def saveFailed(self):
        return self._save_failed

    @Property("QVariantMap", notify=changed)
    def scores(self):
        return dict(self.records)

    @Property("QVariantMap", notify=changed)
    def board(self):
        g = self.games.get(self._kind)
        if self._kind == "merge":
            return {"cells":g.board[:],"score":g.score,"undo":g.previous is not None,
                    "ended":g.ended,"goal":max(g.board)>=2048}
        if self._kind == "mines":
            return {"cells":g.cells(),"level":g.level,"cols":g.width,"rows":g.height,
                    "flags":len(g.flags),"count":g.count,"status":g.status,"elapsed":g.elapsed}
        if self._kind == "cards":
            return {"tableau":[p[:] for p in g.tableau],"hidden":g.hidden[:],
                    "stock":len(g.stock),"waste":g.waste[-min(g.draw_count,len(g.waste)):],
                    "wasteCount":len(g.waste),"homes":[p[:] for p in g.homes],
                    "draw":g.draw_count,"won":g.won,"undo":g.previous is not None and not g.won,
                    "allOpen":g.all_open}
        if self._kind == "snake":
            return {"body":g.body[:],"food":-1 if g.food is None else g.food,
                    "cols":SNAKE_W,"rows":SNAKE_H,"score":g.score,"speed":g.speed,
                    "paused":g.paused,"ended":g.ended}
        return {}

    @Property(bool, notify=changed)
    def timerRunning(self):
        return self._timer.isActive()

    def _active(self):
        return self._presented and self._screen and not self._closed

    def _read_screen(self):
        try:
            return bool(self._screen_on())
        except (OSError, ValueError):
            return False

    def _accrue_mine(self):
        if self._mine_stamp is None:
            return False
        now = self._clock()
        g = self.games.get("mines")
        total = self._mine_fraction + max(0.0, now-self._mine_stamp)
        self._mine_stamp = now
        seconds = int(total)
        self._mine_fraction = total-seconds
        if seconds and g is not None and g.status == "playing":
            g.elapsed = min(MAX_SCORE,g.elapsed+seconds)
            self._dirty = True
            return True
        return False

    def _stop_mine_clock(self):
        self._accrue_mine()
        self._mine_stamp = None

    def _suspend(self):
        self._stop_mine_clock()
        self._timer.stop()
        g = self.games.get("snake")
        if g is not None:
            g.paused, g.pending = True, None
        self.save()

    def refresh_screen(self):
        if not self._presented or self._closed:
            return
        current = self._read_screen()
        if current == self._screen:
            return
        self._screen = current
        if not current:
            self._suspend()
        else:
            self._update_timer()
        self.changed.emit()

    @Slot(bool)
    def setPresented(self, value):
        if self._closed or value == self._presented:
            return
        self._presented = value
        self._screen = self._read_screen() if value else False
        if not self._active():
            self._suspend()
        else:
            self._update_timer()
        self.changed.emit()

    def save(self):
        if self._discard or not self._dirty:
            return True
        try:
            self.store.save(self.records, self.games)
        except (OSError, ValueError):
            self._warning = "Не вдалося зберегти ігри. Перевірте права і місце"
            self._save_failed = True
            return False
        self._dirty = False
        self._save_failed = False
        self._warning = ""
        return True

    def prepare_close(self):
        self._accrue_mine()
        saved = self.save()
        self.changed.emit()
        return saved

    @Slot()
    def discardUnsaved(self):
        # Explicit UI confirmation, never modifies the previous on-disk file.
        if self._save_failed:
            self._discard = True

    def close(self):
        self._presented = False
        self._closed = True
        self._suspend()
        if self._dirty and not self._discard:
            print("Ігри: не вдалося зберегти зміни перед завершенням", file=sys.stderr)

    def _update_timer(self):
        interval = 0
        if self._active():
            g = self.games.get(self._kind)
            if self._kind == "mines" and g.status == "playing":
                interval = 1000
                if self._mine_stamp is None:
                    self._mine_stamp = self._clock()
            elif self._kind == "snake" and not g.paused and not g.ended:
                interval = (250, 170, 105)[g.speed]
        if self._kind != "mines" or interval != 1000:
            self._stop_mine_clock()
        if interval:
            if not self._timer.isActive() or self._timer.interval() != interval:
                self._timer.start(interval)
        else:
            self._timer.stop()

    def _record(self):
        g = self.games[self._kind]
        if self._kind in ("merge","snake"):
            self.records[self._kind] = max(self.records[self._kind],g.score)
        elif self._kind == "mines" and g.status == "won":
            old = self.records["mines"][g.level]
            self.records["mines"][g.level] = g.elapsed if old is None else min(old,g.elapsed)
        elif self._kind == "cards" and g.won and not g.counted:
            self.records["cards"] = min(MAX_SCORE,self.records["cards"]+1)
            g.counted = True

    def _changed(self):
        self._dirty = True
        self._record()
        self._update_timer()
        self.changed.emit()

    def _step(self):
        if not self._active() or not self._read_screen():
            self._screen = False
            self._suspend()
            self.changed.emit()
            return
        g = self.games.get(self._kind)
        if self._kind == "mines" and g.status == "playing":
            if self._accrue_mine():
                self._changed()
        elif self._kind == "snake" and g.step():
            self._changed()
        else:
            self._update_timer()

    @Slot(str)
    def select(self, kind):
        if kind not in KINDS or not self._active() or self._kind:
            return
        if kind not in self.games:
            self.games[kind] = ENGINES[kind]()
        self._kind = kind
        self._changed()

    @Slot(result=bool)
    def back(self):
        if not self._kind:
            return False
        self._suspend()
        self._kind = ""
        self.changed.emit()
        return True

    @Slot(int)
    def restart(self, option):
        if not self._active() or not self._kind:
            return
        try:
            g = ENGINES[self._kind]() if self._kind == "merge" else ENGINES[self._kind](option)
        except ValueError:
            return
        if self._kind == "mines":
            self._mine_stamp = None
            self._mine_fraction = 0.0
        self.games[self._kind] = g
        self._changed()

    @Slot(str)
    def direction(self, direction):
        if not self._active():
            return
        if self._kind == "merge" and self.games["merge"].move(direction):
            self._changed()
        elif self._kind == "snake":
            self.games["snake"].turn(direction)

    @Slot()
    def undo(self):
        if self._active() and self._kind in ("merge","cards") and self.games[self._kind].undo():
            self._changed()

    @Slot(int,bool)
    def mine(self, index, flag):
        if self._active() and self._kind == "mines":
            g = self.games["mines"]
            elapsed_changed = self._accrue_mine()
            if (g.flag(index) if flag else g.reveal(index)) or elapsed_changed:
                self._changed()

    def _card_result(self, changed):
        if changed:
            g = self.games["cards"]
            before = g.previous
            if g.all_open and g.finish():
                g.previous = before
            self._changed()

    @Slot()
    def deal(self):
        if self._active() and self._kind == "cards":
            self._card_result(self.games["cards"].deal())

    @Slot(int,int,int)
    def cardMove(self, source, start, dest):
        if self._active() and self._kind == "cards":
            self._card_result(self.games["cards"].move(source,start,dest))

    @Slot(int,int)
    def cardHome(self, source, start):
        if self._active() and self._kind == "cards":
            self._card_result(self.games["cards"].home(source,start))

    @Slot()
    def finishCards(self):
        if self._active() and self._kind == "cards" and self.games["cards"].finish():
            self._changed()

    @Slot(int)
    def setSnakeSpeed(self, speed):
        if self._active() and self._kind == "snake" and 0 <= speed <= 2:
            self.games["snake"].speed = speed
            self._changed()

    @Slot()
    def pauseSnake(self):
        if self._active() and self._kind == "snake":
            g = self.games["snake"]
            if not g.ended:
                g.paused = not g.paused
                g.pending = None
                self._update_timer()
                self.changed.emit()
