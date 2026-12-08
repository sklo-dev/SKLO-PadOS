// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: battery
    objectName: "statusBatteryTarget"
    width: 88; height: theme.statusHeight
    required property var dataState
    required property var theme
    required property string typeface
    required property real renderScale
    property bool showPercent: true
    readonly property bool plugged: dataState.state === "plug"
    readonly property bool charging: dataState.state === "charging"
    readonly property bool known: dataState.state !== "unknown"
    readonly property string severity: known ? dataState.severity : "normal"
    readonly property string labelText: known ? dataState.percent + "%" : "?"
    readonly property string fillRole: severity === "critical" ? "criticalFill" : severity === "low" ? "lowFill" : "batteryFill"
    // The original 42x23 artwork is scaled uniformly to 40x21.90.
    // The percentage is outside the frame: a 13pt 100% label cannot
    // reliably fit inside a 16pt-high battery outline.
    readonly property real artScale: 40 / 42
    // In SVG units, inset from the outline centerline by half the stroke
    // plus one unit of clearance. The same inset reduces the corner radius.
    readonly property real fillInset: 1.7 / 2 + 1
    SvgArt { id: frame; objectName: "batteryFrame"; x: 2; y: (battery.theme.statusHeight-height)/2; width: 40; height: 23*battery.artScale; artwork: "status-battery-outline"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "normal" }
    SvgArt { anchors.fill: frame; artwork: "status-battery-low"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "low" }
    SvgArt { anchors.fill: frame; artwork: "status-battery-critical"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "critical" }
    SvgArt { anchors.fill: frame; artwork: "status-plug"; renderScale: battery.renderScale; theme: battery.theme; visible: battery.plugged }
    Rectangle {
        id: fill
        objectName: "batteryFill"
        // The 34×17 frame with radius 4 starts at (2, 3) in its viewBox.
        x: frame.x + (2 + battery.fillInset) * battery.artScale
        y: frame.y + (3 + battery.fillInset) * battery.artScale
        width: battery.known ? (34 - 2 * battery.fillInset) * battery.artScale
                               * Math.max(0, Math.min(100, battery.dataState.percent)) / 100 : 0
        height: (17 - 2 * battery.fillInset) * battery.artScale
        radius: Math.min((4 - battery.fillInset) * battery.artScale, width / 2)
        color: battery.theme.colorFor(battery.fillRole)
        visible: battery.known && !battery.plugged && width > 0
        antialiasing: true
    }
    SvgArt {
        objectName: "batteryBolt"
        x: fill.x + (fill.width - width) / 2
        y: fill.y + (fill.height - height) / 2
        width: 10 * battery.artScale; height: 15 * battery.artScale
        artwork: "status-bolt"; renderScale: battery.renderScale; theme: battery.theme; visible: battery.charging
    }
    SvgLabel {
        objectName: "batteryLabel"
        anchorX: 62; baselineY: 17 + (battery.theme.statusHeight - 24) / 2; metric: battery.theme.typeScale.footnote; weight: 600; centered: true
        color: battery.theme.colorFor("status"); typeface: battery.typeface; text: battery.labelText
        visible: !battery.plugged && battery.showPercent
    }
    Accessible.role: Accessible.StaticText
    Accessible.name: battery.plugged ? "Живлення від мережі" : battery.charging ? "Заряджається, " + battery.labelText : "Батарея, " + battery.labelText
}
