// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: row
    required property var theme
    required property string typeface
    required property var spec
    required property bool busy
    property bool divider: true
    readonly property bool hasToggle: spec.toggle !== undefined
    readonly property bool actionable: !!spec.action
    readonly property bool available: spec.enabled !== false
    readonly property bool usable: !busy && available
    signal activated(var entry)
    signal toggled(var entry,bool value)
    signal extraActivated(var entry)
    objectName: "settingRow-"+spec.id
    width: parent ? parent.width : 720
    height: Math.max(56,primary.implicitHeight+(secondary.visible ? secondary.implicitHeight+4 : 0)+24)
    Rectangle {
        anchors.fill: parent
        color: mainHit.pressed ? row.theme.colorFor("accentSoft") : "transparent"
        radius: 12
    }
    Column {
        id: caption
        anchors.left: parent.left; anchors.leftMargin: row.spec.icon==="lock" ? 60 : 16
        anchors.verticalCenter: parent.verticalCenter
        width: Math.max(0,mainArea.width-32-(row.spec.icon==="lock" ? 44 : 0)-((row.spec.chevron || row.spec.selected) ? 22 : 0))
        spacing: 4
        opacity: row.actionable && !row.available ? .45 : 1
        SettingText {
            id: primary
            objectName: "settingLabel-"+row.spec.id
            width: parent.width
            theme: row.theme; typeface: row.typeface
            text: row.spec.label
            role: row.spec.danger ? "criticalFill" : "primary"
        }
        SettingText {
            id: secondary
            width: parent.width
            theme: row.theme; typeface: row.typeface; metric: theme.typeScale.footnote
            text: row.spec.detail || ""; visible: text.length>0; role: "muted"
        }
    }
    Item {
        objectName:"settingsLockIcon"
        visible:row.spec.icon==="lock"
        x:16; anchors.verticalCenter:parent.verticalCenter
        width:32;height:36
        Rectangle {
            x:8;y:2;width:16;height:20;radius:8
            color:"transparent";border.width:2;border.color:row.theme.colorFor("accent")
        }
        Rectangle {
            x:3;y:16;width:26;height:18;radius:4
            color:row.theme.colorFor("accent")
            Rectangle {anchors.centerIn:parent;width:3;height:7;radius:1;color:row.theme.colorFor("card")}
        }
    }
    Item {
        id: mainArea
        width: row.width-(row.hasToggle ? 92 : 0)-(extra.visible ? extra.width+12 : 0)-(info.visible ? info.width+12 : 0)
        height: parent.height
        activeFocusOnTab: row.actionable && row.usable
        TapHandler { id: mainHit; enabled: row.actionable && row.usable; onTapped: row.activated(row.spec) }
        Keys.onPressed: function(event) {
            if (event.key===Qt.Key_Return || event.key===Qt.Key_Enter || event.key===Qt.Key_Space) {
                if (row.actionable && row.usable) row.activated(row.spec)
                event.accepted=true
            }
        }
        Accessible.role: Accessible.Button
        Accessible.name: row.spec.label
        Accessible.ignored: !row.actionable
        SettingText {
            objectName: "settingIndicator-"+row.spec.id
            x: parent.width-28; width: 20
            anchors.verticalCenter: parent.verticalCenter
            height: primary.height
            theme: row.theme; typeface: row.typeface
            text: row.spec.selected ? "✓" : row.spec.chevron ? "›" : ""
            horizontalAlignment: Text.AlignHCenter; role: "accent"
            opacity: caption.opacity
        }
    }
    Item {
        id: toggle
        readonly property bool available: row.available && row.spec.toggleEnabled!==false
        objectName: "settingToggle-"+row.spec.id
        visible: row.hasToggle
        x: mainArea.width; width: 92; height: row.height
        enabled: !row.busy && available
        opacity: available ? 1 : .45
        activeFocusOnTab: enabled && visible
        Rectangle {
            objectName: "settingSwitch-"+row.spec.id
            anchors.centerIn: parent
            width: 54; height: 32; radius: 16
            color: row.spec.toggle ? row.theme.colorFor("accent") : row.theme.colorFor("line")
            Rectangle {
                x: row.spec.toggle ? 25 : 3; y: 3
                width: 26; height: 26; radius: 13; color: "#FFFFFF"
            }
        }
        TapHandler { enabled: toggle.enabled; onTapped: row.toggled(row.spec,!row.spec.toggle) }
        Keys.onPressed: function(event) {
            if (event.key===Qt.Key_Return || event.key===Qt.Key_Enter || event.key===Qt.Key_Space) {
                row.toggled(row.spec,!row.spec.toggle); event.accepted=true
            }
        }
        Accessible.role: Accessible.CheckBox
        Accessible.name: row.spec.label
        Accessible.checked: !!row.spec.toggle
    }
    SettingButton {
        id: info
        objectName:"settingInfo-"+row.spec.id
        anchors.right:parent.right;anchors.rightMargin:8
        anchors.verticalCenter:parent.verticalCenter
        width:48;height:48;radius:24
        theme:row.theme;typeface:row.typeface
        label:""
        visible:row.spec.info===true
        enabled:!row.busy
        Accessible.name:"Інформація про "+row.spec.label
        onClicked:row.extraActivated(row.spec)
    }
    // Drawn «i» in a circle: the tablet fonts have no U+24D8 glyph (rendered as □).
    Rectangle {
        objectName:"settingInfoIcon-"+row.spec.id
        anchors.centerIn:info
        visible:info.visible
        width:26;height:26;radius:13
        color:"transparent";border.width:2
        border.color:row.theme.colorFor(info.enabled?"accent":"muted")
        Text {
            anchors.centerIn:parent
            text:"i";font.family:row.typeface;font.pixelSize:17;font.bold:true
            color:parent.border.color
        }
    }
    SettingButton {
        id: extra
        objectName: "settingExtra-"+row.spec.id
        anchors.right: parent.right; anchors.rightMargin: 8
        anchors.verticalCenter: parent.verticalCenter
        theme: row.theme; typeface: row.typeface
        label: row.spec.extra || ""; visible: label.length>0
        enabled: row.usable
        onClicked: row.extraActivated(row.spec)
    }
    Rectangle {
        visible: row.divider
        x: 16; width: parent.width-32; height: 1; y: parent.height-1
        color: row.theme.colorFor("line")
    }
}
