// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: calc
    objectName: "calculatorProgram"
    required property var theme
    required property string typeface
    required property var controller
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    property int tab: 0
    function back() {
        if (page.item && page.item.back && page.item.back()) return true
        if (tab !== 0) { keyboardHideRequested(); tab = 0; return true }
        return false
    }
    Row {
        width: parent.width; spacing: 12
        Repeater {
            model: ["Калькулятор", "Конвертер"]
            SettingButton {
                required property int index
                required property string modelData
                width: (calc.width - (calc.tab===0?82:12)) / 2; height: 52
                theme: calc.theme; typeface: calc.typeface; label: modelData
                filled: calc.tab === index; role: filled ? "accent" : "primary"
                onClicked: { calc.keyboardHideRequested(); calc.tab = index }
            }
        }
        SettingButton {
            objectName:"calculatorHistoryButton"
            width:58;height:52;visible:calc.tab===0
            theme:calc.theme;typeface:calc.typeface;label:"◷";metric:theme.typeScale.title1
            filled:!!page.item&&calc.tab===0&&page.item.historyOpen===true
            Accessible.name:"Історія"
            onClicked:if(page.item&&calc.tab===0&&typeof page.item.historyOpen==='boolean')page.item.historyOpen=!page.item.historyOpen
        }
    }
    Loader {
        id: page
        x: 0; y: 64; width: parent.width; height: parent.height - y
        sourceComponent: calc.tab === 0 ? keysPage : converterPage
    }
    Component {
        id: keysPage
        CalculatorKeys { theme: calc.theme; typeface: calc.typeface; controller: calc.controller }
    }
    Component {
        id: converterPage
        ConverterProgram {
            theme: calc.theme; typeface: calc.typeface; controller: calc.controller.converter
            onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { calc.keyboardRequested(field,purpose,enterLabel,terminalTarget) }
            onKeyboardHideRequested: calc.keyboardHideRequested()
        }
    }
}
