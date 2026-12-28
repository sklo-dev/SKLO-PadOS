# SPDX-License-Identifier: GPL-2.0-or-later
"""Вибір теми з Налаштувань: приватний файл поверх "tone" із shell.json."""
import json
from pathlib import Path

from builtin_programs import directory, read_file, atomic_write, unique_pairs

MODES = ("auto", "day", "night")
PARTS = (".config", "sklo-shell")
NAME = "theme.json"
MAX_BYTES = 128


def load_tone(home, fallback):
    """Повертає (режим, помилка); пошкоджений файл не міняє системний режим."""
    try:
        with directory(Path(home), PARTS) as fd:
            raw, _ = read_file(fd, NAME, MAX_BYTES)
        obj = json.loads(raw, object_pairs_hook=unique_pairs)
        if type(obj) is not dict or set(obj) != {"tone"} or obj["tone"] not in MODES:
            raise ValueError("invalid tone preference")
        return obj["tone"], ""
    except FileNotFoundError:
        return fallback, ""
    except (OSError, ValueError, TypeError, RecursionError):
        return fallback, "Некоректний файл налаштування теми"


def save_tone(home, mode):
    if mode not in MODES:
        raise ValueError("tone mode")
    raw = json.dumps({"tone": mode}, separators=(",", ":")).encode("ascii") + b"\n"
    with directory(Path(home), PARTS, create=True) as fd:
        atomic_write(fd, NAME, raw)
