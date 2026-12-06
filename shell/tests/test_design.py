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
# The production example deliberately has only two apps. The preserved
# full-set fixture retains every original tile/color for reference checks.
EXAMPLE = json.loads((SHELL / "tests/full-tiles.json").read_text())


def palette(tone):
    raw = re.search(r"readonly property var " + tone + r"Palette: \((\{.*?\})\)",
                    qml("Theme"), re.S).group(1)
    return json.loads(raw)


def label_color(p):
    value = p["color"]
    m = re.fullmatch(r'panel\.theme\.colorFor\("(\w+)"\)', value)
    return palette("night")[m.group(1)] if m else value.strip('"')


def geometry(e):
    # Compare SVG tree shape and all geometric attributes, ignoring
    # only paint attributes permitted by the day-palette change.
    paint = {"fill", "stroke", "stop-color", "stop-opacity",
             "fill-opacity", "stroke-opacity"}
    return (e.tag, {k: v for k,v in e.attrib.items() if k not in paint},
            (e.text or "").strip(), [geometry(c) for c in e])



def tree(e):
    return (e.tag.split("}")[-1], dict(e.attrib), (e.text or "").strip(),
            [tree(x) for x in e])


def artwork(name):
    return ET.parse(SHELL / "icons" / (name + ".svg")).getroot()


def qml(name):
    return (SHELL / "qml" / (name + ".qml")).read_text()


def props(line):
    return dict(re.findall(r"(\w+):\s*([^;{}]+?)(?=;|})", line))


def pt(value):
    # Reference SVGs remain in their original coordinate space.
    return round(float(value) * 1.6, 6)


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
        for component in ("Background", "StatusBar", "Home", "Apps", "Dock", "Battery"):
            for line in qml(component).splitlines():
                if "SvgArt {" not in line:
                    continue
                p = props(line)
                name = p["artwork"].strip('"')
                box = artwork(name).get("viewBox").split()
                if component == "Dock" and name == "dock-divider":
                    # Exact full-set position checked by the live QML test.
                    self.assertEqual(p["x"], "panel.tileX(panel.pinnedCount + 1) - 16")
                    self.assertEqual([float(p[x]) for x in ("y","width","height")],
                                     [pt(x) for x in box[1:]], name)
                    continue
                self.assertEqual([float(p[x]) for x in ("x", "y", "width", "height")],
                                 [pt(x) for x in box], name)

    def test_text_geometry(self):
        for component, reference in (
            ("Home", [x for x in HOME if x.tag.endswith("text")]),
            ("Apps", [x for x in APPS if x.tag.endswith("text") and x.get("y") == "94"]),
            ("StatusBar", [x for x in APPS if x.tag.endswith("text") and x.get("y") == "29"]),
        ):
            lines = [props(l) for l in qml(component).splitlines()
                     if "SvgLabel {" in l and 'text: "?"' not in l
                     and (component != "Apps" or "baselineY: 150.4" in l)]
            self.assertEqual(len(lines), len(reference), component)
            for p, e in zip(lines, reference):
                for key, attr, default in (
                    ("anchorX", "x", None), ("baselineY", "y", None),
                    ("logicalSize", "font-size", None), ("weight", "font-weight", "400"),
                    ("tracking", "letter-spacing", "0"),
                ):
                    actual = p[key]
                    if component == "Home" and key == "logicalSize" and e.get("y") == "230":
                        self.assertEqual(actual, "panel.live.today && panel.live.today.day.length > 1 ? 51.2 : 72")
                        actual = "72"
                    self.assertEqual(float(actual), float(e.get(attr, default)) if key == "weight" else pt(e.get(attr, default)))
                self.assertEqual(label_color(p), e.get("fill"))
                self.assertEqual(p["centered"], str(e.get("text-anchor") == "middle").lower())
        # The old battery percentage is now a two-pass vector text label.
        b = qml("Battery")
        e = H[6]
        self.assertIn(f'charging ? 664 : {pt(e.get("x")):g}', b)
        self.assertIn(f'charging ? 14.4 : {pt(e.get("font-size")):g}', b)
        self.assertIn(f'anchorX: battery.labelX; baselineY: {pt(e.get("y")):g}; logicalSize: battery.labelSize; weight: {e.get("font-weight")}; tracking: 0; centered: true', b)
        self.assertEqual(palette("night")["batteryFilledInk"], e.get("fill"))
        self.assertIn('anchorX: battery.labelX - 633.6; baselineY: 16; logicalSize: battery.labelSize; weight: 750', b)
        self.assertIn('text: panel.live.clock', qml("Home"))
        self.assertIn('text: panel.live.date', qml("Home"))
        self.assertIn('text: panel.live.clock; shown: panel.isApps', qml("StatusBar"))

    def test_day_variants_geometry(self):
        names = json.loads(re.search(r"readonly property var dayAssets: (\[.*?\])", qml("Theme")).group(1))
        self.assertEqual(len(names), len(set(names)))
        self.assertGreater(len(names), 30)
        for name in names:
            self.assertEqual(geometry(artwork(name)), geometry(artwork(name+"-day")), name)
        for name in ("background", "weather-card", "calendar-card", "home-card", "projects-card",
                     "dock-panel", "search-field", "status-battery-outline", "status-bolt"):
            self.assertIn(name, names)
        self.assertFalse(any(n.startswith(("app-", "dock-grid", "dock-house", "dock-sunburst",
                                           "dock-prompt", "dock-folder", "dock-compass")) for n in names))

    def test_day_battery_contrast_and_bolt_theme(self):
        def luminance(color):
            rgb = [int(color[i:i+2], 16)/255 for i in (1, 3, 5)]
            linear = [c/12.92 if c <= .04045 else ((c+.055)/1.055)**2.4 for c in rgb]
            return sum(c*w for c, w in zip(linear, (.2126, .7152, .0722)))
        def contrast(a, b):
            lo, hi = sorted((luminance(a), luminance(b)))
            return (hi+.05)/(lo+.05)
        d = palette("day")
        background = "#C3DDD9"  # Darker than the top of the day sky.
        # Icon strokes: 3:1. Small percentage text: 4.5:1.
        for role in ("batteryFill", "lowFill", "criticalFill", "plug"):
            self.assertGreaterEqual(contrast(d[role], background), 3, role)
        for role in ("batteryFill", "lowFill", "criticalFill"):
            self.assertGreaterEqual(contrast(d["batteryFilledInk"], d[role]), 4.5, role)
        for name, role in (("status-battery-low-day", "lowFill"),
                           ("status-battery-critical-day", "criticalFill"),
                           ("status-plug-day", "plug")):
            self.assertIn(d[role], {e.get("stroke") for e in artwork(name).iter()})
        bolt = artwork("status-bolt-day")[0]
        self.assertGreaterEqual(contrast(bolt.get("fill"), background), 4.5)
        for role in ("batteryFill", "lowFill", "criticalFill"):
            self.assertGreaterEqual(contrast(bolt.get("stroke"), d[role]), 4.5)
        bolt_line = next(line for line in qml("Battery").splitlines() if 'artwork: "status-bolt"' in line)
        self.assertIn("theme: battery.theme", bolt_line)

    def test_clock_visibility(self):
        self.assertIn("visible: opacity > 0", qml("SvgLabel"))
        clock_line = next(line for line in qml("Home").splitlines() if "text: panel.live.clock" in line)
        self.assertNotIn("shown:", clock_line)
        self.assertIn('visible: root.screenName === "home"', qml("Main"))

    def test_dynamic_status_original_geometry(self):
        original = artwork("status-symbols")
        group = original[0]
        for name, indices in (
            ("status-bell",[0]),("status-notification",[1]),("status-mail",[2,3]),
            ("status-muted",[4]),("status-bt",[5]),("status-wifi-dot",[7]),
            ("status-battery-outline",[8,9]),("status-gear",[10,11]),
        ):
            actual=artwork(name)[0]
            self.assertEqual(actual.attrib, group.attrib, name)
            self.assertEqual([tree(c) for c in actual], [tree(group[i]) for i in indices], name)
            self.assertIn(f'artwork: "{name}"', qml("Battery") if "battery" in name else qml("StatusBar"))
        expected = group[6].get("d").split(" M")
        expected = [expected[0], *("M"+p for p in expected[1:])]
        for i in range(1,4):
            actual=artwork("status-wifi-"+str(i))[0]
            self.assertEqual(actual.attrib,group.attrib)
            self.assertEqual(actual[0].get("d"),expected[3-i])
        self.assertIn("x: 633.6; y: 27.2; width: battery.fillWidth; height: 20.8", qml("Battery"))
        self.assertIn("48 * Math.max(0, Math.min(100, dataState.percent)) / 100", qml("Battery"))

    def test_day_palette_values(self):
        d = palette("day")
        for key, value in {"primary":"#14213A","muted":"#49596B","card":"#FAFCFC",
                           "line":"#CBD6DB","accent":"#176353","accentSoft":"#DCEFE9"}.items():
            self.assertEqual(d[key],value)
        b = artwork("background-day")
        colors = {e.get("stop-color") for e in b.iter() if e.get("stop-color")}
        self.assertTrue({"#E6F1F1","#C3DDD9","#B3CCD3","#FFFFFF"} <= colors)
        self.assertEqual(b[-1].get("fill"),"#86ADB3")
        # No private bitmap, no font change, no extra status strip background.
        self.assertEqual(EXAMPLE["font"],"Liberation Sans")
        self.assertNotIn("Rectangle {",qml("StatusBar"))
        self.assertNotIn("Увага",qml("Main")+qml("Home")+qml("StatusBar"))

    def test_tile_accessibility_role_depends_on_clickable(self):
        self.assertIn("Accessible.role: tile.clickable ? Accessible.Button : Accessible.NoRole",
                      qml("AppTile"))

    def test_tile_geometry(self):
        # The real delegate coordinates/labels for all 5/11 original tiles
        # are also checked in test_layout.py against the same reference SVGs.
        dock = qml("Dock")
        self.assertIn("112 + 89.6 * appCount + (hasExtra ? 6.4 : 0)", dock)
        self.assertIn("(768 - dockWidth) / 2", dock)
        self.assertIn("dockX + 19.2 + 89.6 * index + (hasExtra && index > pinnedCount ? 6.4 : 0)", dock)
        self.assertIn("visible: panel.hasExtra", dock)
        self.assertEqual(dock.count("y: 912; tileSize: 73.6; corner: 19.2"), 2)
        width = 70 + 56*5 + 4
        x = (480-width)/2
        for i, r in enumerate([H[9+2*i] for i in range(6)]):
            self.assertEqual((x+12+56*i+(4 if i==5 else 0),570,46,12),
                             tuple(float(r.get(k)) for k in ("x","y","width","rx")))
        apps=qml("Apps")
        self.assertIn("tileSize: 92.8; corner: 24", apps)
        self.assertIn("x: 41.6 + (index % 4) * 180.8",apps)
        self.assertIn("y: 230.4 + Math.floor(index / 4) * 179.2",apps)
        for i,r in enumerate([APPS[6+3*i] for i in range(11)]):
            self.assertEqual((26+(i%4)*113,144+(i//4)*112,58,15),
                             tuple(float(r.get(k)) for k in ("x","y","width","rx")))
        self.assertIn("anchorX: 46.4; baselineY: 123.2; logicalSize: 18.4; weight: 400; tracking: 0; centered: true",apps)
        for i,e in enumerate([APPS[8+3*i] for i in range(11)]):
            self.assertEqual((26+(i%4)*113+29,144+(i//4)*112+77,11.5,400,0),
                             tuple(float(e.get(k,default)) for k,default in
                                   (("x","0"),("y","0"),("font-size","0"),("font-weight","400"),("letter-spacing","0"))))
            self.assertEqual(e.get("fill"),palette("night")["primary"])
            self.assertEqual(e.get("text-anchor"),"middle")

    def test_overlay_and_toggle(self):
        self.assertIn('x: 0; y: 70.4; width: 768; height: 819.2; color: panel.theme.colorFor("overlay"); opacity: panel.theme.overlayOpacity',
                      qml("Apps"))
        self.assertEqual(palette("night")["overlay"],"#0B1722")
        self.assertIn("overlayOpacity: .78 * (1-blend) + .68 * blend",qml("Theme"))
        self.assertIn("x: panel.tileX(0) - 4.8; y: 904; width: 83.2; height: 92.8", qml("Dock"))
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
