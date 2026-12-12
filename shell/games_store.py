# SPDX-License-Identifier: GPL-2.0-or-later
"""047: bounded private game state; reuse the shell's atomic storage."""
import json
from pathlib import Path
from builtin_programs import ProgramError, directory, read_file, atomic_write, unique_pairs
from games_logic import ENGINES, empty_record, valid_records

MAX_BYTES = 64 * 1024
PARTS = (".config", "sklo-shell")
NAME = "games.json"


class GamesStore:
    def __init__(self, home):
        self.home = Path(home)
        self.warning = ""
        self.read_failed = False

    def load(self):
        records, games = empty_record(), {}
        self.warning = ""
        self.read_failed = False
        try:
            try:
                with directory(self.home, PARTS) as fd:
                    raw, _ = read_file(fd, NAME, MAX_BYTES)
            except FileNotFoundError:
                return records,games
            except (OSError,ProgramError) as error:
                if isinstance(error,ProgramError) and str(error)=="Файл завеликий":raise
                self.read_failed=True
                self.warning="Не вдалося прочитати ігри. Запис заблоковано до повторного відкриття"
                return records,games
            data = json.loads(raw, object_pairs_hook=unique_pairs)
            if (not isinstance(data, dict) or type(data.get("version")) is not int
                    or data["version"] != 1 or not valid_records(data.get("records"))
                    or not isinstance(data.get("games"), dict)):
                raise ValueError("format")
            records = data["records"]
            for name, engine in ENGINES.items():
                if name in data["games"]:
                    try:
                        games[name] = engine.restore(data["games"][name])
                    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
                        self.warning = "Пошкоджену партію пропущено"
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
            records, games = empty_record(), {}
            self.warning = "Не вдалося прочитати ігри. Початковий стан"
        return records, games

    def save(self, records, games):
        self.save_snapshot({"version":1,"records":records,
                            "games":{k:v.state() for k,v in games.items()}})

    def save_snapshot(self, snapshot):
        if self.read_failed:raise ProgramError("Запис ігор заблоковано: попереднє читання не вдалося")
        raw = json.dumps(snapshot, ensure_ascii=False, separators=(",",":"),
                         allow_nan=False).encode("utf-8")
        if len(raw) > MAX_BYTES:
            raise ProgramError("Файл ігор завеликий")
        with directory(self.home, PARTS, create=True) as fd:
            atomic_write(fd, NAME, raw)
