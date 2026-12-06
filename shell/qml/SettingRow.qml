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
    readonly property bool usable: !busy && spec.enabled !== false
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
        x: 16; y: (row.height-height)/2
        width: Math.max(0,mainArea.width-32-((row.spec.chevron || row.spec.selected) ? 22 : 0))
        spacing: 4
        opacity: row.actionable && !row.usable ? .45 : 1
        SettingText {
            id: primary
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
        id: mainArea
        width: row.width-(row.hasToggle ? 92 : 0)-(extra.visible ? extra.width+12 : 0)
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
            x: parent.width-28; width: 20; height: parent.height
            theme: row.theme; typeface: row.typeface
            text: row.spec.selected ? "✓" : row.spec.chevron ? "›" : ""
            horizontalAlignment: Text.AlignHCenter; role: "accent"
            opacity: row.actionable && !row.usable ? .45 : 1
        }
    }
    Item {
        id: toggle
        objectName: "settingToggle-"+row.spec.id
        visible: row.hasToggle
        x: row.width-width; width: 92; height: parent.height
        enabled: row.usable && row.spec.toggleEnabled!==false
        opacity: enabled ? 1 : .45
        activeFocusOnTab: enabled && visible
        Rectangle {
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
        id: extra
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
