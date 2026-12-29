// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Шторка на всю висоту екрана. Гучність — апаратними кнопками (VolumePopup).
FocusScope {
    id: shade
    objectName: "quickShade"
    width: 768; height: 1024
    required property var theme
    required property string typeface
    property var controller: null
    property var notifications: null
    signal closeRequested()
    signal screenshotRequested()
    signal switcherRequested()
    signal settingsRequested()
    property bool screenshotAvailable: false
    property bool screenshotBusy: false
    property bool switcherAvailable: false
    readonly property var radio: controller ? controller.data.radio : ({})
    readonly property bool ready: !!controller && !controller.busy && !controller.dialog.source
    readonly property bool audioControls: !!controller && controller.audioEnabled
    readonly property int brightness: controller && controller.brightness !== undefined ? controller.brightness : -1
    Keys.onPressed: function(e) {
        if (e.key===Qt.Key_Back || e.key===Qt.Key_Escape) { closeRequested();e.accepted=true }
    }
    function radioDetail(id) {
        if (radio[id+"Hard"]) return "Вимкнено перемикачем"
        if (!radio[id+"Available"]) return "Недоступно"
        return radio[id] ? "Увімкнено" : "Вимкнено"
    }

    component Label: Text {
        textFormat: Text.PlainText
        elide: Text.ElideRight
        verticalAlignment: Text.AlignVCenter
        font.family: shade.theme.fontFamily
        font.pixelSize: shade.theme.fontBody
        color: shade.theme.ink
    }
    // Плитка: wide — значок і два рядки, інакше значок над підписом.
    component Tile: Rectangle {
        id: tile
        property string glyph
        property string label
        property string detail
        property bool wide: false
        property bool checked: false
        property bool available: true
        readonly property alias pressed: hit.pressed
        readonly property color ink: checked ? shade.theme.accentInk : shade.theme.ink
        readonly property color base: checked ? shade.theme.accent : shade.theme.surfaceAlt
        signal clicked()
        radius: shade.theme.radiusPanel
        color: pressed ? Qt.darker(base, 1.18) : base
        border.width: 1
        border.color: checked ? shade.theme.accent : shade.theme.border
        opacity: available ? 1 : .45
        activeFocusOnTab: enabled
        UiGlyph {
            name: tile.glyph; ink: tile.ink
            x: tile.wide ? 16 : (tile.width-width)/2
            y: tile.wide ? (tile.height-height)/2 : 12
        }
        Label {
            x: tile.wide ? 52 : 4; y: tile.wide ? 14 : 38
            width: tile.width - x - (tile.wide ? 8 : 4); height: 22
            text: tile.label; color: tile.ink
            font.pixelSize: tile.wide ? shade.theme.fontBody : shade.theme.fontCaption
            font.weight: Font.Bold
            horizontalAlignment: tile.wide ? Text.AlignLeft : Text.AlignHCenter
        }
        Label {
            visible: tile.wide
            x: 52; y: 37; width: tile.width - x - 8; height: 20
            text: tile.detail; color: tile.ink; opacity: .8
            font.pixelSize: shade.theme.fontCaption
        }
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; id: hit; enabled: tile.enabled; onTapped: tile.clicked() }
        Keys.onPressed: function(event) {
            if (event.key===Qt.Key_Return || event.key===Qt.Key_Enter || event.key===Qt.Key_Space) {
                tile.clicked(); event.accepted=true
            }
        }
        Accessible.role: Accessible.Button
        Accessible.name: label
    }

    Rectangle {
        id: surface
        objectName: "shadeSurface"
        anchors.fill: parent
        color: shade.theme.surface
        // Вільне місце закриває шторку змахом угору й не пропускає дотиків далі.
        MouseArea {
            anchors.fill: parent
            property real startY
            onPressed: function(m) { startY=m.y }
            onReleased: function(m) { if(m.y-startY < -30) shade.closeRequested() }
        }
        Column {
            id: top
            x: 24; y: 40; width: parent.width - 48; spacing: 12
            Item {
                width: parent.width; height: 56
                Label {
                    width: parent.width - 140; height: 32
                    text: "Шторка"
                    font.pixelSize: shade.theme.fontDisplay; font.weight: Font.Bold
                }
                Label {
                    objectName: "shadeStatus"
                    y: 34; width: parent.width - 140; height: 20
                    color: shade.theme.inkMuted
                    font.pixelSize: shade.theme.fontCaption
                    text: shade.radio.airplane ? "Авіарежим увімкнено" :
                          shade.radio.wifi ? "Wi-Fi увімкнено" : "Wi-Fi вимкнено"
                }
                UiButton {
                    objectName: "shadeClose"
                    anchors.right: parent.right
                    width: 120
                    theme: shade.theme; variant: "secondary"; text: "Закрити"
                    onClicked: shade.closeRequested()
                }
            }
            Row {
                width: parent.width; spacing: 12
                Repeater {
                    model: [{id:"wifi",label:"Wi-Fi"},{id:"bluetooth",label:"Bluetooth"}]
                    Tile {
                        required property var modelData
                        readonly property bool radioOn: !!shade.radio[modelData.id]
                        objectName: "shadeTile-"+modelData.id
                        width: (parent.width-parent.spacing)/2; height: 72
                        wide: true; glyph: modelData.id; label: modelData.label
                        detail: shade.radioDetail(modelData.id)
                        checked: radioOn
                        available: !!shade.radio[modelData.id+"Available"] && !shade.radio[modelData.id+"Hard"]
                        enabled: available && shade.ready
                        Accessible.role: Accessible.CheckBox
                        Accessible.checked: radioOn
                        onClicked: shade.controller.radioToggle(modelData.id,!radioOn)
                    }
                }
            }
            Row {
                id: smallTiles
                width: parent.width; spacing: 8
                readonly property int count: 2 + (shade.audioControls ? 1 : 0) +
                    (shade.screenshotAvailable ? 1 : 0) + (shade.switcherAvailable ? 1 : 0)
                readonly property real tileWidth: (width-(count-1)*spacing)/count
                Tile {
                    objectName: "shadeTile-airplane"
                    width: smallTiles.tileWidth; height: 68
                    glyph: "plane"; label: "Авіа"
                    checked: !!shade.radio.airplane
                    available: !!shade.radio.airplaneAvailable
                    enabled: available && shade.ready
                    Accessible.role: Accessible.CheckBox
                    Accessible.checked: checked
                    onClicked: shade.controller.radioToggle("airplane",!checked)
                }
                Tile {
                    objectName: "shadeTile-mute"
                    visible: shade.audioControls
                    width: smallTiles.tileWidth; height: 68
                    checked: !!shade.controller && shade.audioControls && shade.controller.muted
                    glyph: checked ? "mute" : "sound"; label: checked ? "Тихо" : "Звук"
                    available: !!shade.controller && shade.controller.volume >= 0
                    enabled: available && shade.ready
                    Accessible.role: Accessible.CheckBox
                    Accessible.checked: checked
                    onClicked: shade.controller.setMute(!checked)
                }
                Tile {
                    objectName: "shadeScreenshot"
                    visible: shade.screenshotAvailable
                    width: smallTiles.tileWidth; height: 68
                    glyph: "camera"; label: "Знімок екрана"
                    available: !shade.screenshotBusy
                    enabled: shade.screenshotAvailable && !shade.screenshotBusy
                    onClicked: shade.screenshotRequested()
                }
                Tile {
                    objectName: "shadeSwitcher"
                    visible: shade.switcherAvailable
                    width: smallTiles.tileWidth; height: 68
                    glyph: "layers"; label: "Програми"
                    enabled: shade.ready
                    onClicked: shade.switcherRequested()
                }
                Tile {
                    objectName: "shadeSettings"
                    width: smallTiles.tileWidth; height: 68
                    glyph: "gear"; label: "Налаштування"
                    enabled: !!shade.controller && !shade.controller.dialog.source
                    onClicked: shade.settingsRequested()
                }
            }
            Rectangle {
                id: light
                objectName: "shadeBrightness"
                visible: shade.brightness >= 0
                width: parent.width; height: shade.controller && shade.controller.brightnessAuto ? 108 : 88
                radius: shade.theme.radiusPanel; color: shade.theme.surfaceRaised
                border.width: 1; border.color: shade.theme.border  // доріжку повзунка видно й удень
                readonly property int shown: drag.pressed ? drag.preview : shade.brightness
                readonly property int minimum: 5
                UiGlyph { x: 16; y: 12; width: 20; name: "sun"; ink: shade.theme.accent }
                Label {
                    x: 46; y: 10; width: 300; height: 24
                    text: "Яскравість екрана"; font.weight: Font.DemiBold
                }
                Label {
                    objectName: "shadeBrightnessValue"
                    anchors.right: parent.right; anchors.rightMargin: 16
                    y: 10; height: 24
                    text: light.shown + " %"; color: shade.theme.inkMuted
                }
                Item {
                    objectName: "shadeBrightnessSlider"
                    x: 16; y: 40; width: parent.width - 32; height: 44
                    activeFocusOnTab: true
                    function step(delta) {
                        shade.controller.setBrightness(Math.max(light.minimum, Math.min(100, shade.brightness + delta)))
                    }
                    Rectangle {
                        y: 17; width: parent.width; height: 10; radius: 5
                        color: shade.theme.canvasDeep
                        Rectangle {
                            width: thumb.x + thumb.width/2; height: parent.height; radius: 5
                            color: shade.theme.accent
                        }
                    }
                    Rectangle {
                        id: thumb
                        x: Math.max(0,Math.min(1,(light.shown-light.minimum)/(100-light.minimum)))*(parent.width-width)
                        y: 8; width: 28; height: 28; radius: 14
                        color: shade.theme.surfaceRaised
                        border.width: 2; border.color: shade.theme.accent
                    }
                    MouseArea {
                        id: drag
                        anchors.fill: parent
                        preventStealing: true
                        property int preview: 0
                        function apply(x) {
                            const ratio = Math.max(0,Math.min(1,(x-14)/(width-28)))
                            preview = Math.round(light.minimum + ratio*(100-light.minimum))
                            shade.controller.setBrightness(preview)
                        }
                        onPressed: function(m) { apply(m.x) }
                        onPositionChanged: function(m) { if(pressed) apply(m.x) }
                    }
                    Keys.onLeftPressed: step(-5)
                    Keys.onRightPressed: step(5)
                    Accessible.role: Accessible.Slider
                    Accessible.name: "Яскравість екрана"
                }
                Label {
                    objectName: "shadeBrightnessAuto"
                    visible: !!shade.controller && !!shade.controller.brightnessAuto
                    x: 16; y: 84; width: parent.width - 32; height: 20
                    text: "Автояскравість: рівень змінюється за освітленням від обраного"
                    color: shade.theme.inkMuted; font.pixelSize: shade.theme.fontCaption
                }
            }
            Label {
                objectName: "shadeError"
                width: parent.width; height: text === "" ? 0 : 44
                visible: text !== ""
                color: shade.theme.danger; wrapMode: Text.WordWrap; maximumLineCount: 2
                text: shade.controller ? [shade.controller.radioError, shade.controller.error,
                    shade.audioControls ? shade.controller.audioError : "",
                    shade.controller.brightnessError || ""].filter(Boolean).join("\n") : ""
            }
            Item {
                width: parent.width; height: 44
                Label {
                    height: 44; text: "Сповіщення"
                    font.pixelSize: shade.theme.fontSubtitle; font.weight: Font.Bold
                }
                UiButton {
                    objectName: "notificationClear"
                    anchors.right: parent.right
                    width: 176
                    theme: shade.theme; variant: "secondary"; text: "Очистити все"
                    visible: !!shade.notifications && shade.notifications.items.length > 0
                    onClicked: shade.notifications.clear()
                }
            }
        }
        ListView {
            id: notificationList
            objectName: "notificationList"
            x: 24; y: top.y + top.height + 8; width: parent.width - 48
            height: parent.height - y - 52
            clip: true; spacing: 10
            visible: count > 0
            boundsBehavior: Flickable.StopAtBounds
            model: shade.notifications ? shade.notifications.items : []
            delegate: NotificationCard {
                required property var modelData
                width: notificationList.width
                theme: shade.theme; typeface: shade.typeface
                controller: shade.notifications; record: modelData
                onActivated: shade.closeRequested()
            }
            reuseItems: true
        }
        Rectangle {
            visible: notificationList.count === 0
            x: 24; y: notificationList.y; width: parent.width - 48; height: 160
            radius: shade.theme.radiusPanel; color: "transparent"
            border.width: 1; border.color: shade.theme.border
            Label {
                objectName: "shadeNotifications"
                anchors.fill: parent
                horizontalAlignment: Text.AlignHCenter; color: shade.theme.inkMuted
                text: "Немає сповіщень"
            }
        }
        // Ручка внизу: дотик або змах угору.
        MouseArea {
            objectName: "shadeSwipeTarget"
            x: (parent.width-width)/2; y: parent.height - height; width: 160; height: 48
            property real startY
            onPressed: function(m) { startY=m.y }
            onReleased: function(m) {
                const dy=m.y-startY
                if(dy < -30 || (Math.abs(dy)<20 && containsMouse)) shade.closeRequested()
            }
            Rectangle {
                width: 64; height: 6; radius: 3
                anchors.centerIn: parent; color: shade.theme.borderStrong
            }
            Accessible.role: Accessible.Button
            Accessible.name: "Згорнути шторку"
        }
    }
}
