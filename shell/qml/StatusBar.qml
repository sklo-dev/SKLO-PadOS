// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 768; height: theme.statusHeight
    required property var settings
    required property var theme
    required property var live
    required property real renderScale
    property bool isApps: false
    signal settingsRequested()
    readonly property real targetSize: theme.touchTarget

    Item {
        objectName: "statusBellTarget"
        x: 24; y: 0; width: panel.targetSize; height: panel.targetSize
        Item {
            x: (parent.width-width)/2
            // Both SVGs share a viewBox with transparent padding.
            y: (panel.height-height)/2 + 0.72
            width: 18; height: width*37/25
            SvgArt { anchors.fill: parent; artwork: "status-bell"; renderScale: panel.renderScale; theme: panel.theme }
            SvgArt { anchors.fill: parent; artwork: "status-notification"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.settings.status.notification }
        }
    }
    Item {
        objectName: "statusMailTarget"
        x: 68; y: 0; width: panel.targetSize; height: panel.targetSize
        SvgArt { x: 12; y: 3.5; width: 20; height: 17; artwork: "status-mail"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.settings.status.mail }
    }
    Item {
        objectName: "statusSoundTarget"
        x: 480; y: 0; width: panel.targetSize; height: panel.targetSize
        SvgArt { x: 11; y: 1.88; width: 22; height: 20.24; artwork: "status-muted"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.settings.status.muted }
        SvgArt { x: 11; y: 1.88; width: 22; height: 20.24; artwork: "status-sound"; renderScale: panel.renderScale; theme: panel.theme; visible: !panel.settings.status.muted }
    }
    Item {
        objectName: "statusBluetoothTarget"
        x: 524; y: 0; width: panel.targetSize; height: panel.targetSize
        SvgArt { x: 14.916667; y: 2; width: 14.166666; height: 20; artwork: "status-bt"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.bluetooth === "on" }
        SvgArt { x: 14.916667; y: 2; width: 14.166666; height: 20; artwork: "status-bt-off"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.bluetooth === "off" }
        SvgLabel { anchorX: 22; baselineY: 17; metric: panel.theme.typeScale.footnote; weight: 600; centered: true; color: panel.theme.colorFor("status"); typeface: panel.settings.font; text: "?"; visible: panel.live.bluetooth === "unknown" }
    }
    Item {
        objectName: "statusWifiTarget"
        x: 568; y: 0; width: panel.targetSize; height: panel.targetSize
        SvgArt { x: 12; y: 3.25; width: 20; height: 17.5; artwork: "status-wifi-dot"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" }
        SvgArt { x: 12; y: 3.25; width: 20; height: 17.5; artwork: "status-wifi-1"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 1 }
        SvgArt { x: 12; y: 3.25; width: 20; height: 17.5; artwork: "status-wifi-2"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 2 }
        SvgArt { x: 12; y: 3.25; width: 20; height: 17.5; artwork: "status-wifi-3"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 3 }
        SvgArt { x: 12; y: 3.25; width: 20; height: 17.5; artwork: "status-wifi-off"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "down" }
        SvgLabel { anchorX: 22; baselineY: 17; metric: panel.theme.typeScale.footnote; weight: 600; centered: true; color: panel.theme.colorFor("status"); typeface: panel.settings.font; text: "?"; visible: panel.live.wifi.state === "unknown" }
    }
    Battery { x: 612; y: 0; dataState: panel.live.battery; theme: panel.theme; typeface: panel.settings.font; renderScale: panel.renderScale }
    Item {
        objectName: "settingsGear"
        x: 700; y: 0; width: panel.targetSize; height: panel.targetSize
        activeFocusOnTab: true
        SvgArt { x: 9.5; y: -2; width: 25; height: 28.030303; artwork: "status-gear"; renderScale: panel.renderScale; theme: panel.theme }
        TapHandler { onTapped: panel.settingsRequested() }
        Keys.onPressed: function(event) {
            if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
                panel.settingsRequested(); event.accepted = true
            }
        }
        Accessible.role: Accessible.Button
        Accessible.name: "Налаштування"
    }
    SvgLabel { objectName: "statusClock"; anchorX: 384; baselineY: 17; metric: panel.theme.typeScale.subheadline; weight: 600; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.live.clock; shown: panel.isApps }
}
