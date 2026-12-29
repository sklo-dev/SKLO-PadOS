// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: calc
    objectName: "calculatorKeys"
    required property var theme
    required property string typeface
    required property var controller
    property bool historyOpen: false
    property bool copied: false
    readonly property bool failed: !!controller.error
    function back() { if (historyOpen) { historyOpen = false; return true } return false }
    Timer { id: copiedTimer; interval: 1400; onTriggered: calc.copied = false }
    Rectangle {
        id: screen
        width: calc.width; height: 180; radius: calc.theme.radiusLarge
        color: calc.theme.surface; border.width: 1; border.color: calc.theme.border
        ToolKey {
            id: copy
            objectName: "calculatorCopy"
            x: 8; y: 8
            theme: calc.theme; variant: "ghost"; fontSize: calc.theme.fontSecondary
            ink: calc.copied ? calc.theme.accent : calc.theme.inkMuted
            label: calc.copied ? "Скопійовано" : "Копіювати"
            accessibleName: "Копіювати результат"
            width: 124
            enabled: !!(calc.controller.result || calc.controller.expression)
            onClicked: if (calc.controller.copyResult()) { calc.copied = true; copiedTimer.restart() }
        }
        Text {
            objectName: "calculatorExpression"
            x: calc.controller.result ? copy.width + 16 : 20
            y: calc.controller.result ? 8 : 52
            width: parent.width - x - 20
            height: calc.controller.result ? 44 : 84
            font.family: calc.theme.monoFamily
            font.pixelSize: calc.controller.result ? calc.theme.fontTitle : 52
            font.weight: calc.controller.result ? Font.Normal : Font.Bold
            minimumPixelSize: 5; fontSizeMode: Text.Fit
            color: calc.controller.result ? calc.theme.inkMuted : calc.theme.ink
            text: calc.controller.expression || "0"
            horizontalAlignment: Text.AlignRight; verticalAlignment: Text.AlignVCenter
            textFormat: Text.PlainText; wrapMode: Text.NoWrap
        }
        Text {
            objectName: "calculatorResult"
            x: 20; y: 58; width: parent.width - 40; height: 84
            font.family: calc.theme.monoFamily; font.pixelSize: 56; font.weight: Font.Bold
            minimumPixelSize: 5; fontSizeMode: Text.Fit
            color: calc.theme.ink
            text: calc.controller.result || ""
            horizontalAlignment: Text.AlignRight; verticalAlignment: Text.AlignVCenter
            textFormat: Text.PlainText; wrapMode: Text.NoWrap
        }
        Text {
            objectName: calc.failed ? "calculatorError" : "calculatorPreview"
            x: 20; y: 142; width: parent.width - 40; height: 30
            visible: text !== ""
            text: calc.failed ? calc.controller.error
                : calc.controller.preview ? "= " + calc.controller.preview : ""
            color: calc.failed ? calc.theme.danger : calc.theme.accent
            font.family: calc.failed ? calc.theme.fontFamily : calc.theme.monoFamily
            font.pixelSize: calc.theme.fontSubtitle
            horizontalAlignment: Text.AlignRight; verticalAlignment: Text.AlignVCenter
            textFormat: Text.PlainText; elide: Text.ElideLeft
        }
    }
    Item {
        id: keys
        x: 0; y: screen.height + 16
        width: calc.historyOpen ? calc.width - historyPanel.width - 16 : calc.width
        readonly property real spacing: 10
        readonly property real cellWidth: (width - 3 * spacing) / 4
        readonly property real cellHeight: Math.max(44, Math.floor((calc.height - y - 5 * spacing) / 6))
        height: 6 * cellHeight + 5 * spacing
        Repeater {
            model: ["AC","(",")","⌫", "7","8","9","÷", "4","5","6","×", "1","2","3","−", "±","0",".","+", "%","="]
            ToolKey {
                required property string modelData
                required property int index
                readonly property bool operator: ["÷","×","−","+"].includes(modelData)
                objectName: "calculatorKey-" + modelData
                x: (index % 4) * (keys.cellWidth + keys.spacing)
                y: Math.floor(index / 4) * (keys.cellHeight + keys.spacing)
                width: modelData === "=" ? 3 * keys.cellWidth + 2 * keys.spacing : keys.cellWidth
                height: keys.cellHeight; radius: calc.theme.radiusPanel
                theme: calc.theme; label: modelData; mono: modelData !== "AC"
                variant: modelData === "=" ? "primary"
                    : operator || ["AC","(",")","⌫","%"].includes(modelData) ? "fn" : "key"
                ink: modelData === "=" ? calc.theme.accentInk
                    : modelData === "AC" ? calc.theme.danger
                    : operator ? calc.theme.accent : calc.theme.ink
                fontSize: modelData === "AC" ? calc.theme.fontTitle : calc.historyOpen ? 24 : 30
                accessibleName: modelData === "⌫" ? "Стерти символ" : modelData
                onClicked: calc.controller.calcKey(modelData)
            }
        }
    }
    Rectangle {
        id: historyPanel
        x: calc.width - width; y: keys.y; width: 244; height: keys.height
        visible: calc.historyOpen
        radius: calc.theme.radiusLarge
        color: calc.theme.surface; border.width: 1; border.color: calc.theme.border
        Text {
            x: 16; y: 8; height: 44; verticalAlignment: Text.AlignVCenter
            text: "Історія"; color: calc.theme.ink
            font.family: calc.theme.fontFamily
            font.pixelSize: calc.theme.fontBody; font.weight: Font.Bold
        }
        ToolKey {
            objectName: "calculatorHistoryClear"
            anchors.right: parent.right; anchors.rightMargin: 8; y: 8
            theme: calc.theme; variant: "ghost"; fontSize: calc.theme.fontCaption
            ink: calc.theme.inkMuted; label: "Очистити"; accessibleName: "Очистити історію"
            visible: history.count > 0
            onClicked: calc.controller.clearHistory()
        }
        ListView {
            id: history
            objectName: "calculatorHistory"
            x: 12; y: 60; width: parent.width - 24; height: Math.max(0, parent.height - y - 12)
            model: calc.historyOpen ? calc.controller.history : []; clip: true; spacing: 8
            boundsBehavior: Flickable.StopAtBounds
            delegate: Rectangle {
                id: historyRow
                required property var modelData
                width: history.width; height: 76; radius: calc.theme.radiusControl
                color: calc.theme.surfaceAlt; border.width: 1; border.color: calc.theme.border
                Text {
                    x: 12; y: 8; width: parent.width - 24; height: 24
                    text: historyRow.modelData.expression; textFormat: Text.PlainText
                    elide: Text.ElideLeft; horizontalAlignment: Text.AlignRight
                    color: calc.theme.inkMuted
                    font.family: calc.theme.monoFamily; font.pixelSize: calc.theme.fontCaption
                }
                Text {
                    x: 12; y: 36; width: parent.width - 24; height: 32
                    text: historyRow.modelData.result; textFormat: Text.PlainText
                    elide: Text.ElideLeft; horizontalAlignment: Text.AlignRight
                    color: calc.theme.ink
                    font.family: calc.theme.monoFamily; font.pixelSize: calc.theme.fontTitle; font.weight: Font.Bold
                }
                TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: calc.controller.recall(historyRow.modelData.result) }
                Accessible.role: Accessible.Button
                Accessible.name: historyRow.modelData.expression + " = " + historyRow.modelData.result
            }
        }
        Text {
            anchors.centerIn: parent; width: parent.width - 32
            visible: history.count === 0
            text: "Поки немає збережених обчислень"; wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter; color: calc.theme.inkMuted
            font.family: calc.theme.fontFamily; font.pixelSize: calc.theme.fontSecondary
        }
    }
}
