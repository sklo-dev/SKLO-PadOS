// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Поле введення з меню тексту та екранною клавіатурою.
Rectangle {
    id: box
    required property var theme
    required property Item host
    property alias text: input.text
    property alias maximumLength: input.maximumLength
    property alias inputMethodHints: input.inputMethodHints
    readonly property alias field: input
    property string placeholder: ""
    property string inputName: ""
    property string purpose: "text"
    property string enterLabel: "Готово"
    property Item next: null
    property bool mono: false
    signal accepted()
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    implicitHeight: 52
    height: implicitHeight
    radius: theme.radiusControl
    color: theme.surfaceAlt
    border.width: 1
    border.color: input.activeFocus ? theme.accent : theme.border
    TextInput {
        id: input
        objectName: box.inputName
        property string keyboardPurpose: box.purpose
        property string keyboardEnter: box.enterLabel
        property var keyboardNext: box.next ? box.next.field : null
        anchors.fill: parent
        leftPadding: 14; rightPadding: 14
        verticalAlignment: TextInput.AlignVCenter
        clip: true; selectByMouse: true
        color: box.theme.ink
        selectionColor: box.theme.accent
        selectedTextColor: box.theme.accentInk
        font.family: box.mono ? box.theme.monoFamily : box.theme.fontFamily
        font.pixelSize: 18
        onAccepted: box.accepted()
        Accessible.name: box.placeholder
        TextHold {
            field: input; host: box.host; theme: box.theme; typeface: box.theme.fontFamily
            onKeyboardRequested: function(f,p,e,t) { box.keyboardRequested(f,p,e,t) }
        }
        TnText {
            anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14
            theme: box.theme; color: box.theme.inkSubtle; size: 16
            visible: !input.text && !input.activeFocus; text: box.placeholder
        }
    }
}
