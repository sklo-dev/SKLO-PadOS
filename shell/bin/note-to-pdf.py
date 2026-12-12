#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Private subprocess: render plain text to PDF using Qt Essentials."""
import os
import sys
from pathlib import Path
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtGui import QGuiApplication, QPdfWriter, QPageSize, QPageLayout, QTextDocument, QFont
from PySide6.QtCore import QMarginsF

def main():
    if len(sys.argv) != 4 or sys.argv[3] not in ("A4", "Letter"):
        return 2
    source, target, media = sys.argv[1:]
    with open(source, "rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        return 2
    text = raw.decode("utf-8")
    app = QGuiApplication([])
    writer = QPdfWriter(target)
    writer.setResolution(96)
    writer.setTitle("SKLO")
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4 if media == "A4" else
                                               QPageSize.PageSizeId.Letter), QPageLayout.Orientation.Portrait,
                                     QMarginsF(15, 15, 15, 15), QPageLayout.Unit.Millimeter))
    document = QTextDocument()
    document.setDefaultFont(QFont("Sans Serif", 12))
    document.setPlainText(text)
    document.print_(writer)
    del writer, document
    os.chmod(target, 0o600)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
