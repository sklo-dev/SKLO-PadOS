# SPDX-License-Identifier: GPL-2.0-or-later
"""029g: private keyboard-mode override, shared by both session starters.

The system shell.json is a trusted program catalog. Never rewrite its
commands, change its permissions or require root to change this preference.
"""
import json
from pathlib import Path
import sys

# osk-start.sh invokes the installed, trusted script with Python -I.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from builtin_programs import directory, read_file, atomic_write, unique_pairs

MODES = ("squeekboard", "sklo")
PARTS = (".config", "sklo-shell")
NAME = "shell.json"
MAX_BYTES = 256


def load_external_keyboard(home, fallback="squeekboard"):
    fallback = fallback if fallback in MODES else "squeekboard"
    try:
        with directory(Path(home), PARTS) as fd:
            raw, _ = read_file(fd, NAME, MAX_BYTES)
        obj = json.loads(raw, object_pairs_hook=unique_pairs)
        if (type(obj) is not dict or set(obj) != {"external_keyboard"}
                or obj["external_keyboard"] not in MODES):
            raise ValueError("invalid keyboard preference")
        return obj["external_keyboard"], ""
    except FileNotFoundError:
        return fallback, ""
    except (OSError, ValueError, TypeError, RecursionError):
        return fallback, "Некоректний файл налаштування клавіатури"


def save_external_keyboard(home, mode):
    if mode not in MODES:
        raise ValueError("keyboard mode")
    raw = json.dumps({"external_keyboard":mode}, separators=(",",":")).encode("ascii") + b"\n"
    with directory(Path(home), PARTS, create=True) as fd:
        atomic_write(fd, NAME, raw)


def startup_mode(config_path, home):
    """Same fallback as 029b, then the private preference if valid.

    Only the external_keyboard value is used, never a command or a path
    from the user file. Missing/broken system config keeps Squeekboard.
    """
    try:
        with Path(config_path).open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            return "squeekboard"
        obj = json.loads(raw, object_pairs_hook=unique_pairs)
        if type(obj) is not dict or obj.get("external_keyboard","squeekboard") not in MODES:
            return "squeekboard"
        return load_external_keyboard(home, obj.get("external_keyboard","squeekboard"))[0]
    except (OSError, ValueError, TypeError, RecursionError):
        return "squeekboard"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(2)
    print(startup_mode(sys.argv[1], Path.home()))
