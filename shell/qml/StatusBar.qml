// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 768; height: theme.statusHeight
    required property var settings
    required property var theme
    required property var live
    required property real renderScale
    property var timePrefs: ({format24:true,style:"large"})
    readonly property string clockText: {
        const raw=panel.live.clock || ""
        if (timePrefs.format24!==false || !/^\\d{2}:\\d{2}$/.test(raw)) return raw
        const h=Number(raw.slice(0,2))
        return String(h%12 || 12)+raw.slice(2)+(h<12?" AM":" PM")
    }
    property bool compactClock: true
    property real clockExpansion: 0
    readonly property bool clockAnimating: clockMotion.running
    function setClockCompact(compact, animate) {
        if (animate && compactClock === compact) return
        clockMotion.stop()
        compactClock = compact
        if (animate) {
            clockMotion.from = clockExpansion
            clockMotion.to = compact ? 0 : 1
            clockMotion.start()
        } else {
            clockExpansion = compact ? 0 : 1
        }
    }
    NumberAnimation {
        id: clockMotion
        target: panel; property: "clockExpansion"
        duration: 180; easing.type: Easing.InOutQuad
    }
    readonly property real targetSize: theme.touchTarget
    readonly property real inkOffset: (height - 24) / 2

    property int volume: -1
    property bool muted: false
    property var icons: ({volume:true,bluetooth:true,wifi:true,percent:true})
    signal shadeRequested()
    readonly property var devices: live.bluetooth === "on" ? (live.bluetoothDevices || []) : []
    readonly property int overflow: devices.length ? Math.max(0, live.bluetoothExtra || 0) : 0
    readonly property string bandLabel: live.wifi.state === "up" ? (live.wifiBand || "") : ""
    Row {
        id: symbols
        objectName: "statusSymbols"
        anchors.right: parent.right; anchors.rightMargin: 12
        height: panel.height; spacing: 4
        SoundGlyph {
            objectName: "statusSoundTarget"
            y: (panel.height - height) / 2
            visible: panel.icons.volume && panel.volume >= 0
            level: panel.volume; muted: panel.muted
            theme: panel.theme; renderScale: panel.renderScale
        }
        Row {
            id: bluetoothGroup
            objectName: "statusBluetoothTarget"
            height: panel.height; spacing: 3
            visible: panel.icons.bluetooth && panel.live.bluetooth !== "absent"
            Item {
                visible: panel.devices.length === 0
                width: 16; height: panel.height
                SvgArt { anchors.centerIn: parent; width: 14.166666; height: 20; artwork: "status-bt"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.bluetooth === "on" }
                SvgArt { anchors.centerIn: parent; width: 14.166666; height: 20; artwork: "status-bt-off"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.bluetooth === "off" }
                SvgLabel { anchorX: 8; baselineY: 17 + panel.inkOffset; metric: panel.theme.typeScale.footnote; weight: 600; centered: true; color: panel.theme.colorFor("status"); typeface: panel.settings.font; text: "?"; visible: panel.live.bluetooth === "unknown" }
            }
            Repeater {
                model: 2
                delegate: Row {
                    id: device
                    required property int index
                    readonly property var details: panel.devices[index] || null
                    visible: details !== null
                    height: panel.height; spacing: 1
                    readonly property var allowed: ["headphones","headset","earbuds","neckband","speaker","keyboard","mouse","phone","other"]
                    readonly property bool hasBattery: details !== null && details.percent >= 0 && details.percent <= 100
                    objectName: "statusBluetoothDevice"
                    SvgArt {
                        y: (device.height - height) / 2; width: 18; height: width * 22 / 20
                        artwork: "status-device-" + (device.details && device.allowed.includes(device.details.kind) ? device.details.kind : "other")
                        theme: panel.theme; renderScale: panel.renderScale
                    }
                    Text {
                        id: devicePercent
                        objectName: "statusBluetoothPercent"
                        visible: device.hasBattery; height: device.height
                        text: device.hasBattery ? device.details.percent + "%" : ""
                        width: Math.min(22, devicePercentMetrics.advanceWidth)
                        fontSizeMode: Text.HorizontalFit; minimumPixelSize: 8
                        verticalAlignment: Text.AlignVCenter
                        font.family: panel.settings.font; font.pixelSize: 10; font.weight: Font.DemiBold
                        color: panel.theme.colorFor("status"); textFormat: Text.PlainText
                    }
                    TextMetrics { id: devicePercentMetrics; font: devicePercent.font; text: devicePercent.text }
                }
            }
            Text {
                id: extraLabel
                objectName: "statusBluetoothExtra"
                visible: panel.overflow > 0
                text: panel.overflow > 99 ? "+99+" : "+" + panel.overflow
                width: Math.min(23, extraMetrics.advanceWidth)
                fontSizeMode: Text.HorizontalFit; minimumPixelSize: 8
                height: panel.height; verticalAlignment: Text.AlignVCenter
                font.family: panel.settings.font; font.pixelSize: 10; font.weight: Font.DemiBold
                color: panel.theme.colorFor("status")
                Accessible.name: "Ще пристроїв: " + panel.overflow
            }
            TextMetrics { id: extraMetrics; font: extraLabel.font; text: extraLabel.text }
        }
        Item {
            id: wifiGroup
            objectName: "statusWifiTarget"
            visible: panel.icons.wifi
            width: panel.bandLabel ? 22 + frequencyLabel.width : 20; height: panel.height
            SvgArt { x: 0; y: 3.25 + panel.inkOffset; width: 20; height: 17.5; artwork: "status-wifi-dot"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" }
            SvgArt { x: 0; y: 3.25 + panel.inkOffset; width: 20; height: 17.5; artwork: "status-wifi-1"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 1 }
            SvgArt { x: 0; y: 3.25 + panel.inkOffset; width: 20; height: 17.5; artwork: "status-wifi-2"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 2 }
            SvgArt { x: 0; y: 3.25 + panel.inkOffset; width: 20; height: 17.5; artwork: "status-wifi-3"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "up" && panel.live.wifi.arcs >= 3 }
            SvgArt { x: 0; y: 3.25 + panel.inkOffset; width: 20; height: 17.5; artwork: "status-wifi-off"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.live.wifi.state === "down" }
            SvgLabel { anchorX: 10; baselineY: 17 + panel.inkOffset; metric: panel.theme.typeScale.footnote; weight: 600; centered: true; color: panel.theme.colorFor("status"); typeface: panel.settings.font; text: "?"; visible: panel.live.wifi.state === "unknown" }
            Text {
                id: frequencyLabel
                objectName: "statusWifiBand"
                x: 22; width: Math.min(18, frequencyMetrics.advanceWidth); height: panel.height; verticalAlignment: Text.AlignVCenter
                fontSizeMode: Text.HorizontalFit; minimumPixelSize: 8
                text: panel.bandLabel; visible: text !== ""
                font.family: panel.settings.font; font.pixelSize: 11; font.weight: Font.DemiBold
                color: panel.theme.colorFor("status")
            }
            TextMetrics { id: frequencyMetrics; font: frequencyLabel.font; text: frequencyLabel.text }
        }
        Battery { showPercent: panel.icons.percent; dataState: panel.live.battery; theme: panel.theme; typeface: panel.settings.font; renderScale: panel.renderScale }
    }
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
        text: panel.clockText
        shown: panel.compactClock && !panel.clockAnimating
    }
    Item {
        id: clockTransform
        objectName: "clockTransform"
        width: panel.width
        y: panel.clockTop * (1 - scale)
        transformOrigin: Item.Top
        readonly property real compactScale: smallInk.tightBoundingRect.height /
                                             Math.max(1, largeInk.tightBoundingRect.height)
        scale: compactScale + (1 - compactScale) * panel.clockExpansion
        SvgLabel {
            id: largeClock
            objectName: "homeClock"
            anchorX: 384; baselineY: panel.clockTop - largeInk.tightBoundingRect.y
            metric: panel.theme.typeScale.largeTitle
            logicalSize: panel.timePrefs.style==="compact" || panel.timePrefs.format24===false ? 72 : 96; rowHeight: 116; weight: panel.timePrefs.style==="compact" ? 600 : 800; tracking: -5.52
            centered: true; color: panel.theme.colorFor("primary")
            typeface: panel.settings.font; text: panel.clockText
            shown: !panel.compactClock || panel.clockAnimating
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
