# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure switcher rows and small Chrome popup selection."""
from pathlib import Path
import re
from window_tree import matching_windows, nodes

MAX_ROWS = 50
CHROME = "google-chrome"


def predominantly_swapped(pid, proc=Path("/proc")):
    """A window PID, not the sum of browser child processes. Unknown -> false."""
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
        return (values[b"VmSwap"] > values[b"VmRSS"] and
                values[b"VmSwap"] >= 64 * 1024)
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
            if pid not in memory:
                memory[pid] = predominantly_swapped(pid, proc)
            result.append({"app_id": app_id, "conId": str(ident), "pid": pid,
                           "name": app["name"] + (f" · {number}" if len(matches) > 1 else ""),
                           "icon": app["icon"], "color": app["color"],
                           "slow": memory[pid], "focused": window.get("focused") is True})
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

    Never use a title, URL, tiled rect, unknown natural size or a guessed
    transient role. Existing windows at startup are not reclassified.
    """
    def __init__(self):
        self.known = None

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
        all_ids = {n["id"] for n in matching_windows(tree, CHROME)}
        previous = self.known
        self.known = all_ids
        if previous is None or not previous.intersection(all_ids):
            return []
        result = []
        for ident, (node, area) in current.items():
            if (ident not in all_ids or ident in previous or node.get("shell") != "xdg_shell"
                    or node.get("fullscreen_mode") != 0 or node.get("sticky") is True
                    or node.get("scratchpad_state") not in (None, "none") or area is None):
                continue
            natural = dimensions(node.get("geometry"))
            if natural is None:
                continue
            w,h = natural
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
