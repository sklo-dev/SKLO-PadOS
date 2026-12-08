# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded local application icon resolution. Never launch a desktop entry."""
from pathlib import Path
import hashlib
import os
import re
import shlex
import sqlite3
import stat
import struct
import tempfile
import time
import xml.etree.ElementTree as ET
from contextlib import closing
from itertools import islice
from urllib.parse import urlsplit

BUILTIN_ICONS = frozenset({"house", "sunburst", "prompt", "shield", "server",
                           "remote", "layers", "folder", "compass", "gear",
                           "sklo-notes", "sklo-calculator", "sklo-clock", "sklo-video"})
BUILTIN_IDS = frozenset({"sklo-settings", "sklo-notes", "sklo-calculator", "sklo-clock",
                         "design-Налаштування"})
SYSTEM_ICON = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
MAX_FILE = 512 * 1024
MAX_DESKTOP = 64 * 1024
MAX_DATABASE = 64 * 1024 * 1024
ALIASES = {"google-chrome-stable": "google-chrome", "chromium-browser": "chromium",
           "keepassxc": "org.keepassxc.KeePassXC", "firefox-esr": "firefox-esr"}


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


def bounded(path, roots, limit, suffixes=None):
    """Resolve symlinks only inside the declared local source boundaries."""
    try:
        p = Path(path).resolve(strict=True)
        if not any(p.is_relative_to(Path(root).resolve()) for root in roots):
            return None
        s = p.stat()
        if (stat.S_ISREG(s.st_mode) and 0 < s.st_size <= limit and
                (suffixes is None or p.suffix.lower() in suffixes)):
            return p
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def safe_svg(data):
    # SVG from local packages is still data: no active/external references.
    try:
        text = data.decode("utf-8-sig")
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)|<\?xml-stylesheet", text, re.I):
            return False
        root = ET.fromstring(text)
        if root.tag != "{http://www.w3.org/2000/svg}svg":
            return False
        for i, element in enumerate(root.iter()):
            if i >= 4096 or element.tag.rsplit("}", 1)[-1] in ("script", "foreignObject", "image"):
                return False
            values = list(element.attrib.values())
            if element.tag.rsplit("}", 1)[-1] == "style":
                values.append(element.text or "")
            for key, value in element.attrib.items():
                if key.rsplit("}", 1)[-1] == "href" and not re.fullmatch(r"#[\w.-]+", value):
                    return False
                if key.rsplit("}", 1)[-1].lower().startswith("on"):
                    return False
            for value in values:
                if re.search(r"@import|\\", value, re.I):
                    return False
                if re.search(r"url\s*\(", re.sub(r"url\(\s*['\"]?#[\w.-]+['\"]?\s*\)", "", value, flags=re.I), re.I):
                    return False
        return True
    except (UnicodeError, ET.ParseError, ValueError):
        return False


def usable(path, roots=None):
    p = bounded(path, roots if roots is not None else (Path(path).parent,),
                MAX_FILE, (".png", ".svg"))
    if p is None:
        return None
    try:
        with p.open("rb") as stream:
            data = stream.read(MAX_FILE+1)
        if len(data) > MAX_FILE:
            return None
        return p if (png_dimensions(data) if p.suffix.lower() == ".png" else safe_svg(data)) else None
    except OSError:
        return None


def entries(directory, cap, root=None):
    try:
        if root is not None and not Path(directory).resolve().is_relative_to(Path(root).resolve()):
            return []
        with os.scandir(directory) as scan:
            result = list(islice(scan, cap + 1))
        # Fail closed rather than choose an arbitrary entry beyond the bound.
        return sorted((Path(item.path) for item in result), key=lambda p: p.name) if len(result) <= cap else []
    except (OSError, RuntimeError, ValueError):
        return []


def distance(px, size):
    return (px < size, abs(px - size))


def resolve_icon(name, root=Path("/usr/share"), size=152, *, extra=(), absolute_roots=None):
    """Explicit config paths, or hicolor/pixmaps only; no theme inheritance."""
    if not valid_icon(name) or name in BUILTIN_ICONS or name == "grid":
        return ""
    if name.startswith("/"):
        p = usable(Path(name), absolute_roots)
        return p.as_uri() if p else ""
    data_roots = (Path(root), *map(Path, extra))
    candidates = []
    stem = Path(name).stem if Path(name).suffix.lower() in (".png", ".svg") else name
    suffixes = (Path(name).suffix.lower(),) if name.lower().endswith((".png", ".svg")) else (".svg", ".png")
    for index, data in enumerate(data_roots):
        # Only the fixed package tree, no recursive directory enumeration.
        for directory in entries(data / "icons/hicolor", 256, data):
            if directory.name == "scalable":
                px = size
            else:
                match = re.fullmatch(r"([0-9]{1,4})x\1(?:@([1-4]))?", directory.name)
                if not match:
                    continue
                px = int(match[1]) * int(match[2] or 1)
            for suffix in suffixes:
                p = usable(directory / "apps" / (stem + suffix), (data,))
                if p is not None:
                    candidates.append((suffix != ".svg", *distance(px, size), index, str(p), p))
        for suffix in suffixes:
            p = usable(data / "pixmaps" / (stem + suffix), (data,))
            if p is not None:
                candidates.append((suffix != ".svg", True, 10000, index, str(p), p))
    return min(candidates)[-1].as_uri() if candidates else ""


def executable(command):
    if not isinstance(command, (list, tuple)) or not command or not isinstance(command[0], str):
        return ""
    name = Path(command[0]).name
    return "google-chrome" if name in {"google-chrome", "google-chrome-stable"} else (
        "chromium" if name in {"chromium", "chromium-browser"} else name)


def option(command, name):
    values = []
    for i, arg in enumerate(command[1:], 1):
        if not isinstance(arg, str):
            continue
        if arg.startswith(name + "="):
            values.append(arg[len(name)+1:])
        elif arg == name:
            values.append(command[i+1] if i+1 < len(command) and not command[i+1].startswith("--") else "")
    return values[0] if len(values) == 1 else ("" if values else None)


def web_target(command):
    if executable(command) not in {"google-chrome", "chromium"}:
        return None
    url, app_id = option(command, "--app"), option(command, "--app-id")
    if url is not None or app_id is not None:
        return (url, app_id)
    return None


def desktop_entry(path, root):
    p = bounded(path, (root,), MAX_DESKTOP, (".desktop",))
    if p is None:
        return None
    try:
        with p.open("rb") as stream:
            data = stream.read(MAX_DESKTOP+1)
        if len(data) > MAX_DESKTOP:
            return None
        section, values = None, {}
        for line in data.decode("utf-8").splitlines():
            if line.startswith("[") and line.endswith("]"):
                section = line
            elif section == "[Desktop Entry]" and "=" in line and not line.startswith("#"):
                key, value = line.split("=", 1)
                if key in {"Type", "Hidden", "Exec", "Icon"}:
                    if key in values:
                        return None
                    values[key] = value
        if values.get("Type") != "Application" or values.get("Hidden") == "true":
            return None
        # No shell expansion, no evaluation and no action-group Icon override.
        icon = values.get("Icon", "").replace("\\s", " ")
        if not valid_icon(icon) or "\\" in icon:
            return None
        command = shlex.split(values.get("Exec", ""))
        return command, icon
    except (OSError, UnicodeError, ValueError):
        return None


def desktop_candidates(app, data_roots, cache):
    command = app.get("command", [])
    exe = executable(command)
    if not exe:
        return
    target = web_target(command)
    preferred = [app.get("app_id", ""), exe, ALIASES.get(exe, "")]
    for data in data_roots:
        directory = data / "applications"
        direct = [directory / (name.removesuffix(".desktop") + ".desktop")
                  for name in dict.fromkeys(preferred) if isinstance(name, str) and SYSTEM_ICON.fullmatch(name)]
        # Prefer exact IDs. Read at most one bounded flat directory, and
        # parse each file at most once per icon_sources() call.
        def paths():
            yield from direct
            if directory not in cache:
                cache[directory] = [p for p in entries(directory, 512, data) if p.suffix == ".desktop"]
            yield from (p for p in cache[directory] if p not in direct)
        for p in paths():
            if p not in cache:
                cache[p] = desktop_entry(p, data)
            parsed = cache[p]
            if parsed is None:
                continue
            other, icon = parsed
            if executable(other) != exe or web_target(other) != target:
                continue
            if target is not None:
                # A web icon must be for the same app AND the same profile.
                if any(option(other, flag) != option(command, flag) for flag in
                       ("--user-data-dir", "--profile-directory")):
                    continue
            yield icon


def png_dimensions(data):
    if (not isinstance(data, bytes) or len(data) < 33 or len(data) > MAX_FILE or
            data[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"):
        return None
    w, h = struct.unpack(">II", data[16:24])
    return (w, h) if 0 < w <= 1024 and 0 < h <= 1024 else None


def profile_for(command, home):
    root = home / ".local/share/sklo-web/chrome"
    chosen = option(command, "--user-data-dir")
    # Only the dedicated profile. Do not inspect other browser profiles.
    if chosen is not None and Path(chosen) != root:
        return None
    if chosen is None:
        return None  # ordinary Chrome profiles are outside this task
    name = option(command, "--profile-directory")
    if name is None:
        name = "Default"
    if not re.fullmatch(r"Default|Profile [0-9]{1,4}", name):
        return None
    profile = root / name
    try:
        if root.resolve() != root or profile.resolve() != profile:
            return None
    except (OSError, RuntimeError):
        return None
    return profile


def cache_png(data, runtime):
    """Private runtime only; no writes to the Chrome profile or git tree."""
    if runtime is None or png_dimensions(data) is None:
        return ""
    runtime = Path(runtime)
    tmp = None
    try:
        def private(path):
            info = path.lstat()
            return (stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and
                    stat.S_IMODE(info.st_mode) == 0o700 and path.resolve() == path)
        if not private(runtime):
            return ""
        folder = runtime / "sklo-web-icons"
        folder.mkdir(mode=0o700, exist_ok=True)
        if not private(folder):
            return ""
        digest = hashlib.sha256(data).hexdigest()
        path = folder / (digest + ".png")
        # Bounded private cache: never grow without limit during shell restarts.
        if not path.exists():
            with os.scandir(folder) as scan:
                if sum(1 for _ in islice(scan, 64)) >= 64:
                    return ""
        fd, tmp = tempfile.mkstemp(prefix=".icon-", dir=folder)
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
        os.replace(tmp, path)
        tmp = None
        return path.as_uri()
    except (OSError, RuntimeError, ValueError):
        return ""
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def chrome_icon(command, home, runtime, size):
    target = web_target(command)
    if target is None:
        return ""
    profile = profile_for(command, home)
    if profile is None:
        return ""
    url, app_id = target
    if app_id and re.fullmatch(r"[a-p]{32}", app_id) and url is None:
        folder = profile / "Web Applications/Manifest Resources" / app_id
        candidates = []
        for name in ("Icons", "Icons Maskable"):
            for path in entries(folder / name, 64, profile):
                if not re.fullmatch(r"[0-9]{1,4}\.png", path.name):
                    continue
                p = usable(path, (profile,))
                if p is None:
                    continue
                try:
                    with p.open('rb') as stream:
                        data = stream.read(MAX_FILE+1)
                    dims = png_dimensions(data)
                    if dims:
                        candidates.append((name != "Icons", *distance(min(dims), size), str(p), p))
                except OSError:
                    continue
        return min(candidates)[-1].as_uri() if candidates else ""
    if not url or app_id is not None or len(url) > 2048:
        return ""
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            return ""
        exact = parsed._replace(fragment="", path=parsed.path or "/").geturl()
        db = bounded(profile / "Favicons", (profile,), MAX_DATABASE)
        if db is None or db != profile / "Favicons":
            return ""
        # Immutable snapshot: no locks/sidecar writes; pending WAL entries may be absent.
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=0.1)) as conn:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("PRAGMA trusted_schema=OFF")
            deadline = time.monotonic() + 0.15
            conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            rows = conn.execute("""SELECT b.image_data FROM icon_mapping AS m
                JOIN favicon_bitmaps AS b ON b.icon_id=m.icon_id
                WHERE m.page_url=? AND length(b.image_data) BETWEEN 33 AND ?
                  AND b.width BETWEEN 1 AND 1024 AND b.height BETWEEN 1 AND 1024
                ORDER BY min(b.width,b.height) < ?, abs(min(b.width,b.height)-?), b.id
                LIMIT 8""", (exact, MAX_FILE, size, size))
            for (data,) in rows:
                if png_dimensions(data):
                    return cache_png(data, runtime)
    except (OSError, ValueError, sqlite3.Error):
        pass
    return ""


def resolve_app(app, root=Path("/usr/share"), *, home=None, runtime=None, size=152, desktop_cache=None):
    home = Path.home() if home is None else Path(home)
    desktop_cache = {} if desktop_cache is None else desktop_cache
    root = Path(root)
    local = home / ".local/share"
    if app.get("app_id") in BUILTIN_IDS or app.get("name", "").strip().casefold() == "налаштування":
        return ""
    icon = app.get("icon", "")
    explicit = resolve_icon(icon, root, size, extra=(local,))
    if explicit:
        return explicit
    command = app.get("command", [])
    for candidate in desktop_candidates(app, (root, local), desktop_cache):
        result = resolve_icon(candidate, root, size, extra=(local,), absolute_roots=(root, local))
        if result:
            return result
    # Do not mistake the ordinary Chrome icon for an --app website icon.
    if web_target(command) is not None:
        return chrome_icon(command, home, runtime, size)
    exe = executable(command)
    for name in dict.fromkeys((app.get("app_id", ""), exe, ALIASES.get(exe, ""))):
        if isinstance(name, str) and SYSTEM_ICON.fullmatch(name):
            result = resolve_icon(name, root, size, extra=(local,))
            if result:
                return result
    return ""


def icon_sources(config, *, root=Path("/usr/share"), home=None, runtime=None):
    if runtime is None:
        runtime = os.environ.get("XDG_RUNTIME_DIR") or None
    result, seen, desktop_cache = {}, set(), {}
    # The canonical apps entry wins over its Dock copy; one identity per app.
    for app in config["apps"] + config["dock"]["apps"]:
        key = "app:" + app["app_id"] if app.get("app_id") else app["icon"]
        if key in seen:
            continue
        seen.add(key)
        source = resolve_app(app, root, home=home, runtime=runtime, desktop_cache=desktop_cache)
        if source:
            result[key] = source
    return result
