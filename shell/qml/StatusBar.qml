// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 480
    height: 640
    required property var settings
    required property real renderScale
    SvgArt { x: 12; y: 5; width: 456; height: 37; artwork: "status-symbols"; renderScale: panel.renderScale }
    SvgLabel { anchorX: 411; baselineY: 27; logicalSize: 10; weight: 750; tracking: 0; centered: true; color: "#10222F"; typeface: panel.settings.font; text: panel.settings.batteryPercent + "%" }
}
