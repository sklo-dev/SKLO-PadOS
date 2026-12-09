# SPDX-License-Identifier: GPL-2.0-or-later
"""Shared mixer and persisted level for the physical keys and sklo-power."""
from contextlib import contextmanager
import fcntl
import os
import secrets
import stat
import subprocess

VOL_CARD = "chtbswrt5659"
VOL_CTL = "name=codec_out0 Gain 0 Volume"
VOL_FILE = "/var/lib/sklo/volume"
VOL_MAX, VOL_DEFAULT = 16, 11


class VolumeError(Exception):
    """Fixed public error code; never contains command output."""


def valid_level(level):
    return type(level) is int and 0 <= level <= VOL_MAX


def vol_db(level):
    if not valid_level(level):
        raise VolumeError("range")
    return -144.0 if level == 0 else -45.0 + 3 * (level - 1)


def mixer_command(level):
    raw = int(round(vol_db(level) * 10))
    return ("/usr/bin/amixer", "-q", "-c", VOL_CARD, "--", "cset", VOL_CTL, f"{raw},{raw}")


# Use the same default state file and lock as the distribution's ALSA service.
STORE_COMMAND = ("/usr/sbin/alsactl", "store", VOL_CARD)


def execute(argv, *, timeout=5, extra_env=None):
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}
    if extra_env is not None:
        env.update(extra_env)
    # Give asound.state its usual 0644 even when the caller uses UMask=0077.
    # Setting the child's umask leaves the caller and its other commands alone.
    subprocess.run(argv, check=True, timeout=timeout, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   umask=0o022 if argv == STORE_COMMAND else -1,
                   env=env)


class Volume:
    """Production paths fixed by callers; test injection is in-process only."""
    def __init__(self, path=VOL_FILE, owner=0, group=0):
        self.directory, self.name = os.path.split(path)
        self.owner, self.group = owner, group

    @contextmanager
    def _directory(self, create=False):
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        try:
            fd = os.open(self.directory, flags)
        except FileNotFoundError:
            if not create:
                raise
            # powerkey may run before the socket service creates StateDirectory.
            try:
                os.mkdir(self.directory, 0o755)
            except FileExistsError:
                pass
            else:
                os.chmod(self.directory, 0o755)
            fd = os.open(self.directory, flags)
        try:
            info = os.fstat(fd)
            if info.st_uid != self.owner or info.st_mode & 0o022:
                raise VolumeError("io")
            yield fd
        finally:
            os.close(fd)

    def _check(self, info, private=False):
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != self.owner or
                info.st_gid != self.group or info.st_nlink != 1 or
                info.st_mode & (0o077 if private else 0o022)):
            raise VolumeError("io")

    def _read(self, directory):
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        try:
            fd = os.open(self.name, flags, dir_fd=directory)
        except FileNotFoundError:
            return VOL_DEFAULT
        with os.fdopen(fd, "rb") as stream:
            self._check(os.fstat(stream.fileno()))
            data = stream.read(33)
        if len(data) > 32:
            return VOL_DEFAULT
        try:
            # Preserve the old fallback/clamping policy for legacy contents.
            return max(0, min(VOL_MAX, int(data.strip())))
        except ValueError:
            return VOL_DEFAULT

    def get(self):
        try:
            with self._directory() as directory:
                return self._read(directory)
        except FileNotFoundError:
            return VOL_DEFAULT

    @contextmanager
    def _lock(self, directory):
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        fd = os.open("volume.lock", flags, 0o600, dir_fd=directory)
        try:
            self._check(os.fstat(fd), private=True)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise VolumeError("busy") from None
            yield
        finally:
            os.close(fd)

    def _target(self, directory):
        try:
            info = os.stat(self.name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return
        self._check(info)

    def set(self, level, runner=execute):
        if not valid_level(level):
            raise VolumeError("range")
        with self._directory(create=True) as directory, self._lock(directory):
            self._apply(directory, level, runner)
            runner(STORE_COMMAND)

    def step(self, delta, runner=execute, *, next_delta=None):
        if type(delta) is not int or not delta:
            raise VolumeError("range")
        with self._directory(create=True) as directory, self._lock(directory):
            level = self._read(directory)
            applied = False
            try:
                while delta:
                    level = max(0, min(VOL_MAX, level + delta))
                    self._apply(directory, level, runner)
                    applied = True
                    delta = next_delta() if next_delta is not None else 0
            finally:
                # Save successful steps even if a later mixer command fails.
                if applied:
                    runner(STORE_COMMAND)
            return level

    def _apply(self, directory, level, runner):
        self._target(directory)
        temporary = ".sklo-volume-" + secrets.token_hex(16)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        fd = os.open(temporary, flags, 0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                self._check(os.fstat(stream.fileno()), private=True)
                stream.write(str(level).encode("ascii"))  # existing format: no LF
                stream.flush()
                os.fchmod(stream.fileno(), 0o644)
                os.fsync(stream.fileno())
            # No change to hardware if preparing the durable file fails.
            runner(mixer_command(level))
            self._target(directory)
            os.replace(temporary, self.name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass
