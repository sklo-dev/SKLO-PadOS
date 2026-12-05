// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: battery
    width: 480; height: 640
    required property var dataState
    required property var theme
    required property string typeface
    required property real renderScale
    readonly property bool plugged: dataState.state === "plug"
    readonly property bool charging: dataState.state === "charging"
    readonly property bool known: dataState.state !== "unknown"
    readonly property string severity: known ? dataState.severity : "normal"
    readonly property real fillWidth: known ? 30 * Math.max(0, Math.min(100, dataState.percent)) / 100 : 0
    readonly property real labelX: charging ? 415 : 411
    readonly property real labelSize: charging ? 9 : 10
    readonly property string labelText: known ? dataState.percent + "%" : "?"
    readonly property string fillRole: severity === "critical" ? "criticalFill" : severity === "low" ? "lowFill" : "batteryFill"

    // Original concept-04 outline and terminal; only the newly required
    // low/critical variants change the stroke color.
    SvgArt { x: 392; y: 12; width: 42; height: 23; artwork: "status-battery-outline"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "normal" }
    SvgArt { x: 392; y: 12; width: 42; height: 23; artwork: "status-battery-low"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "low" }
    SvgArt { x: 392; y: 12; width: 42; height: 23; artwork: "status-battery-critical"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "critical" }
    SvgArt { x: 392; y: 12; width: 42; height: 23; artwork: "status-plug"; renderScale: battery.renderScale; theme: battery.theme; visible: battery.plugged }
    Rectangle {
        x: 396; y: 17; width: battery.fillWidth; height: 13; radius: Math.min(2, width / 2)
        color: battery.theme.colorFor(battery.fillRole)
        visible: battery.known && !battery.plugged && width > 0
        antialiasing: true
    }
    // A clipped second text pass keeps the digits readable over both the
    // charged and empty portions, including 0%, 10% and 100%.
    SvgLabel {
        anchorX: battery.labelX; baselineY: 27; logicalSize: battery.labelSize; weight: 750; tracking: 0; centered: true
        color: battery.theme.colorFor("batteryEmptyInk"); typeface: battery.typeface; text: battery.labelText
        visible: !battery.plugged
    }
    Item {
        x: 396; y: 17; width: battery.fillWidth; height: 13
        clip: true
        visible: battery.known && !battery.plugged && width > 0
        SvgLabel {
            anchorX: battery.labelX - 396; baselineY: 10; logicalSize: battery.labelSize; weight: 750; tracking: 0; centered: true
            color: battery.theme.colorFor("batteryFilledInk"); typeface: battery.typeface; text: battery.labelText
        }
    }
    SvgArt { x: 395; y: 16; width: 10; height: 15; artwork: "status-bolt"; renderScale: battery.renderScale; theme: battery.theme; visible: battery.charging }
    Accessible.role: Accessible.StaticText
    Accessible.name: battery.plugged ? "Живлення від мережі" : battery.charging ? "Заряджається, " + battery.labelText : "Батарея, " + battery.labelText
}
