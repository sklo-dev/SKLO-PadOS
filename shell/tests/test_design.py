# SPDX-License-Identifier: GPL-2.0-or-later
"""Structural reference checks, NOT a Qt rendering or QML linter."""
import copy
import json
import os
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

SHELL = Path(__file__).resolve().parents[1]
REF = Path(os.environ.get("SHELL_DESIGN_REF", SHELL.parent / "docs/assets"))
H = A = HOME = APPS = None
EXAMPLE = json.loads((SHELL / "config/shell.example.json").read_text())


def tree(e):
    return (e.tag.split("}")[-1], dict(e.attrib), (e.text or "").strip(),
            [tree(x) for x in e])


def artwork(name):
    return ET.parse(SHELL / "icons" / (name + ".svg")).getroot()


def qml(name):
    return (SHELL / "qml" / (name + ".qml")).read_text()


def props(line):
    return dict(re.findall(r"(\w+):\s*([^;{}]+?)(?=;|})", line))


class DesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global H, A, HOME, APPS
        missing = [REF / name for name in ("concept-04-home.svg", "concept-04-apps.svg")
                   if not (REF / name).is_file()]
        if missing:
            raise unittest.SkipTest(
                "Відсутні еталонні SVG: " + ", ".join(str(p) for p in missing)
                + "; задайте теку через SHELL_DESIGN_REF (типово docs/assets)")
        H = ET.parse(REF / "concept-04-home.svg").getroot()
        A = ET.parse(REF / "concept-04-apps.svg").getroot()
        HOME, APPS = list(H[7]), list(A[7])

    def assert_art(self, name, elements, defs=None):
        expected = list(elements)
        if defs is not None:
            expected.insert(0, defs)
        self.assertEqual([tree(x) for x in artwork(name)], [tree(x) for x in expected], name)

    def test_background_and_status(self):
        self.assert_art("background", H[1:4], H[0])
        self.assert_art("status-symbols", H[4:6])

    def test_home_art(self):
        for name, indices, defs in (
            ("weather-card", [2], H[0]), ("weather-symbol", [5], None),
            ("calendar-card", [7], H[0]), ("calendar-details", [12, 13], None),
            ("home-card", [15], H[0]), ("home-chevron", [17], None),
            ("indicator-1", [18], None), ("indicator-2", [21], None),
            ("indicator-3", [24], None), ("indicator-4", [27], None),
            ("projects-card", [30], H[0]), ("projects-chevron", [32], None),
            ("project-tile-1", [33], None), ("project-tile-2", [37], None),
            ("project-tile-3", [41], None), ("project-tile-4", [45], None),
        ):
            self.assert_art(name, [HOME[i] for i in indices], defs)

    def test_apps_art(self):
        self.assert_art("search-field", APPS[2:5])
        self.assert_art("page-indicator", [APPS[-1]])
        for i, app in enumerate(EXAMPLE["apps"]):
            rect, g, _ = APPS[6 + 3*i:9 + 3*i]
            local = copy.deepcopy(g)
            local.attrib.pop("transform")
            self.assert_art("app-" + app["icon"], [local])
            self.assertEqual(app["color"], rect.get("fill"))

    def test_dock_art(self):
        self.assert_art("dock-panel", [H[8]])
        self.assert_art("dock-divider", [H[21]])
        data = [EXAMPLE["dock"]["menu"]] + EXAMPLE["dock"]["apps"]
        for i, item in enumerate(data):
            rect, g = H[9 + 2*i:11 + 2*i]
            local = copy.deepcopy(g)
            local.attrib.pop("transform")
            self.assert_art("dock-" + item["icon"], [local])
            self.assertEqual(item["color"], rect.get("fill"))

    def test_outline(self):
        for name, element in (("app-outline", APPS[6]), ("dock-outline", H[9])):
            rect = copy.deepcopy(element)
            rect.attrib.update(x="1", y="1", fill="none")
            self.assert_art(name, [rect])

    def test_artwork_placement(self):
        for component in ("Background", "StatusBar", "Home", "Apps", "Dock"):
            for line in qml(component).splitlines():
                if "SvgArt {" not in line:
                    continue
                p = props(line)
                name = p["artwork"].strip('"')
                box = artwork(name).get("viewBox").split()
                self.assertEqual([float(p[x]) for x in ("x", "y", "width", "height")],
                                 [float(x) for x in box], name)

    def test_text_geometry(self):
        for component, reference in (
            ("Home", [x for x in HOME if x.tag.endswith("text")]),
            ("Apps", [x for x in APPS if x.tag.endswith("text")]),
            ("StatusBar", [H[6]]),
        ):
            lines = [props(l) for l in qml(component).splitlines() if "SvgLabel {" in l]
            self.assertEqual(len(lines), len(reference), component)
            for p, e in zip(lines, reference):
                for key, attr, default in (
                    ("anchorX", "x", None), ("baselineY", "y", None),
                    ("logicalSize", "font-size", None), ("weight", "font-weight", "400"),
                    ("tracking", "letter-spacing", "0"),
                ):
                    self.assertEqual(float(p[key]), float(e.get(attr, default)))
                self.assertEqual(p["color"].strip('"'), e.get("fill"))
                self.assertEqual(p["centered"], str(e.get("text-anchor") == "middle").lower())

    def test_tile_geometry(self):
        for component, rects in (
            ("Apps", [APPS[6 + 3*i] for i in range(11)]),
            ("Dock", [H[9 + 2*i] for i in range(6)]),
        ):
            lines = [props(l) for l in qml(component).splitlines() if "AppTile {" in l]
            self.assertEqual(len(lines), len(rects))
            for p, r in zip(lines, rects):
                self.assertEqual((p["x"], p["y"], p["tileSize"], p["corner"]),
                                 (r.get("x"), r.get("y"), r.get("width"), r.get("rx")))

    def test_overlay_and_toggle(self):
        self.assertIn('x: 0; y: 44; width: 480; height: 512; color: "#0B1722"; opacity: .78',
                      qml("Apps"))
        self.assertIn("x: 72; y: 565; width: 52; height: 58", qml("Dock"))
        self.assertIn('root.screenName === "home" ? "apps" : "home"', qml("Main"))

    def test_artwork_no_text_or_external_resources(self):
        for p in (SHELL / "icons").glob("*.svg"):
            r = ET.parse(p).getroot()
            for e in r.iter():
                self.assertNotIn(e.tag.split("}")[-1], ("text", "image", "script", "foreignObject"))
                self.assertFalse(any(k.endswith("href") for k in e.attrib), p.name)
            self.assertIn("SPDX-License-Identifier: CC-BY-SA-4.0", p.read_text())


if __name__ == "__main__":
    unittest.main()
