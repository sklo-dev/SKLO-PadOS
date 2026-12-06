// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: battery
    objectName: "statusBatteryTarget"
    width: 88; height: theme.touchTarget
    required property var dataState
    required property var theme
    required property string typeface
    required property real renderScale
    readonly property bool plugged: dataState.state === "plug"
    readonly property bool charging: dataState.state === "charging"
    readonly property bool known: dataState.state !== "unknown"
    readonly property string severity: known ? dataState.severity : "normal"
    readonly property real fillWidth: known ? (30*40/42) * Math.max(0, Math.min(100, dataState.percent)) / 100 : 0
    readonly property string labelText: known ? dataState.percent + "%" : "?"
    readonly property string fillRole: severity === "critical" ? "criticalFill" : severity === "low" ? "lowFill" : "batteryFill"
    // The original 42x23 artwork is scaled uniformly to 40x21.90.
    // The percentage is outside the frame: a 13pt 100% label cannot
    // reliably fit inside a 16pt-high battery outline.
    readonly property real artY: (theme.statusHeight-23*40/42)/2
    SvgArt { objectName: "batteryFrame"; x: 2; y: battery.artY; width: 40; height: 23*40/42; artwork: "status-battery-outline"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "normal" }
    SvgArt { x: 2; y: battery.artY; width: 40; height: 23*40/42; artwork: "status-battery-low"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "low" }
    SvgArt { x: 2; y: battery.artY; width: 40; height: 23*40/42; artwork: "status-battery-critical"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "critical" }
    SvgArt { x: 2; y: battery.artY; width: 40; height: 23*40/42; artwork: "status-plug"; renderScale: battery.renderScale; theme: battery.theme; visible: battery.plugged }
    Rectangle {
        objectName: "batteryFill"
        x: 2+4*40/42; y: battery.artY+5*40/42; width: battery.fillWidth; height: 13*40/42; radius: Math.min(2*40/42, width/2)
        color: battery.theme.colorFor(battery.fillRole)
        visible: battery.known && !battery.plugged && width > 0
        antialiasing: true
    }
    SvgArt { objectName: "batteryBolt"; x: 2+3*40/42; y: battery.artY+4*40/42; width: 10*40/42; height: 15*40/42; artwork: "status-bolt"; renderScale: battery.renderScale; theme: battery.theme; visible: battery.charging }
    SvgLabel {
        objectName: "batteryLabel"
        anchorX: 62; baselineY: 17; metric: battery.theme.typeScale.footnote; weight: 600; centered: true
        color: battery.theme.colorFor("status"); typeface: battery.typeface; text: battery.labelText
        visible: !battery.plugged
    }
    Accessible.role: Accessible.StaticText
    Accessible.name: battery.plugged ? "Живлення від мережі" : battery.charging ? "Заряджається, " + battery.labelText : "Батарея, " + battery.labelText
}
