// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

FocusScope {
    id: shade
    objectName: "quickShade"
    width: 768; height: 1024
    required property var theme
    required property string typeface
    property var controller: null
    signal closeRequested()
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
        Rectangle {
            x: 24; y: 90; width: 672; height: 168; radius: 16
            color: shade.theme.colorFor("card")
            Column {
                anchors.fill: parent
                Repeater {
                    model: [{id:"wifi",label:"Wi-Fi"},{id:"bluetooth",label:"Bluetooth"},{id:"airplane",label:"Авіарежим"}]
                    SettingRow {
                        required property var modelData
                        required property int index
                        theme: shade.theme; typeface: shade.typeface
                        busy: !shade.controller || shade.controller.busy || !!shade.controller.dialog.source
                        spec: ({id:"quick-"+modelData.id,label:modelData.label,toggle:!!shade.radio[modelData.id],
                            toggleEnabled:!!shade.radio[modelData.id+"Available"] && !shade.radio[modelData.id+"Hard"]})
                        divider: index<2
                        onToggled: function(entry,value) { if(shade.controller)shade.controller.radioToggle(modelData.id,value) }
                    }
                }
            }
        }
        VolumeSlider {
            x: 24; y: 278; width: 672
            theme: shade.theme; typeface: shade.typeface
            level: shade.controller ? shade.controller.volume : -1
            enabled: !!shade.controller && !shade.controller.busy && !shade.controller.dialog.source
            onCommitted: function(value) { shade.controller.setVolume(value) }
        }
        SettingText {
            x: 24; y: 376; width: 672; height: 54
            theme: shade.theme; typeface: shade.typeface; role: "muted"
            text: shade.controller ? shade.controller.desktopError || shade.controller.error : ""
        }
        SettingText {
            x: 24; y: 450; width: 672; height: 44
            theme: shade.theme; typeface: shade.typeface
            metric: theme.typeScale.title2; text: "Сповіщення"
        }
        // Model placeholder: no source/notifications invented.
        property var notifications: []
        SettingText {
            x: 24; y: 520; width: 672; height: 88
            theme: shade.theme; typeface: shade.typeface; role: "muted"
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
    Component.onCompleted: forceActiveFocus()
}
