// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

FocusScope {
    id: dialog
    objectName: "printDialog"
    required property var theme
    required property string typeface
    required property var controller
    property bool presented: visible
    property int copies: 1
    property int firstPage: 1
    property int lastPage: 1
    property int previousPages: 0
    property string colorMode: "auto"
    property bool fitImage: true
    property bool duplex: false
    property bool reverseEven: true
    property bool stackConfirmed: false
    readonly property bool ready: !controller.busy && controller.pages > 0
    readonly property var printer: controller.printer
    readonly property bool options: controller.stage === "options"
    readonly property bool validPrinter: printer.verified === true && (printer.media || []).includes(controller.media)
    function syncOptions() {
        const pages = controller.pages
        if (previousPages !== pages) {
            firstPage = 1
            lastPage = Math.max(1,pages)
            previousPages = pages
            if (pages < 2) duplex = false
        }
        if ((colorMode === "color" && !printer.color) || (colorMode === "monochrome" && !printer.mono)) colorMode = "auto"
        if (controller.stage !== "reload") stackConfirmed = false
    }
    Component.onCompleted: { syncOptions(); forceActiveFocus() }
    Connections { target: dialog.controller; function onChanged() { dialog.syncOptions() } }
    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Escape || event.key === Qt.Key_Back) {
            controller.dismiss()
            event.accepted = true
        }
    }
    Rectangle { anchors.fill: parent; color: "#99000000" }
    MouseArea { anchors.fill: parent; onClicked: {} }
    Rectangle {
        anchors.centerIn: parent
        width: Math.min(720,parent.width-36)
        height: Math.min(880,parent.height-36)
        radius: dialog.theme.cardRadius
        color: dialog.theme.colorFor("card")
        MouseArea { anchors.fill: parent; onClicked: {} }
        SettingText {
            x: 20; y: 12; width: parent.width-40; height: 48
            theme: dialog.theme; typeface: dialog.typeface; metric: theme.typeScale.title2
            text: "Друк"
        }
        Flickable {
            id: scroll
            x: 20; y: 68; width: parent.width-40; height: parent.height-228
            clip: true; contentWidth: width; contentHeight: body.height
            boundsBehavior: Flickable.StopAtBounds
            Column {
                id: body
                width: scroll.width; spacing: 10
                SettingText {
                    width: parent.width; height: 48; visible: dialog.options
                    theme: dialog.theme; typeface: dialog.typeface
                    text: "Принтери в домашній мережі"
                }
                Repeater {
                    model: dialog.options ? dialog.controller.printers : []
                    delegate: Rectangle {
                        required property var modelData
                        required property int index
                        width: body.width; height: 84; radius: 12
                        color: index===dialog.controller.selected ? dialog.theme.colorFor("accentSoft") : dialog.theme.colorFor("overlay")
                        opacity: modelData.verified ? 1 : .65
                        SettingText {
                            x: 12; y: 4; width: parent.width-24; height: 34
                            theme: dialog.theme; typeface: dialog.typeface
                            text: modelData.name+" · "+modelData.state
                        }
                        SettingText {
                            x: 12; y: 38; width: parent.width-24; height: 42
                            theme: dialog.theme; typeface: dialog.typeface; metric: theme.typeScale.footnote; role: "muted"
                            text: modelData.ink; maximumLineCount: 2; elide: Text.ElideRight
                        }
                        MouseArea { anchors.fill: parent; enabled: !dialog.controller.busy; onClicked: dialog.controller.select(index) }
                        Accessible.role: Accessible.Button
                        Accessible.name: modelData.name
                    }
                }
                SettingButton {
                    width: parent.width; height: 48
                    theme: dialog.theme; typeface: dialog.typeface; label: "Оновити принтери"
                    visible: dialog.options; enabled: dialog.ready
                    onClicked: dialog.controller.refresh()
                }
                Row {
                    width: parent.width; height: 48; spacing: 8; visible: dialog.options
                    SettingText { width: 150; height: 48; theme: dialog.theme; typeface: dialog.typeface; text: "Копії" }
                    SettingButton { width: 64; height: 48; theme: dialog.theme; typeface: dialog.typeface; label: "−"; enabled: dialog.ready && dialog.copies>1 && !dialog.duplex; onClicked: dialog.copies-- }
                    SettingText { width: 72; height: 48; theme: dialog.theme; typeface: dialog.typeface; text: String(dialog.copies); horizontalAlignment: Text.AlignHCenter }
                    SettingButton { width: 64; height: 48; theme: dialog.theme; typeface: dialog.typeface; label: "+"; enabled: dialog.ready && dialog.copies<20 && !dialog.duplex; onClicked: dialog.copies++ }
                }
                Row {
                    width: parent.width; height: 48; spacing: 8; visible: dialog.options
                    SettingText { width: 150; height: 48; theme: dialog.theme; typeface: dialog.typeface; text: "Папір" }
                    Repeater {
                        model: ["A4","Letter"]
                        delegate: SettingButton {
                            required property string modelData
                            width: 120; height: 48; theme: dialog.theme; typeface: dialog.typeface; label: modelData
                            filled: dialog.controller.media===modelData
                            enabled: dialog.ready && (dialog.printer.media || []).includes(modelData)
                            onClicked: dialog.controller.setMedia(modelData)
                        }
                    }
                }
                Row {
                    width: parent.width; height: 48; spacing: 8; visible: dialog.options
                    SettingButton { width: 144; height: 48; theme: dialog.theme; typeface: dialog.typeface; label: "Авто"; filled: dialog.colorMode==="auto"; enabled: dialog.ready; onClicked: dialog.colorMode="auto" }
                    SettingButton { width: 170; height: 48; theme: dialog.theme; typeface: dialog.typeface; label: "Кольоровий"; filled: dialog.colorMode==="color"; enabled: dialog.ready && !!dialog.printer.color; onClicked: dialog.colorMode="color" }
                    SettingButton { width: 176; height: 48; theme: dialog.theme; typeface: dialog.typeface; label: "Чорно-білий"; filled: dialog.colorMode==="monochrome"; enabled: dialog.ready && !!dialog.printer.mono; onClicked: dialog.colorMode="monochrome" }
                }
                SettingText { width: parent.width; height: 42; theme: dialog.theme; typeface: dialog.typeface; visible: dialog.options; text: "Сторінки · "+dialog.controller.pages }
                Row {
                    width: parent.width; height: 48; spacing: 6; visible: dialog.options
                    SettingButton { width: 48; height: 48; theme: dialog.theme; typeface: dialog.typeface; label: "−"; enabled: dialog.ready && dialog.firstPage>1; onClicked: dialog.firstPage-- }
                    SettingText { width: 64; height: 48; theme: dialog.theme; typeface: dialog.typeface; text: String(dialog.firstPage); horizontalAlignment: Text.AlignHCenter }
                    SettingButton { width: 48; height: 48; theme: dialog.theme; typeface: dialog.typeface; label: "+"; enabled: dialog.ready && dialog.firstPage<dialog.lastPage; onClicked: dialog.firstPage++ }
                    SettingText { width: 32; height: 48; theme: dialog.theme; typeface: dialog.typeface; text: "—"; horizontalAlignment: Text.AlignHCenter }
                    SettingButton { width: 48; height: 48; theme: dialog.theme; typeface: dialog.typeface; label: "−"; enabled: dialog.ready && dialog.lastPage>dialog.firstPage; onClicked: dialog.lastPage-- }
                    SettingText { width: 64; height: 48; theme: dialog.theme; typeface: dialog.typeface; text: String(dialog.lastPage); horizontalAlignment: Text.AlignHCenter }
                    SettingButton { width: 48; height: 48; theme: dialog.theme; typeface: dialog.typeface; label: "+"; enabled: dialog.ready && dialog.lastPage<dialog.controller.pages; onClicked: dialog.lastPage++ }
                    SettingButton { width: 100; height: 48; theme: dialog.theme; typeface: dialog.typeface; label: "Усі"; enabled: dialog.ready; onClicked: {dialog.firstPage=1;dialog.lastPage=dialog.controller.pages} }
                }
                SettingButton {
                    width: parent.width; height: 48; theme: dialog.theme; typeface: dialog.typeface
                    visible: dialog.options; enabled: dialog.ready
                    label: (dialog.fitImage ? "✓ " : "○ ")+"За розміром сторінки"
                    onClicked: dialog.fitImage=!dialog.fitImage
                }
                SettingButton {
                    width: parent.width; height: 48; theme: dialog.theme; typeface: dialog.typeface
                    visible: dialog.options; enabled: dialog.ready && dialog.controller.pages>1 && dialog.firstPage<dialog.lastPage
                    label: (dialog.duplex ? "✓ " : "○ ")+"Ручний двобічний друк (1 копія)"
                    onClicked: {dialog.duplex=!dialog.duplex;if(dialog.duplex)dialog.copies=1}
                }
                SettingText {
                    width: parent.width; height: 76; theme: dialog.theme; typeface: dialog.typeface; role: "muted"
                    visible: dialog.options && dialog.duplex
                    text: "Спершу непарні сторінки вибраного діапазону. Потім — парні після підтвердження. Напрямок подавання перевірте на пробному аркуші."
                }
                SettingButton {
                    width: parent.width; height: 48; theme: dialog.theme; typeface: dialog.typeface
                    visible: dialog.options && dialog.duplex; enabled: dialog.ready
                    label: "Парні: "+(dialog.reverseEven ? "зворотний порядок" : "прямий порядок")
                    onClicked: dialog.reverseEven=!dialog.reverseEven
                }
                SettingText {
                    width: parent.width; height: 48; theme: dialog.theme; typeface: dialog.typeface
                    visible: !dialog.options; text: dialog.controller.job ? "Завдання "+dialog.controller.job : ""
                }
                SettingText {
                    width: parent.width; height: 180; theme: dialog.theme; typeface: dialog.typeface
                    visible: dialog.controller.stage==="reload"; text: dialog.controller.reloadHint
                }
                SettingButton {
                    width: parent.width; height: 64; theme: dialog.theme; typeface: dialog.typeface
                    visible: dialog.controller.stage==="reload"; filled: dialog.stackConfirmed
                    label: (dialog.stackConfirmed ? "✓ " : "○ ")+"Стос перевернуто, папір готовий"
                    onClicked: dialog.stackConfirmed=!dialog.stackConfirmed
                }
                SettingButton {
                    width: parent.width; height: 48; theme: dialog.theme; typeface: dialog.typeface
                    visible: dialog.controller.stage==="queued"; enabled: !dialog.controller.busy
                    label: "Перевірити стан"; onClicked: dialog.controller.refreshJob()
                }
                SettingButton {
                    width: parent.width; height: 48; theme: dialog.theme; typeface: dialog.typeface
                    visible: dialog.controller.polling && !dialog.controller.cancelling
                    label: "Припинити перевірку стану"; onClicked: dialog.controller.abort()
                }
                SettingButton {
                    width: parent.width; height: 48; theme: dialog.theme; typeface: dialog.typeface
                    visible: dialog.controller.stage==="queued"; enabled: !dialog.controller.busy
                    label: "Закрити, залишивши завдання CUPS"; onClicked: dialog.controller.leaveQueued()
                }

            }
        }
        SettingText {
            x: 20; y: parent.height-142; width: parent.width-40; height: 68
            theme: dialog.theme; typeface: dialog.typeface; role: "muted"
            text: [dialog.controller.jobMessage, dialog.controller.busy ? "Виконується…" : dialog.controller.message].filter(s=>!!s).join("\n")
            maximumLineCount: 3; elide: Text.ElideRight
        }
        Row {
            x: 20; y: parent.height-68; width: parent.width-40; spacing: 8
            SettingButton {
                width: (parent.width-8)/2; height: 52; theme: dialog.theme; typeface: dialog.typeface
                label: dialog.controller.cancelRequested ? "Скасування запитано" :
                       dialog.controller.stage==="queued" ? "Скасувати завдання CUPS" :
                       dialog.controller.stage==="reload" ? "Відмовитися від 2-го етапу" :
                       dialog.controller.busy ? "Припинити операцію" : "Закрити"
                enabled: !dialog.controller.cancelling && !dialog.controller.cancelRequested
                onClicked: {if(!dialog.controller.dismiss())dialog.controller.cancelPrint()}
            }
            SettingButton {
                width: (parent.width-8)/2; height: 52; theme: dialog.theme; typeface: dialog.typeface; filled: true
                label: dialog.controller.stage==="reload" ? "Друк парних" : dialog.duplex ? "Друк непарних" : "Друк"
                visible: dialog.options || dialog.controller.stage==="reload"
                enabled: !dialog.controller.busy && (dialog.controller.stage==="reload" ? dialog.stackConfirmed :
                         dialog.ready && dialog.validPrinter && (!dialog.duplex || dialog.lastPage>dialog.firstPage))
                onClicked: {
                    if(dialog.controller.stage==="reload")dialog.controller.printBack(dialog.stackConfirmed)
                    else dialog.controller.printDocument(dialog.copies,dialog.colorMode,dialog.firstPage,dialog.lastPage,dialog.fitImage,dialog.duplex,dialog.reverseEven)
                }
            }
        }
    }
    Timer {
        interval: 3000; repeat: true
        running: dialog.visible && dialog.presented && dialog.controller.autoPoll && dialog.controller.stage==="queued"
        onTriggered: if(!dialog.controller.busy)dialog.controller.refreshJob()
    }
}
