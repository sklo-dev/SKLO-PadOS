# SPDX-License-Identifier: GPL-2.0-or-later
# 100: токени нового вигляду, шрифти та спільні деталі Ui*.
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
import tempfile
from pathlib import Path
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QGuiApplication, QColor
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest

NIGHT = dict(canvas="#ff071117", canvasDeep="#ff040b10", surface="#ff101e26",
    surfaceAlt="#ff162933", surfaceRaised="#ff1b313d", border="#247fe2cc",
    borderStrong="#477fe2cc", ink="#ffeaf4f2", inkMuted="#ff8da7ae", inkSubtle="#ff647e86",
    accent="#ff7fe2cc", accentHover="#ff96ecda", accentSoft="#247fe2cc", accentInk="#ff061e1b",
    danger="#fff28482", dangerSoft="#24f28482", dangerInk="#ff3b0f0e", warning="#fff2c166",
    warningSoft="#29f2c166", scrim="#c703090d", keyBg="#ff1a2e38", keyAlt="#ff11212a",
    keyBorder="#1f7fe2cc", dockBg="#f0101e26", wave1="#ff0c1f29", wave2="#ff091720",
    wave3="#ff102a36")
DAY = dict(canvas="#ffe9f1f0", canvasDeep="#ffdce8e6", surface="#fff8fcfb",
    surfaceAlt="#ffddeae8", surfaceRaised="#ffffffff", border="#1a14213a",
    borderStrong="#470f766e", ink="#ff14213a", inkMuted="#ff4a6270", inkSubtle="#ff6e8591",
    accent="#ff0f766e", accentHover="#ff0d645d", accentSoft="#1c0f766e", accentInk="#ffffffff",
    danger="#ffc83e3b", dangerSoft="#1cc83e3b", dangerInk="#ffffffff", warning="#ffb7791f",
    warningSoft="#24b7791f", scrim="#8f101e2a", keyBg="#ffffffff", keyAlt="#ffd4e3e1",
    keyBorder="#1f14213a", dockBg="#f2f8fcfb", wave1="#ffd4e4e2", wave2="#ffc5d9d7",
    wave3="#ffddebe9")

HOST = """import QtQuick
import "QMLDIR"
Item {
    id: host
    width: 768; height: 1024
    property var theme: t
    property var levels: ["Домівка", "Документи", "Звіти"]
    function role(name) { return String(t.colorFor(name)) }
    Theme { id: t }
    Column {
        x: 24; y: 24; width: 720; spacing: 12
        UiCard {
            objectName: "card"; theme: t; width: 720
            Text { text: "Картка" }
        }
        UiButton { objectName: "primary"; theme: t; text: "Основна" }
        UiButton { objectName: "secondary"; theme: t; variant: "secondary"; text: "Друга" }
        UiButton { objectName: "danger"; theme: t; variant: "danger"; text: "Видалити" }
        UiButton { objectName: "icon"; theme: t; variant: "icon"; glyph: "+"; accessibleName: "Додати" }
        UiBreadcrumbs { objectName: "crumbs"; theme: t; model: host.levels }
        UiSearchField { objectName: "search"; theme: t; width: 720 }
        UiBadge { objectName: "badge"; theme: t; text: "Нове" }
    }
    UiConfirmDialog {
        objectName: "dialog"; theme: t; visible: false
        title: "Перемістити в кошик?"; message: "Можна відновити."; destructive: true
    }
}
"""

app = QGuiApplication([])
with tempfile.TemporaryDirectory() as tmp:
    source = Path(tmp) / "Host.qml"
    source.write_text(HOST.replace("QMLDIR", (Path.cwd() / "qml").as_uri()), encoding="utf-8")
    view = QQuickView()
    warnings = []
    view.engine().warnings.connect(lambda es: warnings.extend(e.toString() for e in es))
    view.setSource(QUrl.fromLocalFile(str(source)))
    assert view.status() == QQuickView.Status.Ready, view.errors()
    view.show(); view.requestActivate(); QTest.qWait(100)
    root = view.rootObject()
    theme = root.property("theme")

    def items(item):
        yield item
        for child in item.childItems():
            yield from items(child)

    def one(name):
        return next(i for i in items(root) if i.objectName() == name)

    def tap(item, point=None):
        where = point or item.boundingRect().center()
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         item.mapToScene(where).toPoint())
        QTest.qWait(30)

    def color(name):
        return theme.property(name).name(QColor.NameFormat.HexArgb)

    def close(actual, expected):
        a, b = QColor(actual), QColor(expected)
        assert max(abs(x - y) for x, y in zip(a.getRgb(), b.getRgb())) <= 1, (actual, expected)

    for blend, table in ((0, NIGHT), (1, DAY)):
        theme.setProperty("blend", blend)
        for name, expected in table.items():
            close(color(name), expected)
    theme.setProperty("blend", .5)
    close(color("canvas"), "#ff788184")
    for name in NIGHT:
        a, b = QColor(NIGHT[name]).getRgb(), QColor(DAY[name]).getRgb()
        middle = theme.property(name).getRgb()
        assert all(abs(m - (x + y) / 2) <= 1 for m, x, y in zip(middle, a, b)), (name, middle)

    # Старі властивості та ролі лишились.
    theme.setProperty("blend", 0)
    for name in ("typeScale", "cardRadius", "iconCornerFraction", "statusHeight", "gestureInset",
                 "touchTarget", "screenMargin", "searchFill", "searchLine", "dockFill",
                 "dockLine", "nightPalette", "dayPalette", "dayAssets"):
        assert theme.property(name) is not None, name
    roles = theme.property("nightPalette")
    if hasattr(roles, "toVariant"):
        roles = roles.toVariant()
    # Після перенесення всіх екранів старі ролі типово дають нову палітру.
    assert not theme.property("legacyRoles")
    theme.setProperty("legacyRoles", True)
    close(root.role("primary"), "#f2f6f5")
    old_dock = color("dockFill")
    theme.setProperty("legacyRoles", False)
    for name in roles:
        assert QColor(root.role(name)).isValid(), name
    for blend, table in ((0, NIGHT), (1, DAY)):
        theme.setProperty("blend", blend)
        close(root.role("primary"), table["ink"])
        close(root.role("backdrop"), table["canvas"])
        close(root.role("card"), table["surface"])
        close(color("dockFill"), table["dockBg"])
    theme.setProperty("blend", 0)
    theme.setProperty("legacyRoles", True)
    assert color("dockFill") == old_dock

    theme.setProperty("availableFamilies", [])
    assert theme.property("fontFamily") == "Liberation Sans"
    assert theme.property("monoFamily") == "Liberation Mono"
    theme.setProperty("availableFamilies", ["Manrope", "JetBrains Mono"])
    assert theme.property("fontFamily") == "Manrope"
    assert theme.property("monoFamily") == "JetBrains Mono"
    QTest.qWait(30)

    for name in ("primary", "secondary", "danger", "icon"):
        button = one(name)
        assert button.width() >= 44 and button.height() >= 44, name
    clicks = []
    one("primary").clicked.connect(lambda: clicks.append(1))
    tap(one("primary"))
    assert clicks == [1], clicks
    assert one("card").height() > 0 and one("badge").width() > 0

    picked = []
    one("crumbs").activated.connect(picked.append)
    tap(one("uiCrumb1"))
    tap(one("uiCrumb2"))
    tap(one("uiCrumb0"))
    assert picked == [1, 0], picked

    search = one("search")
    field = one("uiSearchInput")
    tap(field)
    assert field.hasActiveFocus()
    QTest.keyClick(view, Qt.Key.Key_A)
    assert search.property("text") == "a"
    QTest.qWait(30)
    tap(one("uiSearchClear"))
    assert search.property("text") == ""

    dialog = one("dialog")
    answers = []
    dialog.accepted.connect(lambda: answers.append("yes"))
    dialog.rejected.connect(lambda: answers.append("no"))
    dialog.setProperty("visible", True)
    QTest.qWait(100)
    tap(one("uiDialogAccept"))
    assert answers == ["yes"], answers
    tap(one("uiDialogReject"))
    assert answers == ["yes", "no"], answers
    card = one("uiDialogCard")
    tap(card, card.boundingRect().topLeft() + card.boundingRect().center() / 20)
    assert answers == ["yes", "no"], answers
    scrim = one("uiDialogScrim")
    tap(scrim, scrim.boundingRect().topLeft() + scrim.boundingRect().center() / 50)
    assert answers == ["yes", "no", "no"], answers
    assert clicks == [1], "затемнення пропустило дотик"
    dialog.forceActiveFocus()
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert answers == ["yes", "no", "no", "no"], answers

    assert not warnings, warnings
    view.close()
'''


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Потрібний PySide6')
class ThemeTokensQmlTests(unittest.TestCase):
    def test_tokens_fonts_and_ui_parts(self):
        result = subprocess.run([sys.executable, '-B', '-c', SCRIPT], cwd=SHELL,
            env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen', 'QT_QUICK_BACKEND': 'software',
                 'QT_SCALE_FACTOR': '1', 'QML_DISABLE_DISK_CACHE': '1'},
            capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
