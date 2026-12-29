# SPDX-License-Identifier: GPL-2.0-or-later
"""Strict local configuration, memory samples, workspace eligibility and LRU."""
import json
import math
import os
import re
import stat

DEFAULTS = {
    "interval_s": 3, "cooldown_s": 15, "grace_s": 10,
    "available_mib": 200, "recover_margin_mib": 100,
    "swap_free_percent": 10, "swap_recover_percent": 20,
    "psi_some": 20, "psi_some_recover": 10,
    "psi_full": 10, "psi_full_recover": 5,
    "whitelist": ["python3", "squeekboard"],
    "sigterm_app_ids": [], "notify": True,
    "reclaim_enabled": True, "reclaim_after_s": 180, "reclaim_repeat_s": 300,
    "reclaim_percent": 50, "reclaim_max_mib": 128, "session_low_mib": 400,
    "reclaim_resume_s": 30, "reclaim_exclude": [],
    "reclaim_global_interval_s": 60, "reclaim_budget_mib": 256,
}
BOUNDS = {
    "interval_s": (1, 60), "cooldown_s": (15, 3600), "grace_s": (10, 300),
    "available_mib": (64, 512), "recover_margin_mib": (32, 512),
    "swap_free_percent": (1, 99), "swap_recover_percent": (2, 100),
    "psi_some": (1, 100), "psi_some_recover": (0, 99),
    "psi_full": (1, 100), "psi_full_recover": (0, 99),
    "reclaim_after_s": (180, 86400), "reclaim_repeat_s": (300, 86400),
    "reclaim_percent": (1, 50), "reclaim_max_mib": (1, 128),
    "reclaim_global_interval_s": (60, 1800), "reclaim_budget_mib": (1, 256),
    "session_low_mib": (0, 768), "reclaim_resume_s": (30, 600),
}
PROTECTED = frozenset(("python3", "sklo-shell", "squeekboard", "sm.puri.squeekboard",
                       "sm.puri.osk0", "org.gnome.squeekboard"))
APP_ID = re.compile(r"[A-Za-z0-9._-]{1,128}\Z")
NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?\Z")
MAX_NODES = 4096


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def invalid_constant(_):
    raise ValueError("nonfinite JSON")


def decode(data):
    return json.loads(data, object_pairs_hook=pairs, parse_constant=invalid_constant)


def read_small(path, limit, *, dir_fd=None, uid=None, mode=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                 dir_fd=dir_fd)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("not a regular file")
        if uid is not None and info.st_uid != uid:
            raise ValueError("owner")
        if mode is not None and stat.S_IMODE(info.st_mode) != mode:
            raise ValueError("permissions")
        value = stream.read(limit + 1)
    if len(value) > limit:
        raise ValueError("size")
    return value


def validate_config(obj):
    if type(obj) is not dict or not obj.keys() <= DEFAULTS.keys():
        raise ValueError("config keys")
    cfg = {**DEFAULTS, **obj}
    for key, (low, high) in BOUNDS.items():
        value = cfg[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError("threshold")
    for low, high in (("swap_free_percent", "swap_recover_percent"),
                      ("psi_some_recover", "psi_some"), ("psi_full_recover", "psi_full")):
        if cfg[low] >= cfg[high]:
            raise ValueError("hysteresis")
    if any(type(cfg[key]) is not bool for key in ("notify", "reclaim_enabled")):
        raise ValueError("notify")
    for key in ("whitelist", "sigterm_app_ids", "reclaim_exclude"):
        values = cfg[key]
        if (type(values) is not list or len(values) > 128 or
                any(type(v) is not str or APP_ID.fullmatch(v) is None for v in values)):
            raise ValueError("application list")
        normalized = [v.casefold() for v in values]
        if len(set(normalized)) != len(normalized):
            raise ValueError("duplicate application")
        cfg[key] = frozenset(normalized)
    return cfg


def load_config(path):
    return validate_config(decode(read_small(path, 8192)))


def user_preferences(path, cfg, uid=None):
    """Missing file uses defaults; corrupt/unsafe file disables the killer."""
    uid = os.getuid() if uid is None else uid
    path = os.fspath(path)
    directory, name = os.path.split(path)
    default = {"enabled": True, "available_mib": cfg["available_mib"]}
    disabled = {**default, "enabled": False}
    try:
        try:
            fd = os.open(directory or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except FileNotFoundError:
            return default, "missing"
        try:
            info = os.fstat(fd)
            if info.st_uid != uid or stat.S_IMODE(info.st_mode) & 0o022:
                raise ValueError("unsafe directory")
            try:
                data = read_small(name, 4096, dir_fd=fd, uid=uid, mode=0o600)
            except FileNotFoundError:
                return default, "missing"
        finally:
            os.close(fd)
        obj = decode(data)
        if (type(obj) is not dict or obj.keys() != default.keys()
                or type(obj["enabled"]) is not bool or type(obj["available_mib"]) is not int
                or not 64 <= obj["available_mib"] <= 512):
            raise ValueError("user config")
        return obj, "valid"
    except (OSError, ValueError, RecursionError):
        return disabled, "invalid"


class Memory:
    __slots__ = ("available_kib", "swap_total_kib", "swap_free_kib", "some", "full")

    def __init__(self, available, total, free, some, full):
        self.available_kib, self.swap_total_kib, self.swap_free_kib = available, total, free
        self.some, self.full = some, full

    @property
    def swap_percent(self):
        # No configured swap means no swap reserve.
        return 100 * self.swap_free_kib / self.swap_total_kib if self.swap_total_kib else 0.0

    def summary(self):
        return (f"MemAvailable={self.available_kib/1024:.1f} MiB; "
                f"swap вільно={self.swap_free_kib/1024:.1f}/{self.swap_total_kib/1024:.1f} MiB "
                f"({self.swap_percent:.1f}%); PSI some={self.some:.2f}%, full={self.full:.2f}%")


def read_memory(proc="/proc"):
    proc = os.fspath(proc)
    values = {}
    for line in read_small(os.path.join(proc,"meminfo"), 65536).decode("ascii").splitlines():
        key, sep, body = line.partition(":")
        if key not in ("MemAvailable", "SwapTotal", "SwapFree"):
            continue
        fields = body.split()
        if (not sep or key in values or len(fields) != 2 or fields[1] != "kB"
                or not fields[0].isascii() or not fields[0].isdecimal()
                or len(fields[0]) > 20):
            raise ValueError("meminfo")
        values[key] = int(fields[0])
        if values[key] > 2**64 - 1:
            raise ValueError("meminfo range")
    if set(values) != {"MemAvailable", "SwapTotal", "SwapFree"} or values["SwapFree"] > values["SwapTotal"]:
        raise ValueError("meminfo")
    psi = {}
    for line in read_small(os.path.join(proc,"pressure/memory"), 4096).decode("ascii").splitlines():
        fields = line.split()
        if not fields or fields[0] not in ("some", "full"):
            continue
        averages = [part[6:] for part in fields[1:] if part.startswith("avg10=")]
        if (fields[0] in psi or len(averages) != 1
                or NUMBER.fullmatch(averages[0]) is None):
            raise ValueError("PSI")
        value = float(averages[0])
        if not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError("PSI")
        psi[fields[0]] = value
    if set(psi) != {"some", "full"}:
        raise ValueError("PSI")
    return Memory(values["MemAvailable"], values["SwapTotal"], values["SwapFree"],
                  psi["some"], psi["full"])


class Pressure:
    def __init__(self):
        self.reset()

    def reset(self):
        self.mem_swap_active = False
        self.psi_some_active = False
        self.psi_full_active = False

    @property
    def active(self):
        return any((self.mem_swap_active, self.psi_some_active, self.psi_full_active))

    def update(self, memory, cfg, available_mib):
        swap_limit = cfg["swap_free_percent"]
        if self.mem_swap_active:
            available_mib += cfg["recover_margin_mib"]
            swap_limit = cfg["swap_recover_percent"]
        self.mem_swap_active = (memory.available_kib < available_mib * 1024
                                and memory.swap_percent < swap_limit)
        some_limit = cfg["psi_some_recover"] if self.psi_some_active else cfg["psi_some"]
        full_limit = cfg["psi_full_recover"] if self.psi_full_active else cfg["psi_full"]
        self.psi_some_active = memory.some > some_limit
        self.psi_full_active = memory.full > full_limit
        return self.active


def valid_id(value):
    return type(value) is int and 0 < value <= 2**64 - 1


def valid_pid(value):
    return type(value) is int and 1 < value <= 2**31 - 1


def workspace_state(data):
    if type(data) is not list or not 0 < len(data) <= MAX_NODES:
        raise ValueError("workspaces")
    result = {}
    for item in data:
        if type(item) is not dict:
            raise ValueError("workspace")
        name, visible, focused = (item.get(k) for k in ("name", "visible", "focused"))
        if (type(name) is not str or not name or len(name) > 512 or name in result
                or type(visible) is not bool or type(focused) is not bool or (focused and not visible)):
            raise ValueError("workspace")
        result[name] = (visible, focused)
    if sum(focused for _, focused in result.values()) != 1:
        raise ValueError("ambiguous focus")
    return result


class Window:
    __slots__ = ("id", "app", "pid", "workspace", "shell", "unsafe", "focused")

    def __init__(self, node, workspace, unsafe):
        self.id = node.get("id")
        self.app = node.get("app_id")
        self.pid = node.get("pid")
        self.workspace = workspace
        self.shell = node.get("shell")
        self.unsafe = unsafe
        self.focused = node.get("focused") is True

    @property
    def identity(self):
        return self.id, self.app, self.pid, self.shell, self.workspace

    @property
    def label(self):
        # No page title, URL, command line or unvalidated string.
        return self.app if type(self.app) is str and APP_ID.fullmatch(self.app) else "невідома програма"


class Snapshot:
    def __init__(self, workspaces, tree):
        self.workspaces = workspaces
        self.windows = {}
        self.focused = set()
        self.seen_workspaces = set()
        if type(tree) is not dict or tree.get("type") != "root":
            raise ValueError("tree")
        stack = [(tree, None, False, 0)]
        count = 0
        while stack:
            node, workspace, unsafe, depth = stack.pop()
            count += 1
            if type(node) is not dict or count > MAX_NODES or depth > 64:
                raise ValueError("tree")
            if node.get("type") == "workspace":
                workspace = node.get("name")
                if type(workspace) is not str or workspace in self.seen_workspaces:
                    raise ValueError("workspace")
                self.seen_workspaces.add(workspace)
            if any(key in node and type(node[key]) is not bool for key in ("sticky","focused")):
                raise ValueError("invalid window flags")
            unsafe = (unsafe or node.get("sticky") is True or
                      node.get("fullscreen_mode") == 2 or
                      node.get("scratchpad_state") not in (None, "none"))
            if node.get("focused") is True and workspace is not None:
                self.focused.add(workspace)
            if (node.get("app_id") is not None or node.get("window") is not None
                    or valid_pid(node.get("pid"))):
                window = Window(node, workspace, unsafe)
                if not valid_id(window.id) or window.id in self.windows:
                    raise ValueError("window")
                self.windows[window.id] = window
            for key in ("nodes", "floating_nodes"):
                children = node.get(key, [])
                if type(children) is not list:
                    raise ValueError("children")
                stack.extend((child, workspace, unsafe, depth + 1) for child in children)
        expected = {name for name, (_, focus) in workspaces.items() if focus}
        if self.focused != expected or not set(workspaces) <= self.seen_workspaces:
            raise ValueError("inconsistent focus or tree")
        self.visible = {name for name, (visible, _) in workspaces.items() if visible}

    def protected(self, window, cfg):
        return (type(window.app) is str and window.app.casefold() in PROTECTED | cfg["whitelist"]
                or window.workspace in ("дім", "__i3_scratch"))

    def eligible(self, window, cfg):
        return (window.workspace in self.workspaces and window.workspace not in self.visible
                and window.workspace not in self.focused and not window.focused and not window.unsafe
                and type(window.app) is str and APP_ID.fullmatch(window.app) is not None
                and not self.protected(window, cfg)
                and valid_pid(window.pid) and window.pid != os.getpid()
                and not any(w.pid == window.pid and self.protected(w, cfg)
                            for w in self.windows.values()))

    def single_process_window(self, window):
        return sum(w.pid == window.pid for w in self.windows.values()) == 1


class History:
    """Volatile last-used times; unknown pre-start order is not fabricated."""
    def __init__(self):
        self.windows = {}
        self.workspaces = {}
        self.epoch = 0

    def event(self, kind, event, now):
        if type(event) is not dict or type(event.get("change")) is not str:
            raise ValueError("event")
        change = event["change"]
        if kind == "window":
            item = event.get("container")
            if type(item) is not dict or not valid_id(item.get("id")):
                raise ValueError("window event")
            if change in ("focus", "new"):
                self.windows[item["id"]] = now
            elif change == "close":
                self.windows.pop(item["id"], None)
            # Ignore title changes; they are not user activity.
            if change != "title":
                self.epoch += 1
        elif kind == "workspace":
            if change == "focus":
                item = event.get("current")
                if type(item) is not dict or type(item.get("name")) is not str:
                    raise ValueError("workspace event")
                self.workspaces[item["name"]] = now
                old = event.get("old")
                if type(old) is dict and type(old.get("name")) is str:
                    self.workspaces[old["name"]] = now
            self.epoch += 1
        for mapping in (self.windows, self.workspaces):
            while len(mapping) > MAX_NODES:
                mapping.pop(next(iter(mapping)))

    def observe(self, snapshot, now):
        self.windows = {key: value for key, value in self.windows.items() if key in snapshot.windows}
        self.workspaces = {key: value for key, value in self.workspaces.items() if key in snapshot.workspaces}
        for window in snapshot.windows.values():
            if window.workspace in snapshot.visible:
                self.windows[window.id] = now

    def last_used(self, window):
        return max(self.windows.get(window.id, 0), self.workspaces.get(window.workspace, 0))

    def choose(self, snapshot, cfg, excluded=()):
        return min((w for w in snapshot.windows.values() if w.id not in excluded
                    and snapshot.eligible(w, cfg)),
                   key=lambda w: (self.last_used(w), w.id), default=None)
