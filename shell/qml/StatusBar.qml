// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 768
    height: 1024
    required property var settings
    required property var theme
    required property var live
    required property real renderScale
    property bool isApps: false
    signal settingsRequested()

    // No filled background or separator. All original anchor positions are
    // unchanged; absent Bluetooth leaves its slot empty.
    SvgArt { x: 19.2; y: 8; width: 40; height: 59.2; artwork: "status-bell"; renderScale: panel.renderScale; theme: panel.theme }
    SvgArt { x: 19.2; y: 8; width: 40; height: 59.2; artwork: "status-notification"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.settings.status.notification }
    SvgArt { x: 67.2; y: 22.4; width: 32; height: 27.2; artwork: "status-mail"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.settings.status.mail }
    SvgArt { x: 507.2; y: 17.6; width: 40; height: 36.8; artwork: "status-muted"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.settings.status.muted }
    SvgArt { x: 507.2; y: 17.6; width: 40; height: 36.8; artwork: "status-sound"; renderScale: panel.renderScale; theme: panel.theme; visible: !panel.settings.status.muted }
    SvgArt { x: 550.4; y: 17.6; width: 27.2; height: 38.4; artwork: "status-bt"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.bluetooth === "on" }
    SvgArt { x: 550.4; y: 17.6; width: 27.2; height: 38.4; artwork: "status-bt-off"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.bluetooth === "off" }
    SvgLabel { anchorX: 563.2; baselineY: 44.8; logicalSize: 22.4; weight: 650; tracking: 0; centered: true; color: panel.theme.colorFor("status"); typeface: panel.settings.font; text: "?"; visible: panel.live.bluetooth === "unknown" }
    SvgArt { x: 584; y: 19.2; width: 38.4; height: 33.6; artwork: "status-wifi-dot"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" }
    SvgArt { x: 584; y: 19.2; width: 38.4; height: 33.6; artwork: "status-wifi-1"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 1 }
    SvgArt { x: 584; y: 19.2; width: 38.4; height: 33.6; artwork: "status-wifi-2"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 2 }
    SvgArt { x: 584; y: 19.2; width: 38.4; height: 33.6; artwork: "status-wifi-3"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 3 }
    SvgArt { x: 584; y: 19.2; width: 38.4; height: 33.6; artwork: "status-wifi-off"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "down" }
    SvgLabel { anchorX: 603.2; baselineY: 44.8; logicalSize: 22.4; weight: 650; tracking: 0; centered: true; color: panel.theme.colorFor("status"); typeface: panel.settings.font; text: "?"; visible: panel.live.wifi.state === "unknown" }
    Battery { dataState: panel.live.battery; theme: panel.theme; typeface: panel.settings.font; renderScale: panel.renderScale }
    SvgArt { x: 696; y: 8; width: 52.8; height: 59.2; artwork: "status-gear"; renderScale: panel.renderScale; theme: panel.theme }
    Item {
        objectName: "settingsGear"
        x: 696; y: 8; width: 52.8; height: 59.2
        activeFocusOnTab: true
        TapHandler { onTapped: panel.settingsRequested() }
        Keys.onPressed: function(event) {
            if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
                panel.settingsRequested(); event.accepted = true
            }
        }
        Accessible.role: Accessible.Button
        Accessible.name: "Налаштування"
    }
    SvgLabel { anchorX: 384; baselineY: 46.4; logicalSize: 36.8; weight: 750; tracking: -1.12; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.live.clock; shown: panel.isApps }
}
