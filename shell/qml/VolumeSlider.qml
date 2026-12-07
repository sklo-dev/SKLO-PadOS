// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: control
    required property var theme
    required property string typeface
    property int level: -1
    property bool readOnly: false
    property bool animateLevel: false
    property int preview: 0
    readonly property int shownLevel: hit.pressed ? preview : Math.max(0,level)
    signal committed(int value)
    height: 88
    implicitWidth: 360
    SettingText {
        x: 0; y: 0; width: parent.width; height: 28
        theme: control.theme; typeface: control.typeface
        text: "Гучність · " + (control.level < 0 ? "Невідомо" : Math.round(control.shownLevel*100/16)+" %")
        metric: theme.typeScale.headline
    }
    Item {
        x: 0; y: 32; width: parent.width; height: 48
        objectName: "volumeSlider"
        activeFocusOnTab: enabled && !control.readOnly
        enabled: control.enabled && !control.readOnly && control.level >= 0
        Rectangle {
            x: 14; y: 20; width: parent.width-28; height: 8; radius: 4
            color: control.theme.colorFor("line")
            Rectangle {
                width: thumb.x; height: parent.height; radius: 4
                color: control.theme.colorFor("accent")
            }
        }
        Rectangle {
            id: thumb
            objectName: "volumeThumb"
            x: control.shownLevel/16*(parent.width-width); y: 10
            width: 28; height: 28; radius: 14
            color: control.theme.colorFor("primary")
            border.width: 1; border.color: control.theme.colorFor("line")
            Behavior on x {
                enabled: control.animateLevel
                NumberAnimation { duration: 120; easing.type: Easing.OutQuad }
            }
        }
        MouseArea {
            id: hit
            anchors.fill: parent
            enabled: parent.enabled
            preventStealing: true
            function levelAt(x) { return Math.round(Math.max(0,Math.min(1,(x-14)/(width-28)))*16) }
            onPressed: function(m) { control.preview=levelAt(m.x) }
            onPositionChanged: function(m) { if(pressed)control.preview=levelAt(m.x) }
            onReleased: function(m) {
                const value=levelAt(m.x)
                if(value!==control.level)control.committed(value)
            }
        }
        Keys.onPressed: function(e) {
            if(e.key===Qt.Key_Left || e.key===Qt.Key_Right) {
                const value=Math.max(0,Math.min(16,control.level+(e.key===Qt.Key_Right?1:-1)))
                if(value!==control.level)control.committed(value)
                e.accepted=true
            }
        }
        Accessible.role: Accessible.Slider
        Accessible.name: "Гучність"
    }
}
