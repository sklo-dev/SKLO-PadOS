# SPDX-License-Identifier: GPL-2.0-or-later
"""Structural reference checks, NOT a Qt rendering or QML linter."""
import copy
import json
import math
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
        background=artwork("background")
        self.assertEqual(tree(background[0]),tree(H[0]))
        self.assertEqual(background[1].get("fill"),H[1].get("fill"))
        self.assertEqual(background[1].get("d"),"M0 0 H480 V632 A8 8 0 0 1 472 640 H8 A8 8 0 0 1 0 632 Z")
        self.assertEqual([tree(x) for x in background[2:]], [tree(x) for x in H[2:4]])
        # The shell's status-symbols SVG owns the revised Wi-Fi, battery
        # terminal and fill. The rest still matches the archived concept.
        original_group = copy.deepcopy(H[4])
        revised_group = copy.deepcopy(artwork("status-symbols")[0])
        for index in (9, 6):
            del original_group[index]
            del revised_group[index]
        self.assertEqual(tree(revised_group), tree(original_group))

    def test_removed_widget_assets(self):
        for pattern in ("weather-*","calendar-*","home-card*","home-chevron*","indicator-*","project-tile-*","projects-*","status-bell*","status-notification*","status-mail*"):
            self.assertFalse(list((SHELL/"icons").glob(pattern)),pattern)
        self.assertFalse((SHELL/"qml/WidgetCard.qml").exists())
        # 101: Home is a hub with its own cards, so repeaters and rectangles
        # are expected; the removed widget artwork must stay removed.
        for term in ("WidgetCard","SvgArt"):
            self.assertNotIn(term,qml("Home"))
        self.assertEqual(qml("Home").count("SvgLabel"),1)
        for term in ("widgetStart","widgetEnd","widgetLine","projectFill","projectColor"):
            self.assertNotIn(term,qml("Theme"))
        for tone in ("day","night"):
            self.assertFalse({"city","amber","body"} & palette(tone).keys())
        self.assertEqual(palette("day")["date"],"#49596B")
        self.assertEqual(palette("night")["date"],"#C5D5DA")

    def test_apps_art(self):
        self.assert_art("search-field", APPS[2:5])
        self.assert_art("search-glyph", APPS[3:5])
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
            rect.attrib.update(x="1", y="1", fill="none",
                               rx=f'{float(rect.get("width"))*.224:g}')
            self.assert_art(name, [rect])

    def test_artwork_placement(self):
        # The widget surfaces have new proportions. Original source
        # graphics remain checked above; the real QML runtime checks
        # all active artwork aspect ratios and the new point geometry.
        for component in ("Home", "StatusBar", "Apps", "Dock", "Battery"):
            for name in re.findall(r'artwork: "([a-z0-9-]+)"\s*;', qml(component)):
                self.assertTrue((SHELL/"icons"/(name+".svg")).is_file(), name)
        for name in ("weatherCard","calendarCard","homeCard","projectsCard"):
            self.assertNotIn(name,qml("Home"))
        self.assertNotIn('artwork: "dock-panel"',qml("Dock"))
        self.assertIn('UiSearchField {',qml("Apps"))

    def test_text_geometry(self):
        source=qml("Theme")
        values={name:(int(size),int(line),float(tracking),int(weight))
                for name,size,line,tracking,weight in re.findall(
                    r'(\w+): \{size:(\d+), line:(\d+), tracking:(-?\d+(?:\.\d+)?), weight:(\d+)\}',source)}
        self.assertEqual(values,{
            "largeTitle":(34,41,.41,400), "title1":(28,34,.38,400),
            "title2":(22,28,-.26,400), "title3":(20,25,-.45,400),
            "headline":(17,22,-.43,600), "body":(17,22,-.43,400),
            "callout":(16,21,-.31,400), "subheadline":(15,20,-.23,400),
            "footnote":(13,18,-.08,400), "caption1":(12,16,0,400),
            "caption2":(11,13,.06,400)})
        label=qml("SvgLabel")
        self.assertIn('font.letterSpacing: tracking',label)
        self.assertIn('lineHeight: rowHeight',label)
        self.assertIn('font.pixelSize: Math.round(logicalSize)',label)
        self.assertNotIn('text: panel.live.clock',qml("Home"))
        self.assertIn("panel.live.date",qml("Home"))
        self.assertEqual(qml("StatusBar").count('text: panel.live.clock'),2)
        self.assertNotIn('objectName: "settingsGear"',qml("StatusBar"))
        for key in ("weather","today","projects","home.heading"):
            self.assertNotIn("panel.settings."+key,qml("Home"))
        self.assertIn("battery.labelText",qml("Battery"))
        self.assertIn("font.letterSpacing: popup.theme.typeScale.body.tracking",qml("DockContextMenu"))

    def test_day_variants_geometry(self):
        names = json.loads(re.search(r"readonly property var dayAssets: (\[.*?\])", qml("Theme")).group(1))
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(names),31)
        for name in names:
            self.assertEqual(geometry(artwork(name)), geometry(artwork(name+"-day")), name)
        for name in ("background", "dock-panel", "search-field", "status-battery-outline", "status-bolt",
                     "status-battery-low", "status-battery-critical", "status-wifi-dot",
                     "status-wifi-1", "status-wifi-2", "status-wifi-3", "status-wifi-off"):
            self.assertIn(name, names)
        self.assertFalse(any(n.startswith(("app-", "dock-grid", "dock-house", "dock-sunburst",
                                           "dock-prompt", "dock-folder", "dock-compass")) for n in names))

    def test_battery_glyph_contrast_in_both_themes(self):
        def luminance(color):
            rgb = [int(color[i:i+2], 16)/255 for i in (1, 3, 5)]
            linear = [c/12.92 if c <= .04045 else ((c+.055)/1.055)**2.4 for c in rgb]
            return sum(c*w for c, w in zip(linear, (.2126, .7152, .0722)))
        def contrast(a, b):
            lo, hi = sorted((luminance(a), luminance(b)))
            return (hi+.05)/(lo+.05)
        roles = ("batteryFill", "lowFill", "criticalFill", "plug")
        for tone, suffix, inverse, background in (("day", "-day", "", "#C3DDD9"),
                                                   ("night", "", "-day", "#153541")):
            colors = palette(tone)
            bolt = artwork("status-bolt"+suffix)[0]
            filled_bolt = artwork("status-bolt"+inverse)[0]
            plug = artwork("status-plug"+inverse)[0]
            self.assertGreaterEqual(contrast(bolt.get("fill"), background), 4.5, tone)
            self.assertGreaterEqual(contrast(plug.get("stroke"), colors["plug"]), 4.5, tone)
            for role in roles:
                self.assertGreaterEqual(contrast(colors[role], background), 3, (tone, role))
                self.assertGreaterEqual(contrast(colors["batteryFilledInk"], colors[role]), 4.5, (tone, role))
            for role in roles[:-1]:
                self.assertGreaterEqual(contrast(filled_bolt.get("fill"), colors[role]), 4.5, (tone, role))
        d = palette("day")
        for name, role in (("status-battery-low-day", "lowFill"),
                           ("status-battery-critical-day", "criticalFill"),
                           ("status-plug-day", "plug")):
            self.assertIn(d[role], {e.get("stroke") for e in artwork(name).iter()})

    def test_clock_visibility(self):
        self.assertIn("visible: opacity > 0", qml("SvgLabel"))
        self.assertIn('visible: root.screenName === "home"', qml("Main"))
        self.assertNotIn("panel.live.clock", qml("Home"))
        status = qml("StatusBar")
        for name, condition in (("statusClock", "panel.compactClock && !panel.clockAnimating"),
                                ("homeClock", "!panel.compactClock || panel.clockAnimating")):
            marker = f'objectName: "{name}"'
            self.assertEqual(status.count(marker), 1)
            block = status.split(marker, 1)[1].split("\n    }", 1)[0]
            self.assertIn("anchorX: 384;", block)
            self.assertIn("text: panel.live.clock", block)
            self.assertIn("shown: " + condition, block)
            self.assertIn("centered: true", block)
        self.assertIn("clockTop: 17 + panel.inkOffset + smallInk.tightBoundingRect.y", status)
        self.assertIn("homeClockTop: largeStyle ? 62 : 48", status)
        self.assertIn("baselineY: panel.homeClockTop - largeInk.tightBoundingRect.y", status)
        self.assertIn('!homeWorkspace || presentedScreen !== "home"', qml("Main"))

    def test_dynamic_status_original_geometry(self):
        original = artwork("status-symbols")
        group = original[0]
        for name, indices in (
            ("status-muted",[4]),("status-bt",[5]),("status-wifi-dot",[7]),
            ("status-battery-outline",[8,9]),("status-gear",[10,11]),
        ):
            actual=artwork(name)[0]
            self.assertEqual(actual.attrib, group.attrib, name)
            self.assertEqual([tree(c) for c in actual], [tree(group[i]) for i in indices], name)
            if name == "status-gear":
                # Preserve the original vector comparison above; the old
                # status artwork and its hit target must no longer be used.
                self.assertEqual(geometry(artwork(name)), geometry(artwork(name+"-day")))
                self.assertNotIn('artwork: "status-gear"', qml("StatusBar"))
                self.assertNotIn('objectName: "settingsGear"', qml("StatusBar"))
                self.assertNotIn("settingsRequested", qml("StatusBar"))
                self.assertIn('icon: "gear", app_id: "sklo-settings"', qml("Apps"))
            else:
                if "battery" in name:
                    # 101: the capsule is drawn natively; only the glyphs are art.
                    self.assertIn('objectName: "batteryFrame"', qml("Battery"))
                else:
                    self.assertIn(f'artwork: "{name}"', qml("StatusBar")+qml("SoundGlyph"))
        for name in ("status-bell","status-mail","status-notification"):
            self.assertNotIn(name,qml("StatusBar"))
        expected = group[6].get("d")
        arcs = re.findall(r"M[^M]+", expected)
        for i in range(1,4):
            actual=artwork("status-wifi-"+str(i))[0]
            self.assertEqual(actual.attrib,group.attrib)
            self.assertEqual(actual[0].get("d"), arcs[3-i].strip())
        off = artwork("status-wifi-off")[0]
        self.assertEqual(off.attrib, group.attrib)
        self.assertEqual([tree(c) for c in off[:2]], [tree(c) for c in group[6:8]])
        for severity in ("low", "critical"):
            self.assertEqual(geometry(artwork("status-battery-" + severity)),
                             geometry(artwork("status-battery-outline")))

    def test_wifi_circular_arcs_centered_on_dot(self):
        names = [f"status-wifi-{level}" for level in (1, 2, 3)]
        dot = artwork("status-wifi-dot")[0][0]
        cx, cy = (float(dot.get(attr)) for attr in ("cx", "cy"))
        self.assertEqual((cx, cy), (377, 30))
        radii = []
        for name in names:
            svg = artwork(name)
            left, top, width, _ = map(float, svg.get("viewBox").split())
            half_stroke = float(svg[0].get("stroke-width")) / 2
            start, arc = svg[0][0].get("d").removeprefix("M").split(" A")
            x1, y1 = map(float, start.split())
            rx, ry, rotation, large_arc, sweep, x2, y2 = map(float, arc.split())
            self.assertEqual((rx, rotation, large_arc, sweep), (ry, 0, 0, 1))
            self.assertGreater(rx, 0)
            offset = rx / math.sqrt(2)
            for actual, expected in ((x1, cx - offset), (x2, cx + offset),
                                     (y1, cy - offset), (y2, cy - offset)):
                self.assertAlmostEqual(actual, expected, delta=1e-5)
            self.assertGreaterEqual(cy - rx - half_stroke, top)
            self.assertGreaterEqual(x1 - half_stroke, left)
            self.assertLessEqual(x2 + half_stroke, left + width)
            radii.append(rx)
        self.assertGreater(radii[1], radii[0])
        self.assertAlmostEqual(radii[1] - radii[0], radii[2] - radii[1])

    def test_battery_terminal_clearance_and_center(self):
        group = artwork("status-battery-outline")[0]
        frame, terminal = group
        x, y, width, height, radius = (float(frame.get(attr))
                                       for attr in ("x", "y", "width", "height", "rx"))
        start, length = terminal.get("d").removeprefix("M").split("v")
        tip_x, tip_y = map(float, start.split())
        length = float(length)
        self.assertAlmostEqual(tip_y + length / 2, y + height / 2)
        self.assertGreaterEqual(tip_y, y + radius)
        self.assertLessEqual(tip_y + length, y + height - radius)
        clearance = tip_x - (x + width) - float(group.get("stroke-width"))
        self.assertAlmostEqual(clearance, 1, delta=.2)
        self.assertLessEqual(clearance, 1.2)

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
        # Original app/dock SVG paths and colours are still tested
        # separately; only the baked outline rx changes (test_outline).
        dock=qml("Dock")
        self.assertIn("iconSize: 73.6",dock)
        self.assertIn("iconRadius: iconSize * theme.iconCornerFraction",dock)
        self.assertIn("radius: panel.iconRadius + panel.field",dock)
        self.assertIn("panelY: height - theme.gestureInset - panelHeight",dock)
        self.assertIn("visible: panel.hasExtra",dock)
        self.assertEqual(dock.count("tileSize: panel.iconSize; corner: panel.iconRadius"),2)
        apps=qml("Apps")
        self.assertIn("tileSize: 66; corner: tileSize*0.25",apps)
        self.assertIn("columns: 4",apps)
        self.assertIn("Math.floor(index/panel.columns)*panel.rowPitch",apps)
        self.assertIn("size:14, line:18",apps)
        self.assertIn("iconCornerFraction: 0.224",qml("Theme"))

    def test_shared_background_and_toggle(self):
        self.assertEqual(qml("Main").count("Background {"),1)
        self.assertNotIn('colorFor("overlay")',qml("Apps"))
        self.assertNotIn("overlayOpacity",qml("Theme"))
        self.assertIn("width: 83.2*panel.fitScale; height: 89.6*panel.fitScale",qml("Dock"))  # 045: same size at fitScale 1
        self.assertIn('root.screenName === "home" ? "apps" : "home"',qml("Main"))

    def test_artwork_no_text_or_external_resources(self):
        for p in (SHELL / "icons").glob("*.svg"):
            r = ET.parse(p).getroot()
            for e in r.iter():
                self.assertNotIn(e.tag.split("}")[-1], ("text", "image", "script", "foreignObject"))
                self.assertFalse(any(k.endswith("href") for k in e.attrib), p.name)
            self.assertIn("SPDX-License-Identifier: CC-BY-SA-4.0", p.read_text())


if __name__ == "__main__":
    unittest.main()
