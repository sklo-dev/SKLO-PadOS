// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Екранна клавіатура: власник за потреби додає TextHold з field: пошук.field.
Rectangle {
    id: search
    required property var theme
    property alias text: input.text
    property string placeholder: "Пошук"
    readonly property alias field: input
    signal accepted()
    function clear() { input.clear() }
    implicitWidth: 320
    implicitHeight: theme.controlHeight + 2
    radius: theme.radiusPanel
    color: theme.surface
    border.width: 1
    border.color: input.activeFocus ? theme.accent : theme.border
    TapHandler { onTapped: input.forceActiveFocus() }
    Item {
        id: glass
        x: search.theme.spaceMd
        anchors.verticalCenter: parent.verticalCenter
        width: 18; height: 18
        Rectangle {
            width: 13; height: 13; radius: 6.5
            color: "transparent"
            border.width: 2
            border.color: search.theme.inkMuted
        }
        Rectangle {
            x: 10; y: 12.5; width: 8; height: 2; radius: 1
            rotation: 45
            color: search.theme.inkMuted
        }
    }
    TextInput {
        id: input
        objectName: "uiSearchInput"
        property string keyboardPurpose: "search"
        property string keyboardEnter: "Шукати"
        anchors.left: glass.right
        anchors.leftMargin: search.theme.spaceSm
        anchors.right: clearButton.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        verticalAlignment: TextInput.AlignVCenter
        clip: true
        selectByMouse: true
        activeFocusOnTab: true
        maximumLength: 256
        color: search.theme.ink
        selectionColor: search.theme.accent
        selectedTextColor: search.theme.accentInk
        font.family: search.theme.fontFamily
        font.pixelSize: search.theme.fontBody
        onAccepted: search.accepted()
        Accessible.name: search.placeholder
        Text {
            anchors.fill: parent
            visible: input.length === 0 && input.preeditText === ""
            text: search.placeholder
            textFormat: Text.PlainText
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
            color: search.theme.inkSubtle
            font: input.font
        }
    }
    UiButton {
        id: clearButton
        objectName: "uiSearchClear"
        anchors.right: parent.right
        anchors.rightMargin: 1
        anchors.verticalCenter: parent.verticalCenter
        width: search.theme.touchTarget
        theme: search.theme
        variant: "icon"
        glyph: "×"
        accessibleName: "Очистити пошук"
        color: pressed ? search.theme.accentSoft : "transparent"
        border.width: activeFocus ? 1 : 0
        visible: input.length > 0
        onClicked: search.clear()
    }
}
