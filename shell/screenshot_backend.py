# SPDX-License-Identifier: GPL-2.0-or-later
"""Capture as the session user; directory descriptors and no-clobber publication."""
from datetime import datetime
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import time

from files_backend import checked_dir, no_replace

FOLDER = "Знімки екрана"
MIN_FREE = 20 * 1024 * 1024
PNG = b"\x89PNG\r\n\x1a\n"
DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
REQUEST = Path("/run/sklo-powerkey/screenshot")
SHUTTER = "/usr/share/sounds/freedesktop/stereo/camera-shutter.oga"


class CaptureError(ValueError):
    pass


def private_dir(parent, name, *, exact=False):
    created = False
    try:
        os.mkdir(name, 0o700, dir_fd=parent)
        created = True
    except FileExistsError:
        pass
    fd = os.open(name, DIR, dir_fd=parent)
    try:
        info = checked_dir(fd, writable=True)
        if created:
            os.fchmod(fd, 0o700)
        elif exact and stat.S_IMODE(info.st_mode) != 0o700:
            raise CaptureError("Тека знімків повинна мати права 0700")
        return fd
    except BaseException:
        os.close(fd)
        raise


def capture(home, *, run=subprocess.run, clock=datetime.now, free=os.fstatvfs):
    home = Path(home)
    if os.geteuid() == 0:
        raise CaptureError("Знімок не можна робити від root")
    h = os.open(home, DIR)
    pictures = target = None
    temporary = None
    try:
        checked_dir(h, writable=True)
        pictures = private_dir(h, "Pictures")
        target = private_dir(pictures, FOLDER, exact=True)
        space = free(target)
        if space.f_bavail * space.f_frsize < MIN_FREE:
            raise CaptureError("Для знімка потрібно щонайменше 20 МіБ")
        stamp = clock().strftime("%Y-%m-%d о %H.%M.%S")
        stem = "Знімок екрана " + stamp
        name = ".sklo-screenshot-" + secrets.token_hex(16)
        fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=target)
        temporary = name
        with os.fdopen(fd, "w+b") as output:
            os.fchmod(output.fileno(), 0o600)
            result = run(["/usr/bin/grim", "-t", "png", "-"], stdout=output,
                         stderr=subprocess.DEVNULL, timeout=8, check=False)
            output.flush()
            if result.returncode or os.fstat(output.fileno()).st_size <= len(PNG):
                raise CaptureError("Не вдалося отримати знімок")
            output.seek(0)
            if output.read(len(PNG)) != PNG:
                raise CaptureError("Некоректний PNG")
            os.fsync(output.fileno())
        for index in range(1, 1000):
            final = stem + ("" if index == 1 else f" ({index})") + ".png"
            try:
                no_replace(temporary, final, target, target)
            except FileExistsError:
                continue
            temporary = None
            os.fsync(target)
            return home / "Pictures" / FOLDER / final
        raise CaptureError("Забагато знімків з однаковою назвою")
    finally:
        if target is not None:
            try:
                if temporary is not None:
                    os.unlink(temporary, dir_fd=target)
            finally:
                os.close(target)
        if pictures is not None:
            os.close(pictures)
        os.close(h)


class CaptureGate:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.last = float("-inf")

    def allow(self):
        now = self.clock()
        if now - self.last < 1:
            return False
        self.last = now
        return True


def boot_us():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1000


def read_request(path=REQUEST, *, owner=0):
    """Only a bounded regular event in the root-owned, non-writable directory."""
    try:
        directory = os.open(path.parent, DIR)
        try:
            info = os.fstat(directory)
            if info.st_uid != owner or info.st_mode & 0o022:
                return None
            fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC,
                         dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != owner or
                        info.st_mode & 0o022 or not 0 < info.st_size <= 256):
                    return None
                raw = stream.read(257)
        finally:
            os.close(directory)
        value = json.loads(raw)
        if (len(raw) <= 256 and isinstance(value, dict) and value.get("event") == "screenshot"
                and type(value.get("seq")) is int and value["seq"] > 0):
            return value["seq"]
    except (OSError, ValueError, UnicodeError, RecursionError):
        pass
    return None
