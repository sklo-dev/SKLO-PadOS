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
    // Пробний показ зі сторінки будильника: Назад і Escape його закривають.
    property bool test: false
    readonly property var record: controller ? controller.ringingAlarm : ({})
    anchors.fill: parent
    Rectangle {anchors.fill: parent;color: card.theme.canvas}
    MouseArea {anchors.fill: parent;acceptedButtons: Qt.AllButtons}
    Keys.onPressed: function(e) {
        if (card.test && (e.key===Qt.Key_Escape || e.key===Qt.Key_Back)) return
        if (e.key===Qt.Key_VolumeUp || e.key===Qt.Key_VolumeDown || e.key===Qt.Key_VolumeMute)
            card.controller.silenceAlarm()
        e.accepted=true
    }
    Column {
        anchors.centerIn: parent
        width: Math.min(parent.width-48,640); spacing: 20
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            width: 112; height: 112; radius: 56; color: card.theme.accentSoft
            TnIcon { anchors.centerIn: parent; width: 60; name: "bell"; ink: card.theme.accent }
        }
        TnText {
            width:parent.width;height:28;visible:card.test
            theme:card.theme;color:card.theme.accent;weight:Font.DemiBold
            text:"Пробний дзвінок";horizontalAlignment:Text.AlignHCenter
        }
        TnText {
            width:parent.width;height:112
            theme:card.theme;horizontalAlignment:Text.AlignHCenter
            mono:true;size:84;weight:Font.Bold;fontSizeMode:Text.HorizontalFit
            objectName:"alarmRingTime";text:TimeDisplay.format(card.record.ring_time || (card.record.hour===undefined?"":String(card.record.hour).padStart(2,"0")+":"+String(card.record.minute).padStart(2,"0")),card.format24)
        }
        TnText {
            width:parent.width;height:80;theme:card.theme;size:32;weight:Font.Bold
            horizontalAlignment:Text.AlignHCenter;wrapMode:Text.Wrap
            text:card.record.title||"Будильник";maximumLineCount:2
        }
        TnText {
            width:parent.width;height:32;theme:card.theme
            color:card.theme.inkMuted;horizontalAlignment:Text.AlignHCenter
            text:"Відкладень: "+(card.record.snooze_count||0)
        }
        TnText {
            width:parent.width;height:80;theme:card.theme
            color:card.theme.inkMuted;horizontalAlignment:Text.AlignHCenter;wrapMode:Text.Wrap
            text:card.controller.dismissPending?"Збереження вимкнення…":card.controller.snoozePending?"Збереження відкладення та налаштування пробудження…":
                 card.controller.ringAudioError || (card.controller.ringMuted?"Звук вимкнено":"")
            maximumLineCount:3
        }
        TnButton {
            objectName:"alarmSnooze"
            width:parent.width;height:88;radius:card.theme.radiusLarge;theme:card.theme;size:22;kind:"primary"
            label:"Відкласти "+(card.record.snooze_minutes||9)+" хв"
            enabled:!card.controller.alarmSaving&&!card.controller.snoozePending&&!card.controller.dismissPending
            onClicked:card.controller.snoozeAlarm()
        }
        TnButton {
            objectName:"alarmDismiss"
            width:parent.width;height:88;radius:card.theme.radiusLarge;theme:card.theme;size:22;kind:"danger"
            label:"Вимкнути";enabled:!card.controller.snoozePending&&!card.controller.dismissPending
            onClicked:card.controller.dismissAlarm()
        }
    }
}
