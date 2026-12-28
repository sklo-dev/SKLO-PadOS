# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded local application icon resolution. Never launch a desktop entry."""
from pathlib import Path
import os
import re
import stat
import struct
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from itertools import islice

BUILTIN_ICONS = frozenset({"house", "sunburst", "prompt", "shield", "server",
                           "remote", "layers", "folder", "compass", "gear",
                           "sklo-notes", "sklo-calculator", "sklo-converter", "sklo-clock", "sklo-video",
                           "sklo-stopwatch", "sklo-timer", "sklo-alarm", "sklo-calendar", "sklo-reminders", "sklo-merge", "sklo-mines", "sklo-cards", "sklo-snake", "sklo-scanner", "sklo-vault", "sklo-viewer"})
BUILTIN_IDS = frozenset({"sklo-settings", "sklo-notes", "sklo-calculator", "sklo-converter", "sklo-clock",
                         "design-Налаштування", "sklo-files", "sklo-stopwatch", "sklo-timer",
                         "sklo-alarm", "sklo-terminal", "sklo-calendar", "sklo-reminders",
                         "sklo-merge", "sklo-mines", "sklo-cards", "sklo-snake", "sklo-scanner", "sklo-vault", "sklo-viewer"})
SYSTEM_ICON = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
MAX_FILE = 512 * 1024
MAX_DESKTOP = 64 * 1024
ALIASES = {"keepassxc": "org.keepassxc.KeePassXC"}
MAX_SVG_DIMENSION = 4096
MAX_SVG_USES = 32
SVG_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
SVG_LENGTH = re.compile(rf"({SVG_NUMBER})(px|%|in|cm|mm|pt|pc|em|ex)?", re.I)
SVG_UNIT_SCALE = {"in": 96, "cm": 96 / 2.54, "mm": 96 / 25.4, "pt": 96 / 72,
                  "pc": 16, "em": 16, "ex": 16}
SVG_FRAGMENT = r"#[\w.-]+"
SVG_LOCAL_URL = re.compile(rf"""url\(\s*(['"]?){SVG_FRAGMENT}\1\s*\)""", re.I)
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"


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
def open_local(path, roots, limit, suffixes):
    """Resolve permitted aliases and validate the opened regular file."""
    path = Path(path)
    resolved = path.resolve(strict=True)
    if (not any(resolved.is_relative_to(Path(root).resolve()) for root in roots) or
            resolved.suffix.lower() not in suffixes):
        raise ValueError("File outside icon source")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(resolved, flags), "rb", buffering=0) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError("Invalid icon source file")
        yield resolved, stream, info


def svg_geometry(key, value):
    if key in {"width", "height"}:
        value = value.strip()
        if value.lower() == "auto":
            return True
        match = SVG_LENGTH.fullmatch(value)
        if match is None:
            return False
        unit = (match[2] or "").lower()
        return 0 <= float(match[1]) * SVG_UNIT_SCALE.get(unit, 1) <= MAX_SVG_DIMENSION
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
        if (root.tag != "{http://www.w3.org/2000/svg}svg" or
                not all(svg_geometry(key, value) for key, value in root.attrib.items())):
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
                if (key.lower().startswith("on") or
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


def is_web_app(command):
    return (executable(command) in {"google-chrome", "chromium"} and
            any(option(command, flag) is not None for flag in ("--app-id", "--app")))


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
            if executable(other) == exe and not is_web_app(other):
                yield icon


def png_dimensions(data, *, file_size):
    if len(data) < 24 or file_size < 33 or data[:16] != PNG_HEADER:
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


def chrome_icon(command, home, size):
    app_id = option(command, "--app-id")
    if not app_id or not re.fullmatch(r"[a-p]{32}", app_id):
        return ""
    profile = profile_for(command, home)
    return manifest_icon(profile, app_id, size) if profile is not None else ""


def resolve_app(app, root=Path("/usr/share"), *, home=None, size=152,
                desktop_cache=None, hicolor_cache=None):
    home = Path.home() if home is None else Path(home)
    desktop_cache = {} if desktop_cache is None else desktop_cache
    hicolor_cache = {} if hicolor_cache is None else hicolor_cache
    root = Path(root)
    local = home / ".local/share"
    if app.get("app_id") in BUILTIN_IDS or app.get("name", "").strip().casefold() == "налаштування":
        return ""
    command = app.get("command", [])
    exe = executable(command)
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
                            min_raster=1)

    explicit = lookup(app.get("icon", ""))
    if explicit:
        return explicit
    if is_web_app(command):
        return chrome_icon(command, home, size)
    for name in desktop_candidates(app, (root, local), desktop_cache):
        source = lookup(name, desktop=True)
        if source:
            return source
    for name in (app.get("app_id", ""), exe, ALIASES.get(exe, "")):
        if isinstance(name, str) and SYSTEM_ICON.fullmatch(name):
            source = lookup(name)
            if source:
                return source
    return ""


def icon_sources(config, *, root=Path("/usr/share"), home=None):
    result, seen, desktop_cache, hicolor_cache = {}, set(), {}, {}
    # The canonical apps entry wins over its Dock copy; one identity per app.
    for app in config["apps"] + config["dock"]["apps"]:
        key = "app:" + app["app_id"] if app.get("app_id") else app["icon"]
        if key in seen:
            continue
        seen.add(key)
        source = resolve_app(app, root, home=home, desktop_cache=desktop_cache,
                             hicolor_cache=hicolor_cache)
        if source:
            result[key] = source
    return result
