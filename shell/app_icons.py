# SPDX-License-Identifier: GPL-2.0-or-later
"""Resolve trusted, local application icon names; QML owns bounded rasters."""
from pathlib import Path
import re
import stat

BUILTIN_ICONS = frozenset({"house", "sunburst", "prompt", "shield", "server",
                           "remote", "layers", "folder", "compass", "gear",
                           "sklo-notes", "sklo-calculator", "sklo-clock"})
SYSTEM_ICON = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
MAX_FILE = 512 * 1024


def valid_icon(value):
    if not isinstance(value, str) or not value or len(value) > 1024:
        return False
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        return False
    if SYSTEM_ICON.fullmatch(value):
        return True
    p = Path(value)
    return (p.is_absolute() and ".." not in p.parts
            and p.suffix.lower() in (".png", ".svg"))


def usable(path):
    try:
        p = path.resolve(strict=True)
        s = p.stat()
        return p if (stat.S_ISREG(s.st_mode) and 0 < s.st_size <= MAX_FILE
                     and p.suffix.lower() in (".png", ".svg")) else None
    except (OSError, RuntimeError, ValueError):
        return None


def resolve_icon(name, root=Path("/usr/share"), size=152):
    """No theme/network lookup. Prefer vector, otherwise nearest PNG size."""
    if not valid_icon(name) or name in BUILTIN_ICONS or name == "grid":
        return ""
    if name.startswith("/"):
        p = usable(Path(name))
        return p.as_uri() if p else ""
    root = Path(root)
    candidates = []
    directories = root / "icons/hicolor"
    stem = Path(name).stem if Path(name).suffix.lower() in (".png", ".svg") else name
    # Limit traversal to one level of known icon size directories.
    try:
        sizes = sorted(directories.iterdir(), key=lambda p: p.name)
    except OSError:
        sizes = []
    for directory in sizes:
        if directory.name == "scalable":
            distance = 0
        else:
            match = re.fullmatch(r"([0-9]{1,4})x\1(?:@([1-4]))?", directory.name)
            if not match:
                continue
            distance = abs(int(match[1]) * int(match[2] or 1) - size)
        for suffix in (".svg", ".png"):
            p = usable(directory / "apps" / (stem + suffix))
            if p is not None:
                candidates.append((suffix != ".svg", distance, str(p), p))
    for suffix in (".svg", ".png"):
        p = usable(root / "pixmaps" / (stem + suffix))
        if p is not None:
            candidates.append((suffix != ".svg", 10000, str(p), p))
    return min(candidates)[-1].as_uri() if candidates else ""


def icon_sources(config):
    names = {app["icon"] for app in config["apps"] + config["dock"]["apps"]}
    return {name: resolve_icon(name) for name in sorted(names)
            if name not in BUILTIN_ICONS}
