// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 480
    height: 640
    required property var settings
    required property var theme
    required property var live
    required property real renderScale
    property bool isApps: false
    property bool animate: true
    signal settingsRequested()

    // No filled background or separator. All original anchor positions are
    // unchanged; absent Bluetooth leaves its slot empty.
    SvgArt { x: 12; y: 5; width: 25; height: 37; artwork: "status-bell"; renderScale: panel.renderScale; theme: panel.theme }
    SvgArt { x: 12; y: 5; width: 25; height: 37; artwork: "status-notification"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.settings.status.notification }
    SvgArt { x: 42; y: 14; width: 20; height: 17; artwork: "status-mail"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.settings.status.mail }
    SvgArt { x: 317; y: 11; width: 25; height: 23; artwork: "status-muted"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.settings.status.muted }
    SvgArt { x: 317; y: 11; width: 25; height: 23; artwork: "status-sound"; renderScale: panel.renderScale; theme: panel.theme; visible: !panel.settings.status.muted }
    SvgArt { x: 344; y: 11; width: 17; height: 24; artwork: "status-bt"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.bluetooth === "on" }
    SvgArt { x: 344; y: 11; width: 17; height: 24; artwork: "status-bt-off"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.bluetooth === "off" }
    SvgLabel { anchorX: 352; baselineY: 28; logicalSize: 14; weight: 650; tracking: 0; centered: true; color: panel.theme.colorFor("status"); typeface: panel.settings.font; text: "?"; visible: panel.live.bluetooth === "unknown" }
    SvgArt { x: 365; y: 12; width: 24; height: 21; artwork: "status-wifi-dot"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" }
    SvgArt { x: 365; y: 12; width: 24; height: 21; artwork: "status-wifi-1"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 1 }
    SvgArt { x: 365; y: 12; width: 24; height: 21; artwork: "status-wifi-2"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 2 }
    SvgArt { x: 365; y: 12; width: 24; height: 21; artwork: "status-wifi-3"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 3 }
    SvgArt { x: 365; y: 12; width: 24; height: 21; artwork: "status-wifi-off"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "down" }
    SvgLabel { anchorX: 377; baselineY: 28; logicalSize: 14; weight: 650; tracking: 0; centered: true; color: panel.theme.colorFor("status"); typeface: panel.settings.font; text: "?"; visible: panel.live.wifi.state === "unknown" }
    Battery { dataState: panel.live.battery; theme: panel.theme; typeface: panel.settings.font; renderScale: panel.renderScale }
    SvgArt { x: 435; y: 5; width: 33; height: 37; artwork: "status-gear"; renderScale: panel.renderScale; theme: panel.theme }
    Item {
        objectName: "settingsGear"
        x: 435; y: 5; width: 33; height: 37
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
    SvgLabel { anchorX: 240; baselineY: 29; logicalSize: 23; weight: 750; tracking: -.7; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.live.clock; shown: panel.isApps; animateVisibility: panel.animate }
}
