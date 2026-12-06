// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

QtObject {
    id: theme
    property bool asyncAssets: true
    property bool day: false
    property var sceneRoot: null
    property real blend: 0
    property bool initialized: false
    property bool preparing: false
    property int preparationTicks: 0
    property bool stableDay: false
    Component.onCompleted: {
        blend = day ? 1 : 0
        stableDay = day
        initialized = true
    }
    onDayChanged: {
        if (!initialized) return
        preparing = true
        preparationTicks = 0
    }
    function assetsReady(item) {
        if (!item || !item.visible) return true
        if (item.objectName === "svgAsset" && !item.ready) return false
        for (let i=0; i<item.children.length; ++i)
            if (!assetsReady(item.children[i])) return false
        return true
    }
    function assetsFailed(item) {
        if (!item || !item.visible) return false
        if (item.objectName === "svgAsset" && item.failed) return true
        for (let i=0; i<item.children.length; ++i)
            if (assetsFailed(item.children[i])) return true
        return false
    }
    function cancelPreparation() {
        console.warn("Тон: ресурс не готовий; збережено попередню палітру")
        blend = stableDay ? 1 : 0
        preparing = false
    }
    function preparationStep() {
        if (!preparing) return
        preparationTicks += 1
        if (assetsFailed(sceneRoot)) {
            cancelPreparation()
        } else if (assetsReady(sceneRoot)) {
            blend = day ? 1 : 0
            stableDay = day
            preparing = false
        } else if (preparationTicks >= 625) {
            cancelPreparation()
        }
    }
    property Timer waitForAssets: Timer {
        interval: 16
        repeat: true
        running: theme.preparing
        onTriggered: theme.preparationStep()
    }

    // Dynamic Type Large metrics in logical points. Liberation Sans
    // remains the font; Qt selects its closest installed weight.
    readonly property var typeScale: ({
        largeTitle: {size:34, line:41, tracking:0.41, weight:400},
        title1: {size:28, line:34, tracking:0.38, weight:400},
        title2: {size:22, line:28, tracking:-0.26, weight:400},
        title3: {size:20, line:25, tracking:-0.45, weight:400},
        headline: {size:17, line:22, tracking:-0.43, weight:600},
        body: {size:17, line:22, tracking:-0.43, weight:400},
        callout: {size:16, line:21, tracking:-0.31, weight:400},
        subheadline: {size:15, line:20, tracking:-0.23, weight:400},
        footnote: {size:13, line:18, tracking:-0.08, weight:400},
        caption1: {size:12, line:16, tracking:0, weight:400},
        caption2: {size:11, line:13, tracking:0.06, weight:400}
    })
    readonly property real cardRadius: 26
    readonly property real iconCornerFraction: 0.224
    readonly property real statusHeight: 24
    readonly property real gestureInset: 20
    readonly property real touchTarget: 44
    readonly property real screenMargin: 24
    readonly property color widgetStart: Qt.rgba((48*(1-blend)+250*blend)/255,
        (74*(1-blend)+252*blend)/255, (86*(1-blend)+252*blend)/255, .86*(1-blend)+.90*blend)
    readonly property color widgetEnd: Qt.rgba((20*(1-blend)+250*blend)/255,
        (40*(1-blend)+252*blend)/255, (50*(1-blend)+252*blend)/255, .96*(1-blend)+.90*blend)
    readonly property color widgetLine: {
        const c = colorFor("line")
        return Qt.rgba(c.r,c.g,c.b,.4*(1-blend)+blend)
    }
    readonly property color projectFill: {
        const c = colorFor("accentSoft")
        return Qt.rgba(c.r,c.g,c.b,.75*(1-blend)+blend)
    }
    readonly property color searchFill: Qt.rgba((177*(1-blend)+250*blend)/255,
        (215*(1-blend)+252*blend)/255, (221*(1-blend)+252*blend)/255, .1*(1-blend)+.9*blend)
    readonly property color searchLine: Qt.rgba((145*(1-blend)+203*blend)/255,
        (169*(1-blend)+214*blend)/255, (177*(1-blend)+219*blend)/255, .25*(1-blend)+blend)

    readonly property var nightPalette: ({
    "primary": "#F2F6F5",
    "date": "#C5D5DA",
    "city": "#D1DFE3",
    "muted": "#B9CED5",
    "amber": "#EAC17A",
    "body": "#EDF4F4",
    "search": "#A3BBC3",
    "overlay": "#0B1722",
    "backdrop": "#060A10",
    "status": "#E4EEEE",
    "batteryEmptyInk": "#E4EEEE",
    "batteryFilledInk": "#10222F",
    "batteryFill": "#BDE4D9",
    "lowFill": "#EAC17A",
    "criticalFill": "#FFAAA2",
    "plug": "#87E2A8",
    "accent": "#7FE2CC",
    "accentSoft": "#0E202D",
    "card": "#304A56",
    "line": "#66858B",
    "sky0": "#0A1723", "skyMid": "#153541", "skyEnd": "#09141F",
    "skyGlow": "#508D91", "skyWave": "#0B1C28"
})
    readonly property var dayPalette: ({
    "primary": "#14213A",
    "date": "#49596B",
    "city": "#49596B",
    "muted": "#49596B",
    "amber": "#895300",
    "body": "#14213A",
    "search": "#49596B",
    "overlay": "#FAFCFC",
    "backdrop": "#E6F1F1",
    "status": "#14213A",
    "batteryEmptyInk": "#14213A",
    "batteryFilledInk": "#FAFCFC",
    "batteryFill": "#176353",
    "lowFill": "#895300",
    "criticalFill": "#B3261E",
    "plug": "#176539",
    "accent": "#176353",
    "accentSoft": "#DCEFE9",
    "card": "#FAFCFC",
    "line": "#CBD6DB",
    "sky0": "#E6F1F1", "skyMid": "#C3DDD9", "skyEnd": "#B3CCD3",
    "skyGlow": "#FFFFFF", "skyWave": "#86ADB3"
})
    readonly property var dayAssets: ["background", "weather-card", "calendar-card", "home-card", "projects-card", "weather-symbol", "calendar-details", "home-chevron", "projects-chevron", "dock-panel", "dock-divider", "search-field", "search-glyph", "page-indicator", "indicator-1", "indicator-2", "indicator-3", "indicator-4", "project-tile-1", "project-tile-2", "project-tile-3", "project-tile-4", "status-bell", "status-notification", "status-mail", "status-muted", "status-sound", "status-bt", "status-bt-off", "status-wifi-1", "status-wifi-2", "status-wifi-3", "status-wifi-dot", "status-wifi-off", "status-gear", "status-battery-outline", "status-battery-low", "status-battery-critical", "status-plug", "status-bolt"]
    function hasDay(artwork) { return dayAssets.indexOf(artwork) >= 0 }
    function channel(hex, i) { return parseInt(hex.slice(i, i + 2), 16) / 255 }
    function colorFor(role) {
        const a = nightPalette[role], b = dayPalette[role], t = blend
        return Qt.rgba(channel(a, 1) * (1-t) + channel(b, 1) * t,
                       channel(a, 3) * (1-t) + channel(b, 3) * t,
                       channel(a, 5) * (1-t) + channel(b, 5) * t, 1)
    }
    function projectColor(value) {
        // Preserve configured night colors; map the two original status
        // colors to their corresponding day roles, leaving custom ones alone.
        const v = value.toUpperCase()
        if (v === nightPalette.accent) return colorFor("accent")
        if (v === nightPalette.amber) return colorFor("amber")
        return value
    }
    readonly property color dockFill: Qt.rgba((102*(1-blend)+250*blend)/255,
        (131*(1-blend)+252*blend)/255, (143*(1-blend)+252*blend)/255, .23*(1-blend)+.90*blend)
    readonly property color dockLine: Qt.rgba((142*(1-blend)+203*blend)/255,
        (172*(1-blend)+214*blend)/255, (182*(1-blend)+219*blend)/255, .4*(1-blend)+blend)
    readonly property real overlayOpacity: .78 * (1-blend) + .68 * blend
}
