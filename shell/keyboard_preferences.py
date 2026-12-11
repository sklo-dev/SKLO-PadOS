# SPDX-License-Identifier: GPL-2.0-or-later
"""Only enabled keyboard languages; no typed text or secrets."""
import json
from pathlib import Path
from builtin_programs import directory,read_file,atomic_write,unique_pairs
from keyboard_layout import normalize_languages

PARTS=(".config","sklo-shell")
NAME="keyboard-languages.json"

class KeyboardPrefs:
    def __init__(self,home,defaults):
        self.home=Path(home)
        self.defaults=normalize_languages(defaults)
    def load(self):
        try:
            with directory(self.home,PARTS) as fd:
                raw,_=read_file(fd,NAME,1024)
        except FileNotFoundError:
            return self.defaults[:]
        data=json.loads(raw,object_pairs_hook=unique_pairs)
        if type(data) is not dict or set(data)!={"languages"}:
            raise ValueError("Некоректні налаштування мов")
        return normalize_languages(data["languages"])
    def save(self,languages):
        value=normalize_languages(languages)
        raw=json.dumps({"languages":value},separators=(",",":")).encode()+b"\n"
        with directory(self.home,PARTS,True) as fd:atomic_write(fd,NAME,raw)
