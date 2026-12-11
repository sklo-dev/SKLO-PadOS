# SPDX-License-Identifier: GPL-2.0-or-later
"""Labels may use only glyphs present in the tablet fonts (checked with fc-list on SKLO-Pad, 11.12.2026).

A missing glyph renders as an empty box (ⓘ, ＋, 🔔 did). Draw such icons in QML instead.
"""
import pathlib
import unittest

SHELL = pathlib.Path(__file__).resolve().parents[1]
ALLOWED = set('ßäöüẞ•‹›←↑→↓↔↵⇄⇧⇪⌄⌫□▾○◷✓’ʼ«»—–…·°×÷−±€£')
# Exceptions: the language key draws a vector globe; "🌐" is only its accessible name.
EXCEPTIONS = {("KeyboardPanel.qml", "🌐")}


class TabletGlyphs(unittest.TestCase):
    def test_qml_and_layouts_use_only_tablet_glyphs(self):
        bad = []
        for path in sorted(SHELL.glob("qml/*.qml")) + [SHELL / "keyboard-layouts.json"]:
            for ch in sorted(set(path.read_text(encoding="utf-8"))):
                code = ord(ch)
                if code < 0x80 or 0x400 <= code <= 0x4FF or ch in ALLOWED:
                    continue
                if (path.name, ch) in EXCEPTIONS:
                    continue
                bad.append(f"{path.name}: U+{code:04X} {ch}")
        self.assertEqual(bad, [], "Символи, яких немає у шрифтах планшета (малюйте значок у QML або додайте після перевірки fc-list)")


if __name__ == "__main__":
    unittest.main()
