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
        x: 524; y: 0; width: panel.targetSize; height: panel.targetSize
        SvgArt { x: 11; y: 1.88; width: 22; height: 20.24; artwork: "status-muted"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.settings.status.muted }
        SvgArt { x: 11; y: 1.88; width: 22; height: 20.24; artwork: "status-sound"; renderScale: panel.renderScale; theme: panel.theme; visible: !panel.settings.status.muted }
    }
    Item {
        objectName: "statusBluetoothTarget"
        x: 568; y: 0; width: panel.targetSize; height: panel.targetSize
        SvgArt { x: 14.916667; y: 2; width: 14.166666; height: 20; artwork: "status-bt"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.bluetooth === "on" }
        SvgArt { x: 14.916667; y: 2; width: 14.166666; height: 20; artwork: "status-bt-off"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.bluetooth === "off" }
        SvgLabel { anchorX: 22; baselineY: 17; metric: panel.theme.typeScale.footnote; weight: 600; centered: true; color: panel.theme.colorFor("status"); typeface: panel.settings.font; text: "?"; visible: panel.live.bluetooth === "unknown" }
    }
    Item {
        objectName: "statusWifiTarget"
        x: 612; y: 0; width: panel.targetSize; height: panel.targetSize
        SvgArt { x: 12; y: 3.25; width: 20; height: 17.5; artwork: "status-wifi-dot"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" }
        SvgArt { x: 12; y: 3.25; width: 20; height: 17.5; artwork: "status-wifi-1"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 1 }
        SvgArt { x: 12; y: 3.25; width: 20; height: 17.5; artwork: "status-wifi-2"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 2 }
        SvgArt { x: 12; y: 3.25; width: 20; height: 17.5; artwork: "status-wifi-3"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 3 }
        SvgArt { x: 12; y: 3.25; width: 20; height: 17.5; artwork: "status-wifi-off"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "down" }
        SvgLabel { anchorX: 22; baselineY: 17; metric: panel.theme.typeScale.footnote; weight: 600; centered: true; color: panel.theme.colorFor("status"); typeface: panel.settings.font; text: "?"; visible: panel.live.wifi.state === "unknown" }
    }
    Battery { x: 656; y: 0; dataState: panel.live.battery; theme: panel.theme; typeface: panel.settings.font; renderScale: panel.renderScale }
    // One clock source and shared optical top. The two presentations are
    // mutually exclusive; no animation, and no separate clock in Home.
    readonly property string clockReference: "00:00"
    TextMetrics {
        id: smallInk
        font: smallClock.font
        text: panel.clockReference
    }
    TextMetrics {
        id: largeInk
        font: largeClock.font
        text: panel.clockReference
    }
    readonly property real clockTop: 17 + smallInk.tightBoundingRect.y
    SvgLabel {
        id: smallClock
        objectName: "statusClock"
        anchorX: 384; baselineY: 17; metric: panel.theme.typeScale.subheadline
        weight: 600; centered: true
        color: panel.theme.colorFor("primary"); typeface: panel.settings.font
        text: panel.live.clock; shown: panel.isApps
        TextMetrics { id: smallTimeInk; font: smallClock.font; text: smallClock.text }
        transform: Scale {
            origin.y: smallClock.baselineOffset
            yScale: smallTimeInk.tightBoundingRect.y < 0
                    ? smallInk.tightBoundingRect.y / smallTimeInk.tightBoundingRect.y : 1
        }
    }
    SvgLabel {
        id: largeClock
        objectName: "homeClock"
        anchorX: 384; baselineY: panel.clockTop - largeInk.tightBoundingRect.y
        metric: panel.theme.typeScale.largeTitle
        logicalSize: 96; rowHeight: 116; weight: 800; tracking: -5.52
        centered: true; color: panel.theme.colorFor("primary")
        typeface: panel.settings.font; text: panel.live.clock; shown: !panel.isApps
        // Round digits overshoot flat ones. Match the reference ink height
        // above the baseline while keeping the baseline itself fixed.
        TextMetrics { id: largeTimeInk; font: largeClock.font; text: largeClock.text }
        transform: Scale {
            origin.y: largeClock.baselineOffset
            yScale: largeTimeInk.tightBoundingRect.y < 0
                    ? largeInk.tightBoundingRect.y / largeTimeInk.tightBoundingRect.y : 1
        }
    }
}
