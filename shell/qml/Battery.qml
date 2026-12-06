// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: battery
    width: 768; height: 1024
    required property var dataState
    required property var theme
    required property string typeface
    required property real renderScale
    readonly property bool plugged: dataState.state === "plug"
    readonly property bool charging: dataState.state === "charging"
    readonly property bool known: dataState.state !== "unknown"
    readonly property string severity: known ? dataState.severity : "normal"
    readonly property real fillWidth: known ? 48 * Math.max(0, Math.min(100, dataState.percent)) / 100 : 0
    readonly property real labelX: charging ? 664 : 657.6
    readonly property real labelSize: charging ? 14.4 : 16
    readonly property string labelText: known ? dataState.percent + "%" : "?"
    readonly property string fillRole: severity === "critical" ? "criticalFill" : severity === "low" ? "lowFill" : "batteryFill"

    // Original concept-04 outline and terminal; only the newly required
    // low/critical variants change the stroke color.
    SvgArt { x: 627.2; y: 19.2; width: 67.2; height: 36.8; artwork: "status-battery-outline"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "normal" }
    SvgArt { x: 627.2; y: 19.2; width: 67.2; height: 36.8; artwork: "status-battery-low"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "low" }
    SvgArt { x: 627.2; y: 19.2; width: 67.2; height: 36.8; artwork: "status-battery-critical"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "critical" }
    SvgArt { x: 627.2; y: 19.2; width: 67.2; height: 36.8; artwork: "status-plug"; renderScale: battery.renderScale; theme: battery.theme; visible: battery.plugged }
    Rectangle {
        x: 633.6; y: 27.2; width: battery.fillWidth; height: 20.8; radius: Math.min(3.2, width / 2)
        color: battery.theme.colorFor(battery.fillRole)
        visible: battery.known && !battery.plugged && width > 0
        antialiasing: true
    }
    // A clipped second text pass keeps the digits readable over both the
    // charged and empty portions, including 0%, 10% and 100%.
    SvgLabel {
        anchorX: battery.labelX; baselineY: 43.2; logicalSize: battery.labelSize; weight: 750; tracking: 0; centered: true
        color: battery.theme.colorFor("batteryEmptyInk"); typeface: battery.typeface; text: battery.labelText
        visible: !battery.plugged
    }
    Item {
        x: 633.6; y: 27.2; width: battery.fillWidth; height: 20.8
        clip: true
        visible: battery.known && !battery.plugged && width > 0
        SvgLabel {
            anchorX: battery.labelX - 633.6; baselineY: 16; logicalSize: battery.labelSize; weight: 750; tracking: 0; centered: true
            color: battery.theme.colorFor("batteryFilledInk"); typeface: battery.typeface; text: battery.labelText
        }
    }
    SvgArt { x: 632; y: 25.6; width: 16; height: 24; artwork: "status-bolt"; renderScale: battery.renderScale; theme: battery.theme; visible: battery.charging }
    Accessible.role: Accessible.StaticText
    Accessible.name: battery.plugged ? "Живлення від мережі" : battery.charging ? "Заряджається, " + battery.labelText : "Батарея, " + battery.labelText
}
