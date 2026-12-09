// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

FocusScope {
    id: panel
    objectName: "programPanel"
    width: 768; height: 1024
    required property var theme
    required property var settings
    required property var controller
    required property string appId
    property real availableHeight: 1024
    signal closeRequested()
    signal keyboardRequested()
    signal keyboardHideRequested()
    readonly property string typeface: settings.font
    readonly property var titles: ({"sklo-notes":"Нотатки", "sklo-calculator":"Калькулятор", "sklo-clock":"Годинник", "sklo-terminal":"Термінал"})
    function restoreFocus() {
        Qt.inputMethod.hide()
        panel.forceActiveFocus()
    }
    function back() {
        if (page.item && page.item.back && page.item.back()) return
        closeRequested()
    }
    function showKeyboard() {
        Qt.inputMethod.show()
        keyboardRequested()
    }
    function hideKeyboard() {
        Qt.inputMethod.commit()
        Qt.inputMethod.hide()
        keyboardHideRequested()
        panel.forceActiveFocus()
    }
    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Escape || event.key === Qt.Key_Back) {
            panel.back()
            event.accepted = true
        }
    }
    Rectangle { anchors.fill: parent; color: theme.colorFor("backdrop") }
    SettingButton {
        x: 24; y: panel.theme.statusHeight + 8
        theme: panel.theme; typeface: panel.typeface; label: "‹ Назад"
        onClicked: panel.back()
    }
    SettingText {
        x: 24; y: panel.theme.statusHeight + 60; width: 720; height: 48
        theme: panel.theme; typeface: panel.typeface; metric: theme.typeScale.largeTitle
        text: panel.titles[panel.appId] || ""
    }
    Loader {
        id: page
        objectName: "programPageLoader"
        x: 24; y: 145; width: 720; height: panel.appId === "sklo-terminal" ? Math.max(220, Math.min(800, panel.availableHeight - 160)) : 800
        sourceComponent: panel.appId === "sklo-notes" ? notesPage :
                         panel.appId === "sklo-calculator" ? calcPage :
                         panel.appId === "sklo-clock" ? clockPage :
                         panel.appId === "sklo-terminal" ? terminalPage : null
    }
    Component {
        id: notesPage
        NotesProgram {
            theme: panel.theme; typeface: panel.typeface; controller: panel.controller
            onKeyboardRequested: panel.showKeyboard()
            onKeyboardHideRequested: panel.hideKeyboard()
        }
    }
    Component { id: calcPage; CalculatorProgram { theme: panel.theme; typeface: panel.typeface; controller: panel.controller } }
    Component { id: clockPage; ClockProgram { theme: panel.theme; typeface: panel.typeface; controller: panel.controller } }
    Component {
        id: terminalPage
        TerminalProgram {
            theme: panel.theme; typeface: panel.typeface; controller: panel.controller ? panel.controller.terminal : null
            onKeyboardRequested: panel.showKeyboard()
            onKeyboardHideRequested: panel.hideKeyboard()
        }
    }
    SettingText {
        x: 24; y: 950; width: 720; height: 52
        theme: panel.theme; typeface: panel.typeface; role: "criticalFill"; metric: theme.typeScale.callout
        text: controller ? controller.error : ""; visible: text.length > 0
        elide: Text.ElideRight; maximumLineCount: 2
    }
    Component.onCompleted: restoreFocus()
}
