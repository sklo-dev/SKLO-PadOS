#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Нерухомий кадр заставки для тла sway: та сама розкладка, що в plymouth/sklo-pad/sklo-pad.script.
Запуск з кореня репозиторію: python3 shell/startup/make-still.py (потрібен PySide6)."""
from pathlib import Path
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage, QPainter

ROOT = Path(__file__).resolve().parents[2]
W, H = 1536, 2048  # панель Mi Pad 2


def still(theme=ROOT / "plymouth/sklo-pad"):
    frame = QImage(W, H, QImage.Format.Format_RGB888)
    frame.fill(Qt.GlobalColor.black)
    text, dot = QImage(str(theme / "text.png")), QImage(str(theme / "dot.png"))
    if text.isNull() or dot.isNull():
        raise SystemExit("немає зображень теми")
    d, gap = 12, 16
    y = int(H * 0.26 - text.height() / 2)
    painter = QPainter(frame)
    painter.drawImage(QPoint(int(W / 2 - text.width() / 2), y), text)
    dot = dot.scaled(d, d, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter.setOpacity(0.52 * 0.65)  # крапка у спокої
    x = int(W / 2 - (3 * d + 2 * gap) / 2)
    for i in range(3):
        painter.drawImage(QPoint(x + i * (d + gap), y + text.height() + 18), dot)
    painter.end()
    return frame


if __name__ == "__main__":
    if not still().save(str(Path(__file__).with_name("splash.png")), "PNG"):
        raise SystemExit("не записано")
