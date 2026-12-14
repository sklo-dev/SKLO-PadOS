// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import "TimeDisplay.js" as TimeDisplay

FocusScope {
    id: card
    objectName: "alarmRing"
    required property var theme
    required property string typeface
    property bool format24:true
    required property var controller
    readonly property var record: controller ? controller.ringingAlarm : ({})
    anchors.fill: parent
    Rectangle {anchors.fill: parent;color: card.theme.colorFor("backdrop")}
    MouseArea {anchors.fill: parent;acceptedButtons: Qt.AllButtons}
    Keys.onPressed: function(e) {
        if (e.key===Qt.Key_VolumeUp || e.key===Qt.Key_VolumeDown || e.key===Qt.Key_VolumeMute)
            card.controller.silenceAlarm()
        e.accepted=true
    }
    Column {
        anchors.centerIn: parent
        width: Math.min(parent.width-48,640); spacing: 24
        Canvas {
            id: bell
            anchors.horizontalCenter: parent.horizontalCenter
            width: 96;height: 96
            onPaint: {
                const c=getContext("2d");c.clearRect(0,0,width,height)
                c.strokeStyle=card.theme.colorFor("accent");c.fillStyle=c.strokeStyle
                c.lineWidth=5;c.lineCap="round";c.lineJoin="round"
                c.beginPath();c.moveTo(20,66);c.lineTo(27,57);c.lineTo(27,38)
                c.bezierCurveTo(27,9,69,9,69,38);c.lineTo(69,57);c.lineTo(76,66)
                c.closePath();c.stroke();c.beginPath();c.arc(48,77,6,0,Math.PI*2);c.fill()
                c.beginPath();c.moveTo(13,36);c.quadraticCurveTo(14,20,25,12)
                c.moveTo(83,36);c.quadraticCurveTo(82,20,71,12);c.stroke()
            }
            Connections {target:card.theme;function onBlendChanged(){bell.requestPaint()}}
        }
        SettingText {
            width:parent.width;height:112
            theme:card.theme;typeface:card.typeface;horizontalAlignment:Text.AlignHCenter
            metric:({size:88,line:104,tracking:0,weight:400})
            objectName:"alarmRingTime";text:TimeDisplay.format(card.record.ring_time || (card.record.hour===undefined?"":String(card.record.hour).padStart(2,"0")+":"+String(card.record.minute).padStart(2,"0")),card.format24)
        }
        SettingText {
            width:parent.width;height:88;theme:card.theme;typeface:card.typeface
            metric:theme.typeScale.largeTitle;horizontalAlignment:Text.AlignHCenter
            text:card.record.title||"Будильник";maximumLineCount:2;elide:Text.ElideRight
        }
        SettingText {
            width:parent.width;height:54;theme:card.theme;typeface:card.typeface
            role:"muted";horizontalAlignment:Text.AlignHCenter
            text:"Відкладень: "+(card.record.snooze_count||0)
        }
        SettingText {
            width:parent.width;height:80;theme:card.theme;typeface:card.typeface
            role:"muted";horizontalAlignment:Text.AlignHCenter
            text:card.controller.dismissPending?"Збереження вимкнення…":card.controller.snoozePending?"Збереження відкладення та налаштування пробудження…":
                 card.controller.ringAudioError || (card.controller.ringMuted?"Звук вимкнено":"")
            maximumLineCount:3;elide:Text.ElideRight
        }
        SettingButton {
            objectName:"alarmSnooze"
            width:parent.width;height:88;theme:card.theme;typeface:card.typeface
            metric:theme.typeScale.title2;filled:true
            label:"Відкласти "+(card.record.snooze_minutes||9)+" хв"
            enabled:!card.controller.alarmSaving&&!card.controller.snoozePending&&!card.controller.dismissPending
            onClicked:card.controller.snoozeAlarm()
        }
        SettingButton {
            objectName:"alarmDismiss"
            width:parent.width;height:88;theme:card.theme;typeface:card.typeface
            metric:theme.typeScale.title2;filled:true;role:"criticalFill"
            label:"Вимкнути";enabled:!card.controller.snoozePending&&!card.controller.dismissPending
            onClicked:card.controller.dismissAlarm()
        }
    }
}
