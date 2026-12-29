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
    readonly property real statusHeight: 30
    readonly property real gestureInset: 20
    readonly property real touchTarget: 44
    readonly property real screenMargin: 24

    // Радіуси, відступи й кеглі нового вигляду.
    readonly property real radiusSmall: 8
    readonly property real radiusControl: 12
    readonly property real radiusPanel: 16
    readonly property real radiusLarge: 22
    readonly property real radiusDialog: cardRadius
    readonly property real radiusPill: 999
    readonly property real spaceXs: 4
    readonly property real spaceSm: 8
    readonly property real spaceMd: 12
    readonly property real spaceLg: 16
    readonly property real spaceXl: 20
    readonly property real spaceXxl: 24
    readonly property real controlHeight: touchTarget
    readonly property real controlHeightLarge: 52
    readonly property int fontBadge: 11
    readonly property int fontCaption: 13
    readonly property int fontSecondary: 14
    readonly property int fontBody: 16
    readonly property int fontSubtitle: 18
    readonly property int fontTitle: 20
    readonly property int fontHeading: 22
    readonly property int fontDisplay: 26

    // Родини шрифтів: пакети Debian, інакше Liberation.
    property var availableFamilies: Qt.fontFamilies()
    function pickFamily(families, preferred, fallback) {
        return families.indexOf(preferred) >= 0 ? preferred : fallback
    }
    readonly property string fontFamily: pickFamily(availableFamilies, "Manrope", "Liberation Sans")
    readonly property string monoFamily: pickFamily(availableFamilies, "JetBrains Mono", "Liberation Mono")

    // Семантичні токени прототипу: "#RRGGBB" або ["#RRGGBB", прозорість].
    readonly property var nightTokens: ({
        canvas: "#071117", canvasDeep: "#040b10",
        surface: "#101e26", surfaceAlt: "#162933", surfaceRaised: "#1b313d",
        border: ["#7fe2cc", 0.14], borderStrong: ["#7fe2cc", 0.28],
        ink: "#eaf4f2", inkMuted: "#8da7ae", inkSubtle: "#647e86",
        accent: "#7fe2cc", accentHover: "#96ecda", accentSoft: ["#7fe2cc", 0.14], accentInk: "#061e1b",
        danger: "#f28482", dangerSoft: ["#f28482", 0.14], dangerInk: "#3b0f0e",
        warning: "#f2c166", warningSoft: ["#f2c166", 0.16],
        scrim: ["#03090d", 0.78],
        keyBg: "#1a2e38", keyAlt: "#11212a", keyBorder: ["#7fe2cc", 0.12],
        dockBg: ["#101e26", 0.94],
        wave1: "#0c1f29", wave2: "#091720", wave3: "#102a36"
    })
    readonly property var dayTokens: ({
        canvas: "#e9f1f0", canvasDeep: "#dce8e6",
        surface: "#f8fcfb", surfaceAlt: "#ddeae8", surfaceRaised: "#ffffff",
        border: ["#14213a", 0.10], borderStrong: ["#0f766e", 0.28],
        ink: "#14213a", inkMuted: "#4a6270", inkSubtle: "#6e8591",
        accent: "#0f766e", accentHover: "#0d645d", accentSoft: ["#0f766e", 0.11], accentInk: "#ffffff",
        danger: "#c83e3b", dangerSoft: ["#c83e3b", 0.11], dangerInk: "#ffffff",
        warning: "#b7791f", warningSoft: ["#b7791f", 0.14],
        scrim: ["#101e2a", 0.56],
        keyBg: "#ffffff", keyAlt: "#d4e3e1", keyBorder: ["#14213a", 0.12],
        dockBg: ["#f8fcfb", 0.95],
        wave1: "#d4e4e2", wave2: "#c5d9d7", wave3: "#ddebe9"
    })
    function rgbaOf(value) {
        const solid = typeof value === "string"
        const hex = solid ? value : value[0]
        return [channel(hex, 1), channel(hex, 3), channel(hex, 5), solid ? 1 : value[1]]
    }
    function token(name) {
        const a = rgbaOf(nightTokens[name]), b = rgbaOf(dayTokens[name]), t = blend
        return Qt.rgba(a[0] * (1-t) + b[0] * t, a[1] * (1-t) + b[1] * t,
                       a[2] * (1-t) + b[2] * t, a[3] * (1-t) + b[3] * t)
    }
    readonly property color canvas: token("canvas")
    readonly property color canvasDeep: token("canvasDeep")
    readonly property color surface: token("surface")
    readonly property color surfaceAlt: token("surfaceAlt")
    readonly property color surfaceRaised: token("surfaceRaised")
    readonly property color border: token("border")
    readonly property color borderStrong: token("borderStrong")
    readonly property color ink: token("ink")
    readonly property color inkMuted: token("inkMuted")
    readonly property color inkSubtle: token("inkSubtle")
    readonly property color accent: token("accent")
    readonly property color accentHover: token("accentHover")
    readonly property color accentSoft: token("accentSoft")
    readonly property color accentInk: token("accentInk")
    readonly property color danger: token("danger")
    readonly property color dangerSoft: token("dangerSoft")
    readonly property color dangerInk: token("dangerInk")
    readonly property color warning: token("warning")
    readonly property color warningSoft: token("warningSoft")
    readonly property color scrim: token("scrim")
    readonly property color keyBg: token("keyBg")
    readonly property color keyAlt: token("keyAlt")
    readonly property color keyBorder: token("keyBorder")
    readonly property color dockBg: token("dockBg")
    readonly property color wave1: token("wave1")
    readonly property color wave2: token("wave2")
    readonly property color wave3: token("wave3")

    // Старі ролі colorFor() та dock*/search*: поки legacyRoles, наявні
    // екрани мають попередні кольори; false переводить їх на нові токени.
    property bool legacyRoles: false
    readonly property var roleTokens: ({
        primary: "ink", date: "inkMuted", muted: "inkMuted", search: "inkMuted",
        overlay: "surface", backdrop: "canvas", status: "ink",
        batteryEmptyInk: "ink", batteryFilledInk: "accentInk", batteryFill: "accent",
        lowFill: "warning", criticalFill: "danger", plug: "accent",
        accent: "accent", accentSoft: "accentSoft", card: "surface", line: "borderStrong",
        sky0: "canvas", skyMid: "wave3", skyEnd: "canvasDeep",
        skyGlow: "surfaceRaised", skyWave: "wave1"
    })

    readonly property color searchFill: !legacyRoles ? surface : Qt.rgba((177*(1-blend)+250*blend)/255,
        (215*(1-blend)+252*blend)/255, (221*(1-blend)+252*blend)/255, .1*(1-blend)+.9*blend)
    readonly property color searchLine: !legacyRoles ? border : Qt.rgba((145*(1-blend)+203*blend)/255,
        (169*(1-blend)+214*blend)/255, (177*(1-blend)+219*blend)/255, .25*(1-blend)+blend)

    readonly property var nightPalette: ({
    "primary": "#F2F6F5",
    "date": "#C5D5DA",
    "muted": "#B9CED5",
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
    "muted": "#49596B",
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
    readonly property var dayAssets: ["background", "dock-panel", "dock-divider", "search-field", "search-glyph", "page-indicator", "status-muted", "status-sound", "status-bt", "status-bt-off", "status-wifi-1", "status-wifi-2", "status-wifi-3", "status-wifi-dot", "status-wifi-off", "status-battery-outline", "status-battery-low", "status-battery-critical", "status-plug", "status-bolt", "status-sound-low", "status-sound-medium", "status-device-headphones", "status-device-headset", "status-device-earbuds", "status-device-neckband", "status-device-speaker", "status-device-keyboard", "status-device-mouse", "status-device-phone", "status-device-other"]
    function hasDay(artwork) { return dayAssets.indexOf(artwork) >= 0 }
    function channel(hex, i) { return parseInt(hex.slice(i, i + 2), 16) / 255 }
    function colorFor(role) {
        if (!legacyRoles) return token(roleTokens[role])
        const a = nightPalette[role], b = dayPalette[role], t = blend
        return Qt.rgba(channel(a, 1) * (1-t) + channel(b, 1) * t,
                       channel(a, 3) * (1-t) + channel(b, 3) * t,
                       channel(a, 5) * (1-t) + channel(b, 5) * t, 1)
    }
    readonly property color dockFill: !legacyRoles ? dockBg : Qt.rgba((102*(1-blend)+250*blend)/255,
        (131*(1-blend)+252*blend)/255, (143*(1-blend)+252*blend)/255, .23*(1-blend)+.90*blend)
    readonly property color dockLine: !legacyRoles ? border : Qt.rgba((142*(1-blend)+203*blend)/255,
        (172*(1-blend)+214*blend)/255, (182*(1-blend)+219*blend)/255, .4*(1-blend)+blend)
}
