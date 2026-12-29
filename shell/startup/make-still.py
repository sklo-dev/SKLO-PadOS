#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Третій етап старту: шпалери Домівки з написом заставки на тому самому місці.

Шпалери малює справжній qml/Wallpaper.qml, напис — text.png і dot.png теми Plymouth
з розкладкою plymouth/sklo-pad/sklo-pad.script. Вдень напис темний, бо шпалери світлі.
Запуск: QT_QPA_PLATFORM=offscreen python3 shell/startup/make-still.py (потрібен PySide6).
"""
import os
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
SHELL, ROOT = HERE.parent, HERE.parents[1]
W, H = 1536, 2048  # панель Mi Pad 2, масштаб 2
TONES = ("day", "night")
# Межі частин text.png: «SKLO», риска, «Pad OS».
PARTS = ((0, 215, "ink"), (215, 250, "accent"), (250, 470, "inkMuted"))


def tokens(tone):
    text = (SHELL / "qml/Theme.qml").read_text(encoding="utf-8")
    block = re.search(tone + r"Tokens: \(\{(.*?)\}\)", text, re.S).group(1)
    return dict(re.findall(r'(\w+): "(#[0-9a-fA-F]{6})"', block))


def wallpaper(tone):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QGuiApplication, QImage
    from PySide6.QtQuick import QQuickView
    view = QQuickView()
    view.setInitialProperties({"theme": tokens(tone)})
    view.setSource(QUrl.fromLocalFile(str(SHELL / "qml/Wallpaper.qml")))
    if view.status() != QQuickView.Status.Ready:
        raise SystemExit(str(view.errors()))
    view.show()
    deadline = time.monotonic() + 10
    while True:  # Canvas малює хвилі вже після першого кадру
        QGuiApplication.processEvents()
        frame = view.grabWindow().convertToFormat(QImage.Format.Format_RGB888)
        if frame.pixelColor(10, frame.height() - 10).name() == tokens(tone)["wave2"]:
            break
        if time.monotonic() > deadline:
            raise SystemExit("хвилі не намалювались")
        time.sleep(0.05)
    frame.setDevicePixelRatio(1)
    if (frame.width(), frame.height()) != (W, H):
        raise SystemExit("розмір кадру: потрібен QT_SCALE_FACTOR=2")
    return frame


def tinted(image, parts, colors):
    from PySide6.QtGui import QColor, QImage, QPainter
    result = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(result)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    for start, end, name in parts:
        painter.fillRect(start, 0, end - start, result.height(), QColor(colors[name]))
    painter.end()
    return result


def still(tone):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QImage, QPainter
    frame, theme = wallpaper(tone), ROOT / "plymouth/sklo-pad"
    text, dot = QImage(str(theme / "text.png")), QImage(str(theme / "dot.png"))
    if text.isNull() or dot.isNull():
        raise SystemExit("немає зображень теми Plymouth")
    if tone == "day":
        colors = tokens(tone)
        text = tinted(text, PARTS, colors)
        dot = tinted(dot, ((0, dot.width(), "accent"),), colors)
    d, gap, y = 12, 16, int(H * 0.26 - text.height() / 2)
    painter = QPainter(frame)
    painter.drawImage(QPoint(int(W / 2 - text.width() / 2), y), text)
    dot = dot.scaled(d, d, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter.setOpacity(0.52 * 0.65)  # крапка у спокої
    x = int(W / 2 - (3 * d + 2 * gap) / 2)
    for i in range(3):
        painter.drawImage(QPoint(x + i * (d + gap), y + text.height() + 18), dot)
    painter.end()
    return frame


def main(target=HERE):
    os.environ["QT_SCALE_FACTOR"] = "2"
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication(sys.argv[:1])
    for tone in TONES:
        if not still(tone).save(str(Path(target) / f"start-{tone}.png"), "PNG"):
            raise SystemExit("не записано")
    del app


if __name__ == "__main__":
    main(*sys.argv[1:2])
