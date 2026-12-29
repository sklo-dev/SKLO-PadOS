// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Текст нового вигляду: шрифт і кольори напряму з палітри Theme.
Text {
    required property var theme
    property int size: theme.fontBody
    property int weight: Font.Normal
    property bool mono: false
    color: theme.ink
    font.family: mono ? theme.monoFamily : theme.fontFamily
    font.pixelSize: size
    font.weight: weight
    textFormat: Text.PlainText
    elide: Text.ElideRight
    verticalAlignment: Text.AlignVCenter
}
