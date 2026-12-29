# SPDX-License-Identifier: GPL-2.0-or-later
"""Етап 5а: чотири окремі ігри — вигляд, керування, збереження й міграція."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SHELL = Path(__file__).resolve().parents[1]

SCRIPT = r'''
import json, os, random, time
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtCore import QPointF, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from builtin_programs import TILES, GAME_APPS
from games_logic import Merge, Mines, Cards, Snake, empty_record
from games_store import GamesStore
from main import load_config, external_settings, HERE
from programs_model import ProgramsModel

app = QGuiApplication([])
def until(predicate, seconds=10):
    end = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < end, "deadline"
        QTest.qWait(10)

with TemporaryDirectory() as tmp:
    home = Path(tmp)
    # Збережене попередньою спільною програмою «Ігри»: той самий games.json.
    old = {"merge": Merge(random.Random(1)), "mines": Mines(1, random.Random(2)),
           "cards": Cards(3, random.Random(3)), "snake": Snake(2, random.Random(4))}
    old["merge"].board = [2, 2] + [0]*14
    old["merge"].score = 8
    old["mines"].reveal(0)
    old["cards"].deal()
    old["snake"].score = 0
    records = empty_record()
    records.update(merge=4096, mines=[11, 22, None], cards=7, snake=33)
    GamesStore(home).save(records, old)
    saved = {name: game.state() for name, game in old.items()}

    model = ProgramsModel(home=home, sound=False)
    view = QQuickView()
    view.resize(768, 1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    warnings = []
    view.engine().warnings.connect(lambda es: warnings.extend(e.toString() for e in es))
    live = {"clock": "12:34", "date": "Субота", "tone": "night",
            "battery": {"state": "battery", "percent": 84, "severity": "normal"},
            "wifi": {"state": "up", "arcs": 3}, "bluetooth": "on", "volume": 11}
    view.setInitialProperties(dict(settings=external_settings(load_config(HERE/"tests/legacy-shell.json")),
        live=live, screenName="apps", programTiles=list(TILES), asyncAssets=False, programModel=model))
    view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
    assert view.status() == QQuickView.Status.Ready, view.errors()
    view.show(); until(view.isExposed)
    root = view.rootObject()

    def items(item):
        yield item
        for child in item.childItems():
            yield from items(child)
    def named(name):
        return [i for i in items(root) if i.objectName() == name and i.isVisible()]
    def one(name):
        until(lambda: named(name)); return named(name)[0]
    def button(label):
        return next(i for i in items(root) if i.isVisible() and i.property("label") == label)
    def point(item, x=None, y=None):
        return item.mapToScene(QPointF(item.width()/2 if x is None else x,
                                       item.height()/2 if y is None else y)).toPoint()
    def click(item, x=None, y=None, hold=0):
        p = point(item, x, y)
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
        if hold:
            QTest.qWait(hold)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
        QTest.qWait(30)
    def tap(item):
        assert item.isEnabled() and item.width() >= 44 and item.height() >= 44, (
            item.objectName(), item.property("label"), item.width(), item.height())
        click(item)
    def shot(name):
        folder = os.environ.get("SKLO_SHOTS")
        if not folder:
            return
        for tone in ("night", "day"):
            root.setProperty("live", {**live, "tone": tone}); QTest.qWait(500)
            view.grabWindow().save(f"{folder}/{name}-{tone}.png")
        root.setProperty("live", live); QTest.qWait(400)
    def open_game(ident):
        until(lambda: root.property("screenName") == "apps" and not named("programPanel"))
        root.showProgram(ident)
        program = one("gamesProgram")
        until(lambda: model.games is not None and model.games.kind == GAME_APPS[ident])
        QTest.qWait(80)
        origin = program.mapToScene(QPointF())
        assert (origin.x(), origin.y(), program.width()) == (0, 30, 768), (origin, program.width())
        assert not any(i.isVisible() and i.property("label") == "‹ Назад" for i in items(root))
        assert not named("gamesTile")
        return program
    def leave():
        root.back()
        until(lambda: model.games is None and root.property("screenName") == "apps")
    def field():
        return one("gamesBoard")
    def stored():
        return json.loads((home/".config/sklo-shell/games.json").read_bytes())
    def share(program):
        # Поле видиме й займає свою частку: не стискається до смужки.
        board = one("gamesBoardScroll")
        assert board.width() >= 700, board.width()
        return board.height() / program.height()

    assert model.games is None

    # ---- Злиття -------------------------------------------------------
    program = open_game("sklo-merge")
    game = model.games.games["merge"]
    assert game.state() == saved["merge"] and model.games.resumed
    assert model.games.records == records
    assert one("gamesRecord").property("text") == "4096"
    assert one("gamesStatus").property("text") == "Збережена партія"
    assert .52 < share(program) < .66, share(program)
    f = field()
    assert f.property("logicalCells") == 16 and len(list(items(f))) <= 4
    assert f.property("cell") * 4 >= .95 * one("gamesBoardScroll").height()
    pad = one("gamesDpad-left")
    assert pad.width() >= 64 and point(pad).y() > 30 + program.height() * .66, (pad.width(), point(pad).y())
    # Хрестовина під правою рукою, кнопки гри — ліворуч від неї.
    def right_handed():
        cross = min(point(i, 0).x() for i in items(root) if i.isVisible() and i.objectName().startswith("gamesDpad-"))
        assert cross > 384, cross
        for label in ("Нова гра",):
            b = button(label)
            assert point(b, b.width()).x() <= cross, label
    right_handed()
    shot("merge-start")
    tap(pad)
    assert game.board[0] == 4 and game.score == 12, game.state()
    tap(button("Скасувати"))
    assert game.board == [2, 2] + [0]*14 and game.score == 8
    p, q = point(f, f.width()*.6, f.height()*.5), point(f, f.width()*.3, f.height()*.5)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    QTest.mouseMove(view, q, 30)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, q)
    QTest.qWait(50)
    assert game.score == 12
    game.board = [2,4,8,16, 32,64,128,256, 512,1024,2048,4, 2,4,0,0]
    model.games.changed.emit(); QTest.qWait(60)
    assert one("gamesResultTitle").property("text") == "Плитка 2048 зібрана!"
    shot("merge-goal")
    tap(button("Грати далі"))
    assert not named("gamesResult")
    shot("merge-middle")
    game.board = [2,4,8,16, 4,8,16,32, 2,4,8,16, 4,8,16,32]
    model.games.changed.emit(); QTest.qWait(60)
    assert one("gamesResultTitle").property("text") == "Ходів більше немає"
    shot("merge-end")
    game.board = [2, 4] + [0]*14
    model.games.changed.emit(); QTest.qWait(40)
    left = game.state()
    leave()
    assert stored()["games"]["merge"] == left
    # Партії й рекорди інших ігор не зачеплені.
    assert stored()["records"] == records
    for name in ("mines", "cards", "snake"):
        assert stored()["games"][name] == saved[name], name
    open_game("sklo-merge")
    assert model.games.games["merge"].state() == left
    tap(button("Нова гра"))
    assert model.games.games["merge"].score == left["score"]
    root.back(); QTest.qWait(60)
    assert root.property("screenName") == "program"  # «Назад» спершу закриває запит
    tap(button("Нова гра")); tap(button("Почати"))
    assert model.games.games["merge"].score == 0
    leave()

    # ---- Сапер --------------------------------------------------------
    program = open_game("sklo-mines")
    assert share(program) >= .88, share(program)
    assert not named("gamesDpad-left")
    game = model.games.games["mines"]
    assert game.state()["mines"] == saved["mines"]["mines"] and model.games.timerRunning
    shot("mines-resumed")
    tap(button("12×20")); tap(button("Почати"))
    game = model.games.games["mines"]
    f = field()
    assert f.property("logicalCells") == 240 and f.property("cell") >= 44, f.property("cell")
    assert len(list(items(f))) <= 4
    shot("mines-start")
    def cell(i):
        size = f.property("cell")
        return (f.property("gridLeft") + size*(i % game.width + .5),
                f.property("gridTop") + size*(i // game.width + .5))
    click(f, *cell(0), hold=650)
    assert game.flags == {0} and game.mines is None
    click(f, *cell(0), hold=650)
    assert not game.flags
    tap(button("Прапорець"))
    click(f, *cell(5))
    assert game.flags == {5} and game.mines is None, game.state()
    assert one("gamesFlags").property("text") == "1/40"
    click(f, *cell(5))
    assert not game.flags
    tap(button("Відкрити"))
    game.rng = random.Random(7)
    click(f, *cell(125))
    assert 125 in game.opened and model.games.timerRunning
    before = f.property("cell")
    tap(button("Збільшити"))
    assert f.property("cell") >= 60 > before, (before, f.property("cell"))
    tap(button("До поля"))
    assert f.property("cell") == before
    closed = next(i for i in range(game.size) if i not in game.opened and i not in game.mines)
    click(f, *cell(closed), hold=650)
    shot("mines-middle")
    click(f, *cell(closed), hold=650)
    click(f, *cell(min(game.mines)))
    assert game.status == "lost" and not model.games.timerRunning
    assert one("gamesResultTitle").property("text") == "Натрапили на міну"
    shot("mines-end")
    tap(button("Поле"))
    assert not named("gamesResult")
    left = game.state()
    leave()
    assert stored()["games"]["mines"] == left

    # ---- Пасьянс ------------------------------------------------------
    program = open_game("sklo-cards")
    assert share(program) >= .88, share(program)
    assert not named("gamesDpad-left")
    game = model.games.games["cards"]
    assert game.state() == saved["cards"] and model.games.records["cards"] == 7
    f = field()
    assert f.property("cardW") >= 96 and f.property("cardH") >= 130
    shot("cards-start")
    def stock():
        click(f, f.property("cardLeft") + f.property("cardW")/2, 2 + f.property("cardH")/2)
    count = len(game.stock)
    stock()
    assert len(game.stock) == count - 3
    tap(button("Скасувати"))
    assert len(game.stock) == count
    tap(button("1")); tap(button("Почати"))
    game = model.games.games["cards"]
    assert game.draw_count == 1
    # Дотик: вибір карти, потім місце призначення.
    game.tableau = [[24], [12], [], [], [], [], []]; game.hidden = [0]*7
    game.stock = [i for i in range(52) if i not in (24, 12)]; game.waste = []
    model.games.changed.emit(); QTest.qWait(60)
    def column(i, y=8):
        return (f.property("cardLeft") + i*(f.property("cardW") + f.property("cardGap")) + f.property("cardW")/2,
                f.property("tableauY") + y)
    click(f, *column(1))
    assert f.property("hasSelection")
    shot("cards-selected")
    model.games.changed.emit(); QTest.qWait(30)
    assert f.property("hasSelection")   # сигнал без зміни карт вибір не скидає
    click(f, *column(1))
    assert not f.property("hasSelection")
    click(f, *column(0))   # дама бубон: дому ще нема — вибір
    assert f.property("hasSelection")
    click(f, *column(1))   # на короля треф
    assert game.tableau[1] == [12, 24] and game.tableau[0] == [], game.tableau
    stock(); stock()
    shot("cards-middle")
    game.homes = [list(range(i*13, i*13+12)) for i in range(4)]
    game.tableau = [[12], [25], [38], [], [], [], []]; game.hidden = [0]*7
    game.stock = []; game.waste = [51]; game.previous = None
    model.games.changed.emit(); QTest.qWait(60)
    tap(button("Завершити"))
    assert game.won and model.games.records["cards"] == 8
    assert one("gamesResultTitle").property("text") == "Пасьянс складено!"
    shot("cards-end")
    left = game.state()
    leave()
    assert stored()["games"]["cards"] == left and stored()["records"]["cards"] == 8

    # ---- Змійка -------------------------------------------------------
    program = open_game("sklo-snake")
    game = model.games.games["snake"]
    assert game.state() == saved["snake"] and game.paused and not model.games.timerRunning
    assert .52 < share(program) < .66, share(program)
    f = field()
    assert f.property("transposed")
    scroll = one("gamesBoardScroll")
    # Арена заповнює рамку по обох осях.
    assert f.property("cell") * 20 >= .96 * scroll.width(), (f.property("cell"), scroll.width())
    assert f.property("cell") * 16 >= .96 * scroll.height(), (f.property("cell"), scroll.height())
    assert len(list(items(f))) <= 4
    right_handed()
    shot("snake-start")
    tap(button("Швидка")); assert game.speed == 0
    tap(button("Почати"))
    assert model.games.timerRunning
    # Дві швидкі кнопки між тактами: обидва повороти виконуються по черзі.
    model.games._timer.stop()
    tap(one("gamesDpad-left")); tap(one("gamesDpad-down"))
    assert game.pending == ["up", "right"], game.pending
    model.games._step(); assert game.direction == "up" and game.pending == ["right"]
    model.games._step(); assert game.direction == "right" and not game.pending
    tap(button("Пауза"))
    assert game.paused and not model.games.timerRunning
    game.body = [16*y + 8 for y in range(12, 3, -1)]; game.direction = "down"; game.score = 6
    model.games.changed.emit(); QTest.qWait(40)
    shot("snake-middle")
    tap(button("Продовжити"))
    until(lambda: game.ended, 8)
    assert not model.games.timerRunning
    assert one("gamesResultTitle").property("text") == "Гру завершено"
    shot("snake-end")
    tap(one("gamesResultNew"))
    game = model.games.games["snake"]
    assert not game.ended and not game.paused and model.games.timerRunning
    leave()
    assert stored()["records"]["snake"] == 33 and stored()["games"]["snake"]["speed"] == 0

    # Жодної гри не лишилось у пам'яті, спільної програми немає.
    assert not model.open("sklo-games") and model.games is None
    view.close(); model.stop()
    assert not warnings, warnings
    print("108 passed")
'''

MIGRATION = r'''
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from builtin_programs import TILES, BUILTIN_IDS, RETIRED_IDS, GAME_APPS, migrate_app_ids
from main import load_config, external_settings, migrate_file_apps, HERE
from user_dock import UserDock
from recent_apps import RecentApps

assert set(GAME_APPS) <= BUILTIN_IDS and "sklo-games" not in BUILTIN_IDS and "sklo-games" in RETIRED_IDS
names = {tile["app_id"]: tile["name"] for tile in TILES}
assert [names[i] for i in GAME_APPS] == ["Злиття", "Сапер", "Пасьянс", "Змійка"] and "Ігри" not in names.values()
assert migrate_app_ids(["sklo-games", "sklo-notes"], BUILTIN_IDS) == ["sklo-merge", "sklo-notes"]
assert migrate_app_ids(["sklo-merge", "sklo-games"], BUILTIN_IDS) == ["sklo-merge"]

# Системні налаштування з пін-записом старої програми не валять оболонку.
raw = json.loads((HERE/"tests/legacy-shell.json").read_text())
raw["dock"]["apps"] = [{"app_id": "sklo-games"}, {"app_id": "sklo-merge"}]
with TemporaryDirectory() as tmp:
    home = Path(tmp)
    path = home/"shell.json"
    path.write_text(json.dumps(raw))
    config = migrate_file_apps(external_settings(load_config(path)))
    assert [a["app_id"] for a in config["dock"]["apps"]] == ["sklo-merge"]
    folder = home/".config/sklo-shell"
    folder.mkdir(parents=True, mode=0o700); folder.chmod(0o700)
    (folder/"user.json").write_text(json.dumps({"pinned": ["sklo-games", "sklo-notes"]}))
    (folder/"recent.json").write_text(json.dumps({"recent": ["sklo-timer", "sklo-games"]}))
    for name in ("user.json", "recent.json"):
        (folder/name).chmod(0o600)
    logged = []
    dock = UserDock(config, path=folder/"user.json", log=logged.append, builtin_tiles=TILES)
    assert dock.pins == ["sklo-merge", "sklo-notes"], dock.pins
    recent = RecentApps(BUILTIN_IDS, path=folder/"recent.json", log=logged.append)
    assert recent.ids == ["sklo-timer", "sklo-merge"], recent.ids
    assert not logged, logged
print("108 migration passed")
'''


def run(script, extra=None, timeout=120):
    with tempfile.TemporaryDirectory() as home:
        env = {**os.environ, "HOME": home, "XDG_CONFIG_HOME": f"{home}/config",
               "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software", **(extra or {})}
        return subprocess.run([sys.executable, "-B", "-c", script], cwd=SHELL, env=env,
                              capture_output=True, text=True, timeout=timeout)


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 required")
class GamesAppsQmlTests(unittest.TestCase):
    def test_four_programs(self):
        result = run(SCRIPT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Context2D:", result.stderr)
        self.assertNotIn(".qml:", result.stderr)
        self.assertIn("108 passed", result.stdout)

    def test_old_identity_migrates(self):
        result = run(MIGRATION, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("108 migration passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
