// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Поле Налаштувань; на відміну від TnField віддає меню тексту для «Назад».
Rectangle {
    id: box
    required property var theme
    required property Item host
    property alias text: input.text
    property alias maximumLength: input.maximumLength
    readonly property alias field: input
    readonly property alias menuOpen: hold.opened
    property string inputName: ""
    property string purpose: "text"
    property string enterLabel: "Готово"
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    function dismissMenu() { hold.dismiss() }
    height: 52
    radius: theme.radiusControl
    color: theme.surfaceAlt
    border.width: 1
    border.color: input.activeFocus ? theme.accent : theme.border
    TextInput {
        id: input
        objectName: box.inputName
        property string keyboardPurpose: box.purpose
        property string keyboardEnter: box.enterLabel
        anchors.fill: parent
        leftPadding: 14; rightPadding: 14
        verticalAlignment: TextInput.AlignVCenter
        clip: true; selectByMouse: true
        color: box.theme.ink
        selectionColor: box.theme.accent
        selectedTextColor: box.theme.accentInk
        font.family: box.theme.fontFamily
        font.pixelSize: 18
        TextHold {
            id: hold
            field: input; host: box.host; theme: box.theme; typeface: box.theme.fontFamily
            onKeyboardRequested: function(f,p,e,t) { box.keyboardRequested(f,p,e,t) }
        }
    }
}
