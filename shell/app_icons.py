# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded local application icon resolution. Never launch a desktop entry."""
from pathlib import Path
import fcntl
import hashlib
import os
import re
import sqlite3
import stat
import struct
import tempfile
import time
import xml.etree.ElementTree as ET
from contextlib import closing, contextmanager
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
ALIASES = {"keepassxc": "org.keepassxc.KeePassXC"}
MIN_FAVICON_PX = 64
MIN_QTERMINAL_PACKAGE_PX = 96
MAX_WEB_CACHE = 64
MAX_SVG_DIMENSION = 4096
MAX_SVG_USES = 32
SVG_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
SVG_LENGTH = re.compile(rf"({SVG_NUMBER})(px|%|in|cm|mm|pt|pc|em|ex)?")
SVG_UNIT_SCALE = {"in": 96, "cm": 96 / 2.54, "mm": 96 / 25.4, "pt": 96 / 72,
                  "pc": 16, "em": 16, "ex": 16}
SVG_FRAGMENT = r"#[\w.-]+"
SVG_LOCAL_URL = re.compile(rf"""url\(\s*(['"]?){SVG_FRAGMENT}\1\s*\)""", re.I)
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
CACHE_FILE = re.compile(r"[0-9a-f]{64}\.png")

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


@contextmanager
def open_local(path, roots, limit, suffixes=None, *, follow=True):
    """Resolve permitted aliases and validate the opened regular file."""
    path = Path(path)
    resolved = path.resolve(strict=True)
    if (not any(resolved.is_relative_to(Path(root).resolve()) for root in roots) or
            (not follow and resolved != path) or
            (suffixes is not None and resolved.suffix.lower() not in suffixes)):
        raise ValueError("File outside icon source")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(resolved, flags), "rb", buffering=0) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError("Invalid icon source file")
        yield resolved, stream, info


def svg_geometry(key, value):
    if key in {"width", "height"}:
        match = SVG_LENGTH.fullmatch(value.strip())
        return (match is not None and
                0 <= float(match[1]) * SVG_UNIT_SCALE.get(match[2], 1) <= MAX_SVG_DIMENSION)
    if key == "viewBox":
        fields = re.fullmatch(rf"\s*({SVG_NUMBER})(?:\s*,\s*|\s+)({SVG_NUMBER})"
                              rf"(?:\s*,\s*|\s+)({SVG_NUMBER})(?:\s*,\s*|\s+)"
                              rf"({SVG_NUMBER})\s*", value)
        if fields is None:
            return False
        x, y, width, height = map(float, fields.groups())
        return (abs(x) <= MAX_SVG_DIMENSION and abs(y) <= MAX_SVG_DIMENSION and
                0 < width <= MAX_SVG_DIMENSION and 0 < height <= MAX_SVG_DIMENSION)
    return True


def safe_svg(data):
    # SVG from local packages is still data: no active/external references.
    try:
        text = data.decode("utf-8-sig")
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)|<\?xml-stylesheet", text, re.I):
            return False
        root = ET.fromstring(text)
        if root.tag != "{http://www.w3.org/2000/svg}svg":
            return False
        ids, parents, uses = {}, {}, []
        for i, element in enumerate(root.iter()):
            tag = element.tag.rsplit("}", 1)[-1].lower()
            if i >= 4096 or tag in {"script", "foreignobject", "image", "filter"} or tag.startswith("fe"):
                return False
            ident = element.get("id")
            if ident is not None:
                if ident in ids:
                    return False
                ids[ident] = element
            parents.update((child, element) for child in element)
            if tag == "use":
                uses.append(element)
                if len(uses) > MAX_SVG_USES:
                    return False
            values = list(element.attrib.values())
            if tag == "style":
                values.append("".join(element.itertext()))
            for key, value in element.attrib.items():
                key = key.rsplit("}", 1)[-1]
                if (key.lower().startswith("on") or not svg_geometry(key, value) or
                        (key.lower() == "href" and not re.fullmatch(SVG_FRAGMENT, value))):
                    return False
            for value in values:
                if re.search(r"@import|\\", value, re.I):
                    return False
                if re.search(r"url\s*\(", SVG_LOCAL_URL.sub("", value), re.I):
                    return False
        contains_use = set()
        for use in uses:
            ancestor = use
            while ancestor is not None and ancestor not in contains_use:
                contains_use.add(ancestor)
                ancestor = parents.get(ancestor)
        return all(ids.get(value[1:]) not in contains_use for use in uses
                   for key, value in use.attrib.items() if key.rsplit("}", 1)[-1].lower() == "href")
    except (UnicodeError, ET.ParseError, ValueError):
        return False


def image_info(path, roots, min_raster=1):
    """Return the validated path and, for PNG, dimensions from the header."""
    try:
        with open_local(path, roots, MAX_FILE, (".png", ".svg")) as (resolved, stream, info):
            if resolved.suffix.lower() == ".png":
                dims = png_dimensions(stream.read(24), file_size=info.st_size)
                if dims and min(dims) >= min_raster:
                    return resolved, dims
            else:
                data = stream.read(MAX_FILE + 1)
                if len(data) <= MAX_FILE and safe_svg(data):
                    return resolved, None
    except (OSError, RuntimeError, ValueError):
        pass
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


def resolve_icon(name, root=Path("/usr/share"), size=152, *, extra=(), absolute_roots=None,
                 hicolor_cache=None, min_raster=1):
    """Explicit config paths, or hicolor/pixmaps only; no theme inheritance."""
    if not valid_icon(name) or name in BUILTIN_ICONS or name == "grid":
        return ""
    if name.startswith("/"):
        roots = absolute_roots if absolute_roots is not None else (Path(name).parent,)
        image = image_info(name, roots, min_raster)
        return image[0].as_uri() if image else ""
    hicolor_cache = {} if hicolor_cache is None else hicolor_cache
    candidates = []
    suffix = Path(name).suffix.lower()
    stem, suffixes = (Path(name).stem, (suffix,)) if suffix in (".png", ".svg") else (name, (".svg", ".png"))
    for index, data in enumerate((Path(root), *map(Path, extra))):
        if data not in hicolor_cache:
            hicolor_cache[data] = entries(data / "icons/hicolor", 256, data)
        for directory in hicolor_cache[data]:
            if directory.name == "scalable":
                px = size
            else:
                match = re.fullmatch(r"([0-9]{1,4})x\1(?:@([1-4]))?", directory.name)
                if not match:
                    continue
                px = int(match[1]) * int(match[2] or 1)
            for suffix in suffixes:
                path = directory / "apps" / (stem + suffix)
                candidates.append((suffix != ".svg", *distance(px, size), index, path, data))
        for suffix in suffixes:
            path = data / "pixmaps" / (stem + suffix)
            candidates.append((suffix != ".svg", True, 10000, index, path, data))
    for *_, path, data in sorted(candidates):
        image = image_info(path, (data,), min_raster)
        if image:
            return image[0].as_uri()
    return ""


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
            next_arg = command[i + 1] if i + 1 < len(command) else None
            values.append(next_arg if isinstance(next_arg, str) and not next_arg.startswith("--") else "")
    return values[0] if len(values) == 1 else ("" if values else None)


def web_target(command):
    if executable(command) not in {"google-chrome", "chromium"}:
        return None
    url, app_id = option(command, "--app"), option(command, "--app-id")
    if url is not None or app_id is not None:
        return (url, app_id)
    return None


DESKTOP_ESCAPE = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}
DESKTOP_QUOTED_ESCAPE = re.compile(r'\\(["\\\x60$])')
DESKTOP_ARG = re.compile(r"""(?:"((?:[^"\\\x60$]|\\["\\\x60$])*)"|([^\s"'\\\x60$><~|&;*?#()]+))(?=\s|$)""")


def desktop_command(value):
    """Parse Exec argument quoting after Desktop Entry string unescaping."""
    value = re.sub(r"\\([sntr\\])", lambda m: DESKTOP_ESCAPE[m[1]], value).lstrip()
    args = []
    while value:
        match = DESKTOP_ARG.match(value)
        if match is None:
            return []
        args.append(match[2] if match[1] is None else DESKTOP_QUOTED_ESCAPE.sub(r"\1", match[1]))
        value = value[match.end():].lstrip()
    return args


def desktop_entry(path, root):
    try:
        with open_local(path, (root,), MAX_DESKTOP, (".desktop",)) as (_, stream, _):
            data = stream.read(MAX_DESKTOP + 1)
        if len(data) > MAX_DESKTOP:
            return None
        section, values = None, {}
        for line in data.decode("utf-8-sig").splitlines():
            line = line.strip()
            if line.startswith("[") and line.endswith("]"):
                section = line
            elif section == "[Desktop Entry]" and "=" in line and not line.startswith("#"):
                key, value = (part.strip() for part in line.split("=", 1))
                if key in {"Type", "Hidden", "Exec", "Icon"}:
                    if key in values:
                        return None
                    values[key] = value
        if values.get("Type") != "Application" or values.get("Hidden") == "true":
            return None
        icon = values.get("Icon", "").replace("\\s", " ")
        if not valid_icon(icon) or "\\" in icon:
            return None
        return desktop_command(values.get("Exec", "")), icon
    except (OSError, RuntimeError, ValueError):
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


def png_dimensions(data, *, file_size=None):
    if not isinstance(data, bytes):
        return None
    size = len(data) if file_size is None else file_size
    if len(data) < 24 or not 33 <= size <= MAX_FILE or data[:16] != PNG_HEADER:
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


def private_directory(path):
    info = path.lstat()
    return (stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and
            stat.S_IMODE(info.st_mode) == 0o700 and path.resolve() == path)


@contextmanager
def locked_cache(runtime, *, create=False):
    if runtime is None or not private_directory(Path(runtime)):
        raise ValueError("Invalid runtime directory")
    folder = Path(runtime) / "sklo-web-icons"
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    if not private_directory(folder):
        raise ValueError("Invalid icon cache directory")
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield folder
    finally:
        os.close(fd)


def cache_png(data, runtime, *, keep=()):
    """Store a favicon atomically in private runtime."""
    if png_dimensions(data) is None:
        return ""
    try:
        with locked_cache(runtime, create=True) as folder:
            path = folder / (hashlib.sha256(data).hexdigest() + ".png")
            cached = [p for p in folder.iterdir() if CACHE_FILE.fullmatch(p.name)]
            if path not in cached and len(cached) >= MAX_WEB_CACHE:
                stale = [p for p in cached if p.as_uri() not in keep]
                needed = len(cached) - MAX_WEB_CACHE + 1
                if len(stale) < needed:
                    return ""
                for victim in sorted(stale, key=lambda p: p.lstat().st_mtime_ns)[:needed]:
                    victim.unlink(missing_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".icon-", dir=folder)
            try:
                with os.fdopen(fd, "wb") as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    stream.write(data)
                os.replace(tmp, path)
            finally:
                Path(tmp).unlink(missing_ok=True)
            return path.as_uri()
    except (OSError, RuntimeError, ValueError):
        return ""


def prune_cache(runtime, keep):
    try:
        with locked_cache(runtime) as folder:
            for path in folder.iterdir():
                if path.name.startswith(".icon-") or (
                        CACHE_FILE.fullmatch(path.name) and path.as_uri() not in keep):
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass
    except (OSError, RuntimeError, ValueError):
        pass


def manifest_icon(profile, app_id, size):
    folder = profile / "Web Applications/Manifest Resources" / app_id
    for name in ("Icons", "Icons Maskable"):
        candidates = []
        for path in entries(folder / name, 64, profile):
            if not re.fullmatch(r"[0-9]{1,4}\.png", path.name):
                continue
            image = image_info(path, (profile,))
            if image and image[1]:
                resolved, dims = image
                candidates.append((*distance(min(dims), size), resolved))
        if candidates:
            return min(candidates)[-1].as_uri()
    return ""


def snapshot_favicons(profile, snapshot):
    """Copy a stable rollback database under SQLite's POSIX lock bytes."""
    with open_local(profile / "Favicons", (profile,), MAX_DATABASE, follow=False) as (_, source, _):
        # Shared locks over the pending, reserved and shared bytes exclude writers
        # and journal recovery for the duration of this bounded copy.
        fcntl.lockf(source.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB, 512, 0x40000000)
        size = os.fstat(source.fileno()).st_size
        header = source.read(100)
        if (not 100 <= size <= MAX_DATABASE or len(header) != 100 or
                header[:16] != b"SQLite format 3\0" or header[18:20] != b"\x01\x01"):
            return False
        # A nonzero journal header may require recovery. Leave it to Chrome.
        journal = profile / "Favicons-journal"
        try:
            if journal.lstat().st_size:
                with open_local(journal, (profile,), MAX_DATABASE, follow=False) as (_, stream, _):
                    if any(stream.read(8)):
                        return False
        except FileNotFoundError:
            pass
        with snapshot.open("xb") as target:
            target.write(header)
            remaining = size - len(header)
            while remaining:
                chunk = source.read(min(remaining, 256 * 1024))
                if not chunk:
                    return False
                target.write(chunk)
                remaining -= len(chunk)
        return True


def favicon_data(profile, runtime, url, size):
    if runtime is None or not private_directory(Path(runtime)):
        return None
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return None
    exact = parsed._replace(fragment="", path=parsed.path or "/").geturl()
    for attempt in range(2):
        try:
            with tempfile.TemporaryDirectory(prefix="sklo-favicons-", dir=runtime) as directory:
                db = Path(directory) / "Favicons"
                if not snapshot_favicons(profile, db):
                    return None
                with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.025)) as conn:
                    conn.execute("PRAGMA query_only=ON")
                    conn.execute("PRAGMA trusted_schema=OFF")
                    deadline = time.monotonic() + 0.15
                    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
                    rows = conn.execute("""SELECT b.image_data FROM icon_mapping AS m
                        JOIN favicon_bitmaps AS b ON b.icon_id=m.icon_id
                        WHERE m.page_url=? AND length(b.image_data) BETWEEN 33 AND ?
                          AND b.width BETWEEN ? AND 1024 AND b.height BETWEEN ? AND 1024
                        ORDER BY min(b.width,b.height) < ?, abs(min(b.width,b.height)-?), b.id
                        LIMIT 8""", (exact, MAX_FILE, MIN_FAVICON_PX, MIN_FAVICON_PX, size, size))
                    for (data,) in rows:
                        dims = png_dimensions(data)
                        if dims and min(dims) >= MIN_FAVICON_PX:
                            return data
        except (BlockingIOError, sqlite3.DatabaseError):
            if attempt == 0:
                time.sleep(0.025)
        else:
            return None
    return None


def chrome_icon(command, home, runtime, size, *, keep=()):
    target = web_target(command)
    if target is None:
        return ""
    profile = profile_for(command, home)
    if profile is None:
        return ""
    url, app_id = target
    if app_id is not None:
        if not re.fullmatch(r"[a-p]{32}", app_id):
            return ""
        manifest = manifest_icon(profile, app_id, size)
        if manifest:
            return manifest
    if not url or len(url) > 2048:
        return ""
    try:
        data = favicon_data(profile, runtime, url, size)
        return cache_png(data, runtime, keep=keep) if data else ""
    except (OSError, RuntimeError, ValueError):
        return ""


def resolve_app(app, root=Path("/usr/share"), *, home=None, runtime=None, size=152,
                desktop_cache=None, hicolor_cache=None, keep=()):
    home = Path.home() if home is None else Path(home)
    desktop_cache = {} if desktop_cache is None else desktop_cache
    hicolor_cache = {} if hicolor_cache is None else hicolor_cache
    root = Path(root)
    local = home / ".local/share"
    if app.get("app_id") in BUILTIN_IDS or app.get("name", "").strip().casefold() == "налаштування":
        return ""
    command = app.get("command", [])
    exe = executable(command)
    min_raster = MIN_QTERMINAL_PACKAGE_PX if exe == "qterminal" else 1
    checked = set()

    def lookup(name, *, desktop=False):
        if not valid_icon(name):
            return ""
        # Absolute desktop paths have a narrower trust boundary.
        key = (name, desktop and name.startswith("/"))
        if key in checked:
            return ""
        checked.add(key)
        return resolve_icon(name, root, size, extra=(local,), hicolor_cache=hicolor_cache,
                            absolute_roots=(root, local) if desktop else None,
                            min_raster=1 if name.startswith("/") and not desktop else min_raster)

    explicit = lookup(app.get("icon", ""))
    if explicit:
        return explicit
    web = web_target(command) is not None
    if web:
        source = chrome_icon(command, home, runtime, size, keep=keep)
        if source:
            return source
    for name in desktop_candidates(app, (root, local), desktop_cache):
        source = lookup(name, desktop=True)
        if source:
            return source
    # An ordinary Chrome icon does not identify a website.
    if not web:
        for name in (app.get("app_id", ""), exe, ALIASES.get(exe, "")):
            if isinstance(name, str) and SYSTEM_ICON.fullmatch(name):
                source = lookup(name)
                if source:
                    return source
    return ""


def icon_sources(config, *, root=Path("/usr/share"), home=None, runtime=None):
    if runtime is None:
        runtime = os.environ.get("XDG_RUNTIME_DIR") or None
    result, seen, desktop_cache, hicolor_cache = {}, set(), {}, {}
    # The canonical apps entry wins over its Dock copy; one identity per app.
    for app in config["apps"] + config["dock"]["apps"]:
        key = "app:" + app["app_id"] if app.get("app_id") else app["icon"]
        if key in seen:
            continue
        seen.add(key)
        source = resolve_app(app, root, home=home, runtime=runtime, desktop_cache=desktop_cache,
                             hicolor_cache=hicolor_cache, keep=result.values())
        if source:
            result[key] = source
    prune_cache(runtime, result.values())
    return result
