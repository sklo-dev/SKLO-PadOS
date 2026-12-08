// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 768; height: theme.statusHeight
    required property var settings
    required property var theme
    required property var live
    required property real renderScale
    property bool compactClock: false
    property bool animateClock: false
    readonly property real targetSize: theme.touchTarget
    readonly property real inkOffset: (height - 24) / 2

    property int volume: -1
    property bool muted: false
    property var icons: ({volume:true,bluetooth:true,wifi:true,percent:true})
    signal shadeRequested()
    Item {
        objectName: "statusSoundTarget"
        visible: panel.icons.volume && panel.volume >= 0
        x: 524; y: 0; width: panel.targetSize; height: panel.height
        SvgArt { x: 11; y: 1.88 + panel.inkOffset; width: 22; height: 20.24; artwork: "status-muted"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.muted || panel.volume === 0 }
        SvgArt { x: 11; y: 1.88 + panel.inkOffset; width: 22; height: 20.24; artwork: "status-sound"; renderScale: panel.renderScale; theme: panel.theme; visible: !panel.muted && panel.volume > 0 }
    }
    Item {
        objectName: "statusBluetoothTarget"
        visible: panel.icons.bluetooth && panel.live.bluetooth !== "absent"
        x: 568; y: 0; width: panel.targetSize; height: panel.height
        SvgArt { x: 14.916667; y: 2 + panel.inkOffset; width: 14.166666; height: 20; artwork: "status-bt"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.bluetooth === "on" }
        SvgArt { x: 14.916667; y: 2 + panel.inkOffset; width: 14.166666; height: 20; artwork: "status-bt-off"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.bluetooth === "off" }
        SvgLabel { anchorX: 22; baselineY: 17 + panel.inkOffset; metric: panel.theme.typeScale.footnote; weight: 600; centered: true; color: panel.theme.colorFor("status"); typeface: panel.settings.font; text: "?"; visible: panel.live.bluetooth === "unknown" }
    }
    Item {
        objectName: "statusWifiTarget"
        visible: panel.icons.wifi
        x: 612; y: 0; width: panel.targetSize; height: panel.height
        SvgArt { x: 12; y: 3.25 + panel.inkOffset; width: 20; height: 17.5; artwork: "status-wifi-dot"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" }
        SvgArt { x: 12; y: 3.25 + panel.inkOffset; width: 20; height: 17.5; artwork: "status-wifi-1"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 1 }
        SvgArt { x: 12; y: 3.25 + panel.inkOffset; width: 20; height: 17.5; artwork: "status-wifi-2"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 2 }
        SvgArt { x: 12; y: 3.25 + panel.inkOffset; width: 20; height: 17.5; artwork: "status-wifi-3"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 3 }
        SvgArt { x: 12; y: 3.25 + panel.inkOffset; width: 20; height: 17.5; artwork: "status-wifi-off"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "down" }
        SvgLabel { anchorX: 22; baselineY: 17 + panel.inkOffset; metric: panel.theme.typeScale.footnote; weight: 600; centered: true; color: panel.theme.colorFor("status"); typeface: panel.settings.font; text: "?"; visible: panel.live.wifi.state === "unknown" }
    }
    Battery { showPercent: panel.icons.percent; x: 656; y: 0; dataState: panel.live.battery; theme: panel.theme; typeface: panel.settings.font; renderScale: panel.renderScale }
    // Both endpoints share the optical top. Scale the large glyphs around
    // that point during the transition, then use the native small face.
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
    readonly property real clockTop: 17 + panel.inkOffset + smallInk.tightBoundingRect.y
    SvgLabel {
        id: smallClock
        objectName: "statusClock"
        anchorX: 384; baselineY: 17 + panel.inkOffset; metric: panel.theme.typeScale.subheadline
        weight: 600; centered: true
        color: panel.theme.colorFor("primary"); typeface: panel.settings.font
        text: panel.live.clock
        shown: panel.compactClock && !(panel.animateClock && clockMotion.running)
    }
    Item {
        id: clockTransform
        objectName: "clockTransform"
        width: panel.width
        y: panel.clockTop * (1 - scale)
        transformOrigin: Item.Top
        scale: panel.compactClock ? smallInk.tightBoundingRect.height /
                                    Math.max(1, largeInk.tightBoundingRect.height) : 1
        Behavior on scale {
            enabled: panel.animateClock
            NumberAnimation {
                id: clockMotion
                duration: 120; easing.type: Easing.InOutQuad
            }
        }
        SvgLabel {
            id: largeClock
            objectName: "homeClock"
            anchorX: 384; baselineY: panel.clockTop - largeInk.tightBoundingRect.y
            metric: panel.theme.typeScale.largeTitle
            logicalSize: 96; rowHeight: 116; weight: 800; tracking: -5.52
            centered: true; color: panel.theme.colorFor("primary")
            typeface: panel.settings.font; text: panel.live.clock
            shown: !panel.compactClock || (panel.animateClock && clockMotion.running)
        }
    }
    MouseArea {
        objectName: "statusGestureTarget"
        width: parent.width; height: panel.height
        property real startY: 0
        property real startX: 0
        onPressed: function(mouse) { startX=mouse.x;startY=mouse.y }
        onReleased: function(mouse) {
            const dx=mouse.x-startX,dy=mouse.y-startY
            if ((Math.abs(dx)<20 && Math.abs(dy)<20) || (dy>=24 && dy>Math.abs(dx)))
                panel.shadeRequested()
        }
        preventStealing: true
    }
}
