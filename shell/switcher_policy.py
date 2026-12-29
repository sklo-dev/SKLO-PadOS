# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure switcher rows and small Chrome popup selection."""
from pathlib import Path
import re
from window_tree import matching_windows, nodes

MAX_ROWS = 50
CHROME = "google-chrome"
CHROME_APP_PREFIX = "chrome-"
TILED_SIZE_TOLERANCE = 4


def predominantly_swapped(pid, proc=Path("/proc"), *, browser=False):
    """Compare swap and RSS for the process owning the window."""
    if type(pid) is not int or pid <= 1:
        return False
    try:
        with (Path(proc)/str(pid)/"status").open("rb") as stream:
            data = stream.read(65537)
        if len(data) > 65536:
            return False
        values = {}
        for line in data.splitlines():
            if line.startswith((b"VmRSS:", b"VmSwap:")):
                match = re.fullmatch(rb"(VmRSS|VmSwap):\s+([0-9]{1,16}) kB", line)
                if match is None or match[1] in values:
                    return False
                values[match[1]] = int(match[2])
        minimum = (64 if browser else 16) * 1024
        return values[b"VmSwap"] > values[b"VmRSS"] and values[b"VmSwap"] >= minimum
    except (OSError, KeyError, ValueError):
        return False


def switcher_rows(tree, programs, proc=Path("/proc")):
    if not isinstance(tree, dict):
        return []
    result = []
    memory = {}
    seen = set()
    for app_id, app in programs.items():
        matches = list(matching_windows(tree, app_id))
        for number, window in enumerate(matches, 1):
            ident, pid = window["id"], window.get("pid")
            if ident in seen or type(pid) is not int or pid <= 1:
                continue
            seen.add(ident)
            browser = app_id == CHROME or app_id.startswith(CHROME_APP_PREFIX)
            if (pid, browser) not in memory:
                memory[pid, browser] = predominantly_swapped(pid, proc, browser=browser)
            result.append({"app_id": app_id, "conId": str(ident), "pid": pid,
                           "name": app["name"] + (f" · {number}" if len(matches) > 1 else ""),
                           "icon": app["icon"], "color": app["color"],
                           "slow": memory[pid, browser], "focused": window.get("focused") is True})
            if "fallback_icon" in app:
                result[-1]["fallback_icon"] = app["fallback_icon"]
            if len(result) >= MAX_ROWS:
                return sorted(result, key=lambda row: not row["focused"])
    return sorted(result, key=lambda row: not row["focused"])


def target_window(tree, row):
    return next((w for w in matching_windows(tree, row["app_id"])
                 if str(w["id"]) == row["conId"] and w.get("pid") == row["pid"]), None)


def dimensions(rect):
    if not isinstance(rect, dict):
        return None
    w, h = rect.get("width"), rect.get("height")
    return (w,h) if type(w) is int and type(h) is int and 0 < w <= 32768 and 0 < h <= 32768 else None


class ChromePopups:
    """Only newly observed, native, small windows after a known Chrome window.

    A tiled rect serves as a veto when the client has adopted that size.
    """
    def __init__(self):
        self.known = set()
        self.pending = set()
        self.retry_soon = False

    def observe(self, tree):
        current = {}
        for ws in nodes(tree):
            if ws.get("type") != "workspace" or ws.get("name") in ("дім","__i3_scratch"):
                continue
            area = dimensions(ws.get("rect"))
            # Exclude floating descendants, even when nested.
            tiled = list(ws.get("nodes", []))
            while tiled:
                n = tiled.pop()
                if not isinstance(n, dict):
                    continue
                tiled.extend(n.get("nodes", []))
                if (n.get("app_id") == CHROME and type(n.get("id")) is int
                        and n["id"] > 0):
                    current[n["id"]] = (n, area)
        # Existing floating Chrome still counts as a mapped window.
        mapped = {n["id"]: dimensions(n.get("geometry")) for n in matching_windows(tree, CHROME)}
        previous = self.known
        pending = {ident for ident, size in mapped.items() if size is None and ident not in previous}
        self.retry_soon = bool((pending & current.keys()) - self.pending)
        self.pending = pending
        self.known = mapped.keys() - pending
        if not previous.intersection(mapped):
            return []
        result = []
        for ident, (node, area) in current.items():
            if (ident not in self.known or ident in previous or node.get("shell") != "xdg_shell"
                    or node.get("fullscreen_mode") != 0 or node.get("sticky") is True
                    or node.get("scratchpad_state") not in (None, "none") or area is None):
                continue
            w, h = mapped[ident]
            tiled_size = dimensions(node.get("rect"))
            if tiled_size is None or (abs(w - tiled_size[0]) <= TILED_SIZE_TOLERANCE
                                      and abs(h - tiled_size[1]) <= TILED_SIZE_TOLERANCE):
                continue
            aw,ah = area
            # A visibly smaller two-dimensional dialog, not a narrow tiled
            # sibling. Margin is conservative; if ambiguous, leave it tiled.
            if (w >= 160 and h >= 100 and w * 100 <= aw * 85 and h * 100 <= ah * 85
                    and aw-w >= 48 and ah-h >= 48):
                result.append((ident,w,h))
        return result


def popup_command(ident, width, height):
    target = f"[con_id={ident}]"
    return (f"{target} fullscreen disable; {target} floating enable; "
            f"{target} resize set width {width} px height {height} px; "
            f"{target} move position center")
