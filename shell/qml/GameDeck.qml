// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Нижня панель «консолі» для ігор із самою хрестовиною: вона під правою рукою, дії ліворуч.
// Кожна кнопка має власний TapHandler і спрацьовує на натиск.
Rectangle {
    id: deck
    required property var theme
    property var actions: []
    property string hint: ""
    signal direction(string value)
    signal action(var item)
    color: theme.surface
    Rectangle { width: parent.width; height: 1; color: deck.theme.borderStrong }
    readonly property real padSize: Math.min(264, height - 40)
    readonly property real gap: 6
    readonly property real keySize: (padSize - 2 * gap) / 3
    Item {
        id: cross
        x: deck.width - width - deck.theme.spaceXxl; y: deck.theme.spaceMd
        width: deck.padSize; height: deck.padSize
        Rectangle {
            x: deck.keySize + deck.gap; y: x; width: deck.keySize; height: width
            radius: deck.theme.radiusSmall; color: deck.theme.surfaceAlt
            Rectangle { anchors.centerIn: parent; width: 20; height: 20; radius: 10; color: deck.theme.borderStrong }
        }
        Repeater {
            model: [{dir: "up", col: 1, row: 0, turn: -90, name: "Вгору"},
                    {dir: "left", col: 0, row: 1, turn: 180, name: "Вліво"},
                    {dir: "right", col: 2, row: 1, turn: 0, name: "Вправо"},
                    {dir: "down", col: 1, row: 2, turn: 90, name: "Вниз"}]
            Rectangle {
                id: key
                required property var modelData
                objectName: "gamesDpad-" + modelData.dir
                x: modelData.col * (deck.keySize + deck.gap)
                y: modelData.row * (deck.keySize + deck.gap)
                width: deck.keySize; height: width
                radius: deck.theme.radiusPanel
                color: touch.pressed ? deck.theme.accentSoft : deck.theme.surfaceAlt
                border.width: 1
                border.color: touch.pressed ? deck.theme.accent : deck.theme.borderStrong
                TnIcon {
                    anchors.centerIn: parent
                    width: 36; name: "right"; ink: deck.theme.ink
                    rotation: key.modelData.turn
                }
                TapHandler {
                    id: touch
                    onPressedChanged: if (pressed) deck.direction(key.modelData.dir)
                }
                Accessible.role: Accessible.Button
                Accessible.name: modelData.name
            }
        }
    }
    // Перша дія на всю ширину; коли дій три, дві останні ділять рядок.
    Item {
        id: side
        x: deck.theme.spaceXxl
        width: cross.x - 2 * deck.theme.spaceXxl
        y: cross.y; height: cross.height
        readonly property real buttonHeight: Math.max(deck.theme.touchTarget + 4, Math.min(68, (height - deck.theme.spaceMd) / 2))
        Repeater {
            model: deck.actions.length
            TnButton {
                required property int index
                readonly property var item: deck.actions[index] || ({})
                readonly property bool paired: deck.actions.length > 2 && index > 0
                objectName: "gamesAction"
                theme: deck.theme
                x: paired && index === 2 ? (side.width + deck.theme.spaceMd) / 2 : 0
                y: (side.height - 2 * side.buttonHeight - deck.theme.spaceMd) / 2
                   + (index === 0 ? 0 : deck.actions.length > 2 ? side.buttonHeight + deck.theme.spaceMd
                      : index * (side.buttonHeight + deck.theme.spaceMd))
                width: paired ? (side.width - deck.theme.spaceMd) / 2 : side.width
                height: side.buttonHeight
                radius: deck.theme.radiusLarge
                size: paired ? 16 : 18
                label: item.label || ""
                icon: item.icon || ""
                kind: item.primary ? "primary" : "alt"
                enabled: !!item.op && item.active !== false
                onClicked: deck.action(item)
            }
        }
    }
    Text {
        anchors.bottom: parent.bottom; anchors.bottomMargin: deck.theme.spaceSm
        width: parent.width; horizontalAlignment: Text.AlignHCenter
        text: deck.hint; textFormat: Text.PlainText
        color: deck.theme.inkMuted
        font.family: deck.theme.fontFamily; font.pixelSize: deck.theme.fontCaption
    }
}
