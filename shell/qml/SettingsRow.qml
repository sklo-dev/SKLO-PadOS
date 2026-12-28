// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Рядок картки Налаштувань. spec: id, label, detail, value, icon, signal,
// toggle, toggleEnabled, action, chevron, selected, danger, enabled, info,
// extra, mono.
Item {
    id: row
    required property var theme
    required property var spec
    required property bool busy
    property bool divider: true
    property bool marked: false
    readonly property bool hasToggle: spec.toggle !== undefined
    readonly property bool hasSignal: spec.signal !== undefined
    readonly property bool actionable: !!spec.action
    readonly property bool available: spec.enabled !== false
    readonly property bool usable: !busy && available
    readonly property int leading: spec.icon || hasSignal ? 58 : 18
    signal activated(var entry)
    signal toggled(var entry,bool value)
    signal extraActivated(var entry)
    objectName: "settingRow-"+spec.id
    width: parent ? parent.width : 720
    height: Math.max(60,caption.height+24)

    function press(event, fn) {
        if (event.key===Qt.Key_Return || event.key===Qt.Key_Enter || event.key===Qt.Key_Space) {
            fn(); event.accepted=true
        }
    }

    Rectangle {
        anchors.fill: parent; anchors.margins: 3
        radius: row.theme.radiusPanel
        color: mainHit.pressed || row.marked ? row.theme.accentSoft : "transparent"
        border.width: row.marked || mainArea.activeFocus ? 1 : 0
        border.color: row.theme.accent
    }
    SettingsGlyph {
        objectName:row.spec.icon==="lock"?"settingsLockIcon":"settingsIcon-"+row.spec.id
        visible:!!row.spec.icon
        glyph:row.spec.icon||""
        theme:row.theme
        x:18; anchors.verticalCenter:parent.verticalCenter
        width:26;height:30
    }
    Row {
        visible: row.hasSignal
        x: 20; anchors.verticalCenter: parent.verticalCenter
        height: 18; spacing: 3
        Repeater {
            model: 3
            Rectangle {
                required property int index
                width: 5; height: 7+index*5; radius: 2
                anchors.bottom: parent.bottom
                color: index < (row.spec.signal>=70 ? 3 : row.spec.signal>=40 ? 2 : 1)
                       ? row.theme.accent : row.theme.borderStrong
            }
        }
    }
    Column {
        id: caption
        x: row.leading
        anchors.verticalCenter: parent.verticalCenter
        width: Math.max(0,mainArea.width-row.leading-12-(indicator.text ? 30 : 0)-(value.text ? value.width+12 : 0))
        spacing: 4
        opacity: row.actionable && !row.available ? .45 : 1
        TnText {
            objectName: "settingLabel-"+row.spec.id
            width: parent.width; wrapMode: Text.Wrap; maximumLineCount: 3
            theme: row.theme; size: 17; weight: Font.DemiBold
            text: row.spec.label
            color: row.spec.danger ? row.theme.danger : row.theme.ink
        }
        TnText {
            width: parent.width; wrapMode: Text.Wrap; maximumLineCount: 4
            theme: row.theme; size: 14; mono: row.spec.mono === true
            text: row.spec.detail || ""; visible: text.length>0
            color: row.theme.inkMuted
        }
    }
    TnText {
        id: value
        objectName: "settingValue-"+row.spec.id
        anchors.verticalCenter: parent.verticalCenter
        x: mainArea.width-width-(indicator.text ? 38 : 16)
        width: Math.min(implicitWidth,320)
        theme: row.theme; size: 14; color: row.theme.inkMuted
        text: row.spec.value || ""
        visible: text.length>0
        opacity: caption.opacity
    }
    Item {
        id: mainArea
        width: row.width-(row.hasToggle ? 92 : 0)-(extra.visible ? extra.width+12 : 0)-(info.visible ? info.width+12 : 0)
        height: parent.height
        activeFocusOnTab: row.actionable && row.usable
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; id: mainHit; enabled: row.actionable && row.usable; onTapped: row.activated(row.spec) }
        Keys.onPressed: function(event) {
            row.press(event, () => { if (row.actionable && row.usable) row.activated(row.spec) })
        }
        Accessible.role: Accessible.Button
        Accessible.name: row.spec.label
        Accessible.ignored: !row.actionable
        TnText {
            id: indicator
            objectName: "settingIndicator-"+row.spec.id
            x: parent.width-32; width: 20
            anchors.verticalCenter: parent.verticalCenter
            theme: row.theme; size: 20
            text: row.spec.selected ? "✓" : row.spec.chevron ? "›" : ""
            horizontalAlignment: Text.AlignHCenter
            color: row.spec.selected ? row.theme.accent : row.theme.inkSubtle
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
            color: row.spec.toggle ? row.theme.accent : row.theme.surfaceAlt
            border.width: 1
            border.color: row.spec.toggle ? row.theme.accent : row.theme.borderStrong
            Rectangle {
                x: row.spec.toggle ? 26 : 4; y: 4
                width: 24; height: 24; radius: 12
                color: row.spec.toggle ? row.theme.accentInk : row.theme.ink
            }
        }
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; enabled: toggle.enabled; onTapped: row.toggled(row.spec,!row.spec.toggle) }
        Keys.onPressed: function(event) { row.press(event, () => row.toggled(row.spec,!row.spec.toggle)) }
        Accessible.role: Accessible.CheckBox
        Accessible.name: row.spec.label
        Accessible.checked: !!row.spec.toggle
    }
    TnButton {
        id: info
        objectName:"settingInfo-"+row.spec.id
        anchors.right:parent.right;anchors.rightMargin:10
        anchors.verticalCenter:parent.verticalCenter
        width:48;height:48
        theme:row.theme;kind:"plain"
        visible:row.spec.info===true
        enabled:!row.busy
        accessibleName:"Інформація про "+row.spec.label
        onClicked:row.extraActivated(row.spec)
    }
    // Намальована «i» в колі: у шрифтах планшета немає U+24D8.
    Rectangle {
        objectName:"settingInfoIcon-"+row.spec.id
        anchors.centerIn:info
        visible:info.visible
        width:26;height:26;radius:13
        color:"transparent";border.width:2
        border.color:info.enabled?row.theme.accent:row.theme.inkMuted
        TnText {
            anchors.centerIn:parent
            theme:row.theme;text:"i";size:16;weight:Font.Bold
            color:parent.border.color
        }
    }
    TnButton {
        id: extra
        objectName: "settingExtra-"+row.spec.id
        anchors.right: parent.right; anchors.rightMargin: 10
        anchors.verticalCenter: parent.verticalCenter
        theme: row.theme; kind: "alt"; size: 14
        label: row.spec.extra || ""; visible: !!row.spec.extra
        enabled: row.usable
        onClicked: row.extraActivated(row.spec)
    }
    Rectangle {
        visible: row.divider
        x: 18; width: parent.width-36; height: 1; y: parent.height-1
        color: row.theme.border
    }
}
