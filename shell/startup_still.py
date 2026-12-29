# SPDX-License-Identifier: GPL-2.0-or-later
"""Кадр «шпалери з написом» для sway: день чи ніч — за тими самими правилами, що й оболонка."""
import json
import os
from pathlib import Path
import subprocess
import threading

NAME = "start.png"  # sway.conf: /run/sklo-shell/start.png
STILLS = Path(__file__).resolve().parent / "startup"
CONFIG = Path("/opt/sklo-shell/config/shell.json")


def choose(home, config=CONFIG, clock=None):
    from sun import SunClock
    from theme_preference import load_tone
    try:
        fallback = json.loads(Path(config).read_text(encoding="utf-8")).get("tone", "auto")
    except (OSError, ValueError, AttributeError):
        fallback = "auto"
    mode, _ = load_tone(home, fallback)
    if mode not in ("day", "night"):
        mode = (clock or SunClock()).tone()
    return mode if mode in ("day", "night") else "night"  # як перший кадр main.py


def warm(path):
    """Прочитати з диска swaybg, його бібліотеки й кадр, поки sway ще чекає на звук."""
    try:
        path.read_bytes()
        subprocess.run(["/usr/bin/swaybg", "--version"], timeout=5, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        pass


def prepare(runtime, home=None, warmer=warm):
    """Ніколи не заважає старту: збій означає лише нічний кадр або чорне тло."""
    try:
        tone = choose(home or Path.home())
    except Exception:
        tone = "night"
    still, link = STILLS / f"start-{tone}.png", Path(runtime) / NAME
    try:
        fresh = link.with_name(NAME + ".new")
        fresh.unlink(missing_ok=True)
        os.symlink(still, fresh)
        os.replace(fresh, link)
    except OSError:
        return None
    threading.Thread(target=warmer, args=(still,), daemon=True).start()
    return tone
