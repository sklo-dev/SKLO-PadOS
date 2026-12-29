// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: battery
    objectName: "statusBatteryTarget"
    // The power glyph keeps its own slot so neighbours never move.
    width: 44; height: theme.statusHeight
    required property var dataState
    required property var theme
    required property string typeface
    required property real renderScale
    property bool showPercent: true
    readonly property bool plugged: dataState.state === "plug"
    readonly property bool charging: dataState.state === "charging"
    readonly property bool powerGlyph: plugged || charging
    readonly property bool known: dataState.state !== "unknown"
    readonly property string severity: known ? dataState.severity : "normal"
    readonly property string labelText: known ? dataState.percent + "%" : "?"
    readonly property string fillRole: plugged ? "plug" : severity === "critical" ? "criticalFill" : severity === "low" ? "lowFill" : "batteryFill"
    readonly property color fillColor: fillRole === "criticalFill" ? theme.danger
        : fillRole === "lowFill" ? theme.warning : theme.accent
    readonly property real interiorWidth: frame.width - 4
    Item {
        id: power
        objectName: battery.plugged ? "batteryPlug" : "batteryBolt"
        x: 10 - width
        y: (battery.height - height) / 2
        width: battery.plugged ? 10 : 7
        height: battery.plugged ? width * 21 / 22 : width * 15 / 10
        readonly property string artwork: battery.plugged ? "status-plug" : "status-bolt"
        visible: battery.powerGlyph
        SvgArt {
            anchors.fill: parent
            artwork: power.artwork; renderScale: battery.renderScale; theme: battery.theme
        }
    }
    Rectangle {
        id: frame
        objectName: "batteryFrame"
        x: 12; y: (battery.height - height) / 2
        width: 30; height: 16; radius: 4
        color: battery.theme.surfaceAlt
        border.width: 1
        border.color: battery.severity === "normal" || battery.plugged ? battery.theme.borderStrong : battery.fillColor
    }
    Rectangle {
        id: fill
        objectName: "batteryFill"
        x: frame.x + 2; y: frame.y + 2
        width: battery.known ? battery.interiorWidth * Math.max(0, Math.min(100, battery.dataState.percent)) / 100 : 0
        height: frame.height - 4
        radius: Math.min(2.5, width / 2)
        color: battery.fillColor
        opacity: !battery.showPercent ? 0.78 : battery.severity === "normal" ? 0.3 : 0.45
        visible: battery.known && width > 0
    }
    Rectangle {
        x: frame.x + frame.width; y: (battery.height - height) / 2
        width: 2; height: 6; radius: 1
        color: battery.theme.borderStrong
    }
    SvgLabel {
        id: label
        objectName: "batteryLabel"
        anchorX: frame.x + frame.width / 2
        baselineY: battery.height / 2 + 4
        metric: battery.theme.typeScale.caption2; logicalSize: 11; tracking: 0
        weight: 700; centered: true; font.features: ({"tnum": 1})
        color: battery.theme.ink; typeface: battery.typeface
        text: battery.known ? String(battery.dataState.percent) : "?"
        visible: battery.showPercent
    }
    Accessible.role: Accessible.StaticText
    Accessible.name: battery.plugged ? "Живлення від мережі, " + battery.labelText : battery.charging ? "Заряджається, " + battery.labelText : "Батарея, " + battery.labelText
}
