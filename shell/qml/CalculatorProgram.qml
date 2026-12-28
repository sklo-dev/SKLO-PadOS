// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: calc
    objectName: "calculatorProgram"
    required property var theme
    required property string typeface
    required property var controller
    function back() { return keys.back() }
    Text {
        x: calc.theme.screenMargin; y: 12; height: 48
        verticalAlignment: Text.AlignVCenter
        text: "Калькулятор"; color: calc.theme.ink
        font.family: calc.theme.fontFamily
        font.pixelSize: calc.theme.fontDisplay; font.weight: Font.Bold
    }
    ToolKey {
        objectName: "calculatorHistoryButton"
        anchors.right: parent.right; anchors.rightMargin: calc.theme.screenMargin
        y: 14; width: Math.max(128, implicitWidth)
        theme: calc.theme
        readonly property int count: calc.controller.history.length
        label: count ? "Історія · " + count : "Історія"
        accessibleName: "Історія"
        variant: keys.historyOpen ? "soft" : "key"
        onClicked: keys.historyOpen = !keys.historyOpen
    }
    CalculatorKeys {
        id: keys
        x: calc.theme.screenMargin; y: 72
        width: calc.width - 2 * calc.theme.screenMargin
        height: calc.height - y - calc.theme.screenMargin
        theme: calc.theme; typeface: calc.typeface; controller: calc.controller
    }
}
