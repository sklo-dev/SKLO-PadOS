// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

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
    property bool screenshotAvailable: false
    property bool screenshotBusy: false
    readonly property int screenshotOffset: screenshotAvailable ? 60 : 0
    readonly property bool audioControls: !!controller && controller.audioEnabled
    readonly property int audioOffset: audioControls ? 96 : 0
    readonly property var radio: controller ? controller.data.radio : ({})
    Keys.onPressed: function(e) {
        if (e.key===Qt.Key_Back || e.key===Qt.Key_Escape) { closeRequested();e.accepted=true }
    }
    Rectangle { anchors.fill: parent; color: "#99000000" }
    MouseArea { anchors.fill: parent; onClicked: shade.closeRequested() }
    Rectangle {
        id: surface
        objectName: "shadeSurface"
        x: 24; y: 0; width: 720; height: 790
        radius: 26; color: shade.theme.colorFor("backdrop")
        MouseArea {
            anchors.fill: parent
            property real startY
            onPressed: function(m) { startY=m.y }
            onReleased: function(m) { if(m.y-startY < -30) shade.closeRequested() }
        }
        SettingText {
            x: 24; y: 26; width: 520; height: 44
            theme: shade.theme; typeface: shade.typeface
            metric: theme.typeScale.largeTitle; text: "Шторка"
        }
        SettingButton {
            objectName: "shadeClose"
            x: 576; y: 26; width: 120
            theme: shade.theme; typeface: shade.typeface
            label: "Закрити"; onClicked: shade.closeRequested()
        }
        Row {
            x: 24; y: 90; width: 672; spacing: 16
            Repeater {
                model: [{id:"wifi",label:"Wi-Fi"},{id:"bluetooth",label:"Bluetooth"}]
                SettingButton {
                    required property var modelData
                    readonly property bool radioOn: !!shade.radio[modelData.id]
                    readonly property bool available: !!shade.radio[modelData.id+"Available"] &&
                                                      !shade.radio[modelData.id+"Hard"]
                    readonly property color tileColor: theme.colorFor(radioOn ? "accent" : "card")
                    objectName: "shadeTile-"+modelData.id
                    width: (parent.width-parent.spacing)/2; height: 80; radius: 16
                    theme: shade.theme; typeface: shade.typeface; label: modelData.label
                    role: radioOn ? "backdrop" : "primary"
                    color: pressed ? Qt.darker(tileColor,1.18) : tileColor
                    border.width: 1; border.color: theme.colorFor(radioOn ? "accent" : "line")
                    enabled: available && !!shade.controller &&
                             !shade.controller.busy && !shade.controller.dialog.source
                    opacity: available ? 1 : .45
                    Accessible.role: Accessible.CheckBox
                    Accessible.checked: radioOn
                    onClicked: shade.controller.radioToggle(modelData.id,!radioOn)
                }
            }
        }
        Loader {
            objectName: "shadeVolume"
            active: shade.audioControls
            x: 24; y: 176; width: 672; height: 88
            sourceComponent: VolumeSlider {
                theme: shade.theme; typeface: shade.typeface
                level: shade.controller ? shade.controller.volume : -1
                muted: !!shade.controller && shade.controller.muted
                enabled: !!shade.controller && !shade.controller.busy && !shade.controller.dialog.source
                onCommitted: function(value) { shade.controller.setVolume(value) }
            }
        }
        SettingText {
            objectName: "shadeError"
            x: 24; y: 176 + shade.audioOffset; width: 672; height: 44
            theme: shade.theme; typeface: shade.typeface; role: "muted"
            text: shade.controller ? [shade.controller.radioError, shade.controller.error, shade.audioControls ? shade.controller.audioError : ""].filter(Boolean).join("\n") : ""
        }
        SettingButton {
            objectName: "shadeScreenshot"
            x: 24; y: 228 + shade.audioOffset; width: 672; height: 52
            theme: shade.theme; typeface: shade.typeface; label: "Знімок екрана"
            visible: shade.screenshotAvailable
            enabled: shade.screenshotAvailable && !shade.screenshotBusy
            onClicked: shade.screenshotRequested()
        }
        SettingText {
            x: 24; y: 228 + shade.audioOffset + shade.screenshotOffset; width: 420; height: 44
            theme: shade.theme; typeface: shade.typeface
            metric: theme.typeScale.title2; text: "Сповіщення"
        }
        SettingButton {
            x: 520; y: 228 + shade.audioOffset + shade.screenshotOffset; width: 176
            objectName: "notificationClear"
            theme: shade.theme; typeface: shade.typeface; label: "Очистити все"
            visible: !!shade.notifications && shade.notifications.items.length > 0
            onClicked: shade.notifications.clear()
        }
        ListView {
            id: notificationList
            objectName: "notificationList"
            x: 24; y: 280 + shade.audioOffset + shade.screenshotOffset; width: 672; height: 392 - shade.audioOffset - shade.screenshotOffset
            clip: true; spacing: 10
            visible: count > 0
            model: shade.notifications ? shade.notifications.items : []
            delegate: NotificationCard {
                required property var modelData
                theme: shade.theme; typeface: shade.typeface
                controller: shade.notifications; record: modelData
                onActivated: shade.closeRequested()
            }
            reuseItems: true
        }
        SettingText {
            x: 24; y: 288 + shade.audioOffset + shade.screenshotOffset; width: 672; height: 88
            objectName: "shadeNotifications"
            theme: shade.theme; typeface: shade.typeface; role: "muted"
            visible: notificationList.count === 0
            horizontalAlignment: Text.AlignHCenter; text: "Немає сповіщень"
        }
        MouseArea {
            objectName: "shadeSwipeTarget"
            x: 0; y: 680; width: parent.width; height: 110
            property real startY
            onPressed: function(m) { startY=m.y }
            onReleased: function(m) { if(m.y-startY < -30) shade.closeRequested() }
            Rectangle { width: 84; height: 5; radius: 3; anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom; anchors.bottomMargin: 20; color: shade.theme.colorFor("muted") }
        }
    }
}
