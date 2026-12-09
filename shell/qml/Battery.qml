// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: battery
    objectName: "statusBatteryTarget"
    width: 48; height: theme.statusHeight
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
    readonly property string fillRole: plugged ? "plug" : severity === "critical" ? "criticalFill" : severity === "low" ? "lowFill" : "batteryFill"
    readonly property real artScale: 46 / 42
    readonly property real fillInset: 1.7 / 2 + 1
    readonly property real interiorWidth: (34 - 2 * fillInset) * artScale
    readonly property real interiorCenter: frame.x + 19 * artScale
    SvgArt { id: frame; objectName: "batteryFrame"; x: 1; y: (battery.height-height)/2; width: 46; height: 23*battery.artScale; artwork: "status-battery-outline"; renderScale: battery.renderScale; theme: battery.theme; visible: battery.severity === "normal" || battery.plugged }
    SvgArt { anchors.fill: frame; artwork: "status-battery-low"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "low" }
    SvgArt { anchors.fill: frame; artwork: "status-battery-critical"; renderScale: battery.renderScale; theme: battery.theme; visible: !battery.plugged && battery.severity === "critical" }
    Rectangle {
        id: fill
        objectName: "batteryFill"
        x: frame.x + (2 + battery.fillInset) * battery.artScale
        y: frame.y + (3 + battery.fillInset) * battery.artScale
        width: battery.known ? battery.interiorWidth * Math.max(0, Math.min(100, battery.dataState.percent)) / 100 : 0
        height: (17 - 2 * battery.fillInset) * battery.artScale
        radius: Math.min((4 - battery.fillInset) * battery.artScale, width / 2)
        color: battery.theme.colorFor(battery.fillRole)
        visible: battery.known && width > 0
        antialiasing: true
    }
    // Like a compact percentage badge, the number itself does not need a %.
    // The identical second glyph is clipped to the colored part of the cell.
    SvgLabel {
        id: label
        objectName: "batteryLabel"
        anchorX: battery.interiorCenter - (battery.charging ? 4.5 : 0)
        baselineY: battery.height/2 + 4
        metric: battery.theme.typeScale.caption1; logicalSize: 12; tracking: 0
        weight: 600; centered: true
        color: battery.theme.colorFor("batteryEmptyInk"); typeface: battery.typeface
        text: battery.known ? String(battery.dataState.percent) : "?"
        visible: battery.showPercent
    }
    Item {
        x: fill.x; y: fill.y; width: fill.width; height: fill.height
        clip: true; visible: fill.visible && label.visible
        SvgLabel {
            anchorX: label.anchorX - parent.x; baselineY: label.baselineY - parent.y
            metric: label.metric; logicalSize: label.logicalSize; tracking: label.tracking
            weight: label.weight; centered: true; typeface: battery.typeface
            text: label.text; color: battery.theme.colorFor("batteryFilledInk")
        }
    }
    SvgArt {
        objectName: "batteryBolt"
        x: battery.interiorCenter + (battery.showPercent ? battery.interiorWidth/2 - width : -width/2)
        y: (battery.height - height) / 2
        width: 7; height: 10.5
        artwork: "status-bolt"; renderScale: battery.renderScale; theme: battery.theme; visible: battery.charging
    }
    Accessible.role: Accessible.StaticText
    Accessible.name: battery.plugged ? "Живлення від мережі, " + battery.labelText : battery.charging ? "Заряджається, " + battery.labelText : "Батарея, " + battery.labelText
}
