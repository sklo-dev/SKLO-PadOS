// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

FocusScope {
    id: panel
    objectName: "programPanel"
    width: 768; height: availableHeight
    required property var theme
    required property var settings
    required property var controller
    required property string appId
    property bool format24:true
    property bool presented: visible && enabled
    property real availableHeight: 1024
    property var keyboardController:null
    signal closeRequested()
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    readonly property string typeface: settings.font
    readonly property bool filesOpen: appId === "sklo-files"
    readonly property bool terminalOpen: appId === "sklo-terminal"
    readonly property bool viewerOpen: appId === "sklo-viewer"
    // «Файли» під «Переглядом» лишаються: тека, сортування, пошук і прокрутка не губляться.
    // Напряму від appId: проміжні filesOpen/viewerOpen оновлюються по черзі й знищили б сторінку.
    readonly property bool filesKept: appId === "sklo-files" ||
        (appId === "sklo-viewer" && !!controller && controller.viewerFromFiles)
    // Новий вигляд: програма займає все місце під смугою стану (768 завширшки),
    // сама малює заголовок і поля; верхньої «‹ Назад» немає.
    readonly property var redesigned: [
        "sklo-vault",
        "sklo-calculator",
        "sklo-converter",
        "sklo-scanner",
        "sklo-stopwatch",
        "sklo-timer",
        "sklo-alarm",
        "sklo-calendar",
        "sklo-reminders",
        "sklo-notes",
        "sklo-files",
        "sklo-viewer",
        "sklo-terminal",
        "sklo-merge",
        "sklo-mines",
        "sklo-cards",
        "sklo-snake",
    ]
    readonly property bool gameOpen: ["sklo-merge","sklo-mines","sklo-cards","sklo-snake"].includes(appId)
    readonly property bool ownHeader: redesigned.includes(appId)
    readonly property var titles: ({
        "sklo-notes": "Нотатки", "sklo-calculator": "Калькулятор", "sklo-stopwatch": "Секундомір",
        "sklo-timer": "Таймер", "sklo-alarm": "Будильник", "sklo-calendar": "Календар", "sklo-reminders": "Нагадування", "sklo-scanner": "Сканер",
        "sklo-merge": "Злиття", "sklo-mines": "Сапер", "sklo-cards": "Пасьянс", "sklo-snake": "Змійка",
        "sklo-converter": "Конвертер"
    })
    function openCalendarEvent(ident,day) {
        if(panel.appId==="sklo-calendar" && page.item)page.item.openEvent(ident,day)
    }
    function prepareScreenshot() {
        if (filesOpen && page.item) page.item.prepareScreenshot()
    }
    function leaveViewer() {
        if (!controller.returnToFiles()) closeRequested()
        else restoreFocus()
    }
    function restoreFocus() {
        panel.forceActiveFocus()
    }
    function back() {
        if (controller && controller.printing && controller.printing.active) { controller.printing.dismiss(); return }
        if (keyboardController && keyboardController.opened) {keyboardController.hide();return}
        if (viewerOpen) { leaveViewer(); return }
        if (page.item && page.item.back && page.item.back()) return
        closeRequested()
    }
    function showKeyboard(field,purpose,enterLabel,terminalTarget) {
        keyboardRequested(field,purpose,enterLabel,terminalTarget)
    }
    function hideKeyboard() {
        keyboardHideRequested()
        panel.forceActiveFocus()
    }
    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Escape || event.key === Qt.Key_Back) {
            panel.back()
            event.accepted = true
        }
    }
    Rectangle { anchors.fill: parent; color: panel.ownHeader ? panel.theme.canvas : panel.theme.colorFor("backdrop") }
    SettingButton {
        x: 24; y: panel.theme.statusHeight + 8
        visible: !panel.ownHeader
        height: 44
        theme: panel.theme; typeface: panel.typeface; label: "‹ Назад"
        onClicked: panel.back()
    }
    SettingText {
        x: 24; y: panel.theme.statusHeight + 60; width: 720; height: 48
        visible: !panel.ownHeader
        theme: panel.theme; typeface: panel.typeface; metric: theme.typeScale.largeTitle
        text: panel.titles[panel.appId] || ""
    }
    Loader {
        id: page
        enabled: !panel.viewerOpen && (!panel.controller || !panel.controller.printing || !panel.controller.printing.active)
        visible: !panel.viewerOpen
        objectName: "programPageLoader"
        x: panel.ownHeader ? 0 : 24
        y: panel.ownHeader ? panel.theme.statusHeight : 145
        width: panel.ownHeader ? panel.width : 720
        height: panel.ownHeader ? Math.max(220, panel.availableHeight-y) :
                Math.max(220, Math.min(945-y, panel.availableHeight-y-15))
        sourceComponent: panel.appId === "sklo-vault" ? vaultPage :
                         panel.appId === "sklo-notes" ? notesPage :
                         panel.appId === "sklo-calculator" ? calcPage :
                         panel.appId === "sklo-converter" ? converterPage :
                         ["sklo-stopwatch", "sklo-timer", "sklo-alarm"].includes(panel.appId) ? clockPage :
                         panel.filesKept ? filesPage :
                         panel.terminalOpen ? terminalPage : panel.appId === "sklo-calendar" ? calendarPage :
                         panel.appId === "sklo-reminders" ? remindersPage :
                         panel.gameOpen ? gamesPage : panel.appId === "sklo-scanner" ? scannerPage : null
    }
    Component {
        id: vaultPage
        VaultProgram {
            theme: panel.theme; controller: panel.controller.vault
            onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.showKeyboard(field,purpose,enterLabel,terminalTarget) }
            onKeyboardHideRequested: panel.hideKeyboard()
        }
    }
    Component {
        id: scannerPage
        ScannerProgram {
            theme: panel.theme; typeface: panel.typeface
            controller: panel.controller.scanner
        }
    }
    Loader {
        objectName: "viewerPageLoader"
        x: 0; y: panel.theme.statusHeight
        width: panel.width; height: Math.max(220, panel.availableHeight-y)
        active: panel.viewerOpen
        enabled: !panel.controller || !panel.controller.printing || !panel.controller.printing.active
        sourceComponent: FileViewer {
            theme: panel.theme; controller: panel.controller ? panel.controller.files : null
            onCloseRequested: panel.back()
            onOpenFilesRequested: panel.controller.openFilesFromViewer()
        }
    }
    Loader {
        anchors.fill: parent; z: 20
        active: !!panel.controller && !!panel.controller.printing && panel.controller.printing.active
        sourceComponent: PrintDialog {
            theme: panel.theme; typeface: panel.typeface
            controller: panel.controller.printing
            presented: panel.presented
        }
    }
    Component {
        id: gamesPage
        GamesProgram {
            theme: panel.theme; typeface: panel.typeface
            controller: panel.controller ? panel.controller.games : null
            presented: panel.presented && panel.gameOpen
            onCloseRequested: panel.closeRequested()
        }
    }
    Component {
        id: notesPage
        NotesProgram {
            theme: panel.theme; typeface: panel.typeface; controller: panel.controller
            onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.showKeyboard(field,purpose,enterLabel,terminalTarget) }
            onKeyboardHideRequested: panel.hideKeyboard()
        }
    }
    Component {
        id: calcPage
        CalculatorProgram {
            theme: panel.theme; typeface: panel.typeface; controller: panel.controller
        }
    }
    Component {
        id: converterPage
        ConverterProgram {
            theme: panel.theme; typeface: panel.typeface; controller: panel.controller.converter
            onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.showKeyboard(field,purpose,enterLabel,terminalTarget) }
            onKeyboardHideRequested: panel.hideKeyboard()
        }
    }
    Component {
        id: calendarPage
        CalendarProgram {
            theme: panel.theme; typeface: panel.typeface; controller: panel.controller ? panel.controller.calendar : null
            format24:panel.format24
            onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.showKeyboard(field,purpose,enterLabel,terminalTarget) }
            onKeyboardHideRequested: panel.hideKeyboard()
        }
    }
    Component {
        id:remindersPage
        RemindersProgram {
            theme:panel.theme;typeface:panel.typeface;controller:panel.controller.reminders;format24:panel.format24
            wakeAvailable:panel.controller.wakeAvailable;wakeError:panel.controller.wakeError
            onKeyboardRequested:function(f,p,e,t){panel.showKeyboard(f,p,e,t)}
            onKeyboardHideRequested:panel.hideKeyboard()
        }
    }
    Component {
        id: clockPage
        ClockProgram {
            kind:panel.appId;theme:panel.theme;typeface:panel.typeface;controller:panel.controller;format24:panel.format24
            onKeyboardRequested:function(f,p,e,t){panel.showKeyboard(f,p,e,t)}
            onKeyboardHideRequested:panel.hideKeyboard()
        }
    }
    Component {
        id: filesPage
        FilesProgram {
            theme: panel.theme; typeface: panel.typeface; controller: panel.controller ? panel.controller.files : null
            onBackRequested: panel.back()
            onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.showKeyboard(field,purpose,enterLabel,terminalTarget) }
            onKeyboardHideRequested: panel.hideKeyboard()
        }
    }
    Component {
        id: terminalPage
        TerminalProgram {
            theme: panel.theme; typeface: panel.typeface; controller: panel.controller ? panel.controller.terminal : null
            keyboardController: panel.keyboardController
            onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.showKeyboard(field,purpose,enterLabel,terminalTarget) }
            onKeyboardHideRequested: panel.hideKeyboard()
        }
    }
    SettingText {
        x: 24; y: Math.min(950,panel.height-52); width: 720; height: 52
        theme: panel.theme; typeface: panel.typeface; role: "criticalFill"; metric: theme.typeScale.callout
        text: controller ? controller.error : ""; visible: text.length > 0 && panel.appId !== "sklo-calculator"
        elide: Text.ElideRight; maximumLineCount: 2
    }
    Component.onCompleted: restoreFocus()
}
