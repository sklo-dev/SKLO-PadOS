# SPDX-License-Identifier: GPL-2.0-or-later
"""Strict, offline reader for the four-line static location format."""
import math
import os
import stat
import re

LIMITS = ((-90, 90), (-180, 180), (-500, 9000), (1, 100000))
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")


def valid_location(values):
    return len(values) == 4 and all(
        type(v) in (int, float) and lo <= v <= hi and math.isfinite(v)
        for v, (lo, hi) in zip(values, LIMITS)
    )


def read_location(path="/etc/geolocation"):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            with os.fdopen(fd, encoding="utf-8", closefd=False) as stream:
                data = stream.read(4097)
        finally:
            os.close(fd)
        if len(data) > 4096:
            return None
        lines = [line.partition("#")[0].strip() for line in data.splitlines()]
        lines = [line for line in lines if line]
        if len(lines) != 4 or any(not NUMBER.fullmatch(line) for line in lines):
            return None
        values = tuple(float(line) for line in lines)
        return values if valid_location(values) else None
    except (OSError, UnicodeError, ValueError, OverflowError, TypeError):
        return None
