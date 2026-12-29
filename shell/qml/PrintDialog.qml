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
    component Label: Text {
        color: dialog.theme.inkMuted
        font.family: dialog.theme.fontFamily
        font.pixelSize: dialog.theme.fontSecondary
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
        verticalAlignment: Text.AlignVCenter
    }
    component Block: Rectangle {
        default property alias content: inner.data
        width: parent ? parent.width : 0
        height: inner.height + 24
        radius: dialog.theme.radiusPanel
        color: dialog.theme.surfaceAlt
        Column { id: inner; x: 12; y: 12; width: parent.width - 24; spacing: 8 }
    }
    // Кнопка на тлі блоку: невибрана світліша за блок.
    component Choice: ToolKey {
        property bool current: false
        theme: dialog.theme
        variant: current ? "primary" : "key"
    }
    component Stepper: Row {
        id: stepper
        property int value: 0
        property bool canLess: false
        property bool canMore: false
        property string name: ""
        signal less()
        signal more()
        spacing: 6
        Choice { width: 48; height: 48; label: "−"; fontSize: dialog.theme.fontTitle; accessibleName: "Менше: " + stepper.name; enabled: stepper.canLess; onClicked: stepper.less() }
        Label { width: 48; height: 48; horizontalAlignment: Text.AlignHCenter; color: dialog.theme.ink; font.pixelSize: dialog.theme.fontTitle; font.weight: Font.Bold; text: String(stepper.value) }
        Choice { width: 48; height: 48; label: "+"; fontSize: dialog.theme.fontTitle; accessibleName: "Більше: " + stepper.name; enabled: stepper.canMore; onClicked: stepper.more() }
    }

    Rectangle { anchors.fill: parent; color: dialog.theme.scrim }
    MouseArea { anchors.fill: parent; onClicked: {} }
    Rectangle {
        id: card
        anchors.centerIn: parent
        width: Math.min(720,parent.width-36)
        height: Math.min(920,parent.height-36)
        radius: dialog.theme.radiusDialog
        color: dialog.theme.surface
        border.width: 1; border.color: dialog.theme.borderStrong
        MouseArea { anchors.fill: parent; onClicked: {} }
        Label {
            x: 20; y: 12; height: 34
            color: dialog.theme.ink
            font.pixelSize: dialog.theme.fontHeading; font.weight: Font.Bold
            text: "Друк"
        }
        Label {
            objectName: "printTitle"
            x: 20; y: 46; width: parent.width - 40 - 200; height: 20; wrapMode: Text.NoWrap; elide: Text.ElideRight
            text: (dialog.controller.title ? dialog.controller.title + " · " : "") + "Сторінок: " + dialog.controller.pages
        }
        ToolKey {
            x: parent.width - width - 12; y: 16; width: 180
            theme: dialog.theme; variant: "ghost"; label: "Оновити принтери"
            visible: dialog.options; enabled: dialog.ready
            onClicked: dialog.controller.refresh()
        }
        Flickable {
            id: scroll
            x: 20; y: 80; width: parent.width-40; height: parent.height - y - 164
            clip: true; contentWidth: width; contentHeight: body.height
            boundsBehavior: Flickable.StopAtBounds
            Column {
                id: body
                width: scroll.width; spacing: 12
                Row {
                    width: parent.width; spacing: 12
                    visible: dialog.options || sheet.visible
                    Column {
                        id: devices
                        width: parent.width - (sheet.visible ? sheet.width + 12 : 0); spacing: 8
                        Label { width: parent.width; height: 20; visible: dialog.options; text: "Принтери в домашній мережі" }
                        Repeater {
                            model: dialog.options ? dialog.controller.printers : []
                            delegate: Rectangle {
                                id: device
                                required property var modelData
                                required property int index
                                readonly property bool current: index === dialog.controller.selected
                                width: devices.width; height: 80; radius: dialog.theme.radiusPanel
                                color: current ? dialog.theme.accentSoft : dialog.theme.surfaceAlt
                                border.width: 1; border.color: current ? dialog.theme.accent : dialog.theme.border
                                opacity: modelData.verified ? 1 : .65
                                Label {
                                    x: 12; y: 6; width: parent.width-24; height: 30; wrapMode: Text.NoWrap; elide: Text.ElideRight
                                    color: dialog.theme.ink; font.pixelSize: dialog.theme.fontBody; font.weight: Font.Bold
                                    text: device.modelData.name+" · "+device.modelData.state
                                }
                                Label {
                                    x: 12; y: 38; width: parent.width-24; height: 36
                                    font.pixelSize: dialog.theme.fontCaption
                                    text: device.modelData.ink; maximumLineCount: 2; elide: Text.ElideRight
                                }
                                MouseArea { anchors.fill: parent; enabled: !dialog.controller.busy; onClicked: dialog.controller.select(device.index) }
                                Accessible.role: Accessible.Button
                                Accessible.name: modelData.name
                            }
                        }
                    }
                    Column {
                        id: sheet
                        width: 184; spacing: 8
                        visible: String(dialog.controller.preview) !== "" && picture.status !== Image.Error
                        Label { height: 20; text: "Перша сторінка" }
                        Rectangle {
                            width: parent.width; height: 224; radius: dialog.theme.radiusPanel
                            color: dialog.theme.canvasDeep
                            Image {
                                id: picture
                                objectName: "printPreview"
                                anchors.fill: parent; anchors.margins: 10
                                source: dialog.controller.preview
                                sourceSize.width: 360; sourceSize.height: 480
                                autoTransform: true
                                fillMode: Image.PreserveAspectFit; asynchronous: true; cache: false
                            }
                        }
                    }
                }
                Row {
                    width: parent.width; spacing: 12; visible: dialog.options
                    Block {
                        width: (parent.width - 12) / 2
                        Label { height: 20; text: "Копії" }
                        Stepper {
                            name: "копії"; value: dialog.copies
                            canLess: dialog.ready && dialog.copies>1 && !dialog.duplex
                            canMore: dialog.ready && dialog.copies<20 && !dialog.duplex
                            onLess: dialog.copies--
                            onMore: dialog.copies++
                        }
                    }
                    Block {
                        width: (parent.width - 12) / 2
                        Label { height: 20; text: "Папір" }
                        Row {
                            spacing: 8
                            Repeater {
                                model: ["A4","Letter"]
                                delegate: Choice {
                                    required property string modelData
                                    width: 120; height: 48; label: modelData
                                    current: dialog.controller.media===modelData
                                    enabled: dialog.ready && (dialog.printer.media || []).includes(modelData)
                                    onClicked: dialog.controller.setMedia(modelData)
                                }
                            }
                        }
                    }
                }
                Block {
                    visible: dialog.options
                    Label { height: 20; text: "Колір" }
                    Row {
                        id: colors
                        readonly property real cell: (card.width - 40 - 24 - 16) / 3
                        spacing: 8
                        Choice { width: colors.cell; height: 48; label: "Авто"; current: dialog.colorMode==="auto"; enabled: dialog.ready; onClicked: dialog.colorMode="auto" }
                        Choice { width: colors.cell; height: 48; label: "Кольоровий"; current: dialog.colorMode==="color"; enabled: dialog.ready && !!dialog.printer.color; onClicked: dialog.colorMode="color" }
                        Choice { width: colors.cell; height: 48; label: "Чорно-білий"; current: dialog.colorMode==="monochrome"; enabled: dialog.ready && !!dialog.printer.mono; onClicked: dialog.colorMode="monochrome" }
                    }
                }
                Block {
                    visible: dialog.options
                    Item {
                        width: parent.width; height: 44
                        Label { height: 44; text: "Сторінки · "+dialog.controller.pages }
                        Choice { anchors.right: parent.right; width: 80; label: "Усі"; enabled: dialog.ready; onClicked: {dialog.firstPage=1;dialog.lastPage=dialog.controller.pages} }
                    }
                    Row {
                        spacing: 16
                        Stepper {
                            name: "перша сторінка"; value: dialog.firstPage
                            canLess: dialog.ready && dialog.firstPage>1
                            canMore: dialog.ready && dialog.firstPage<dialog.lastPage
                            onLess: dialog.firstPage--
                            onMore: dialog.firstPage++
                        }
                        Label { height: 48; text: "—" }
                        Stepper {
                            name: "остання сторінка"; value: dialog.lastPage
                            canLess: dialog.ready && dialog.lastPage>dialog.firstPage
                            canMore: dialog.ready && dialog.lastPage<dialog.controller.pages
                            onLess: dialog.lastPage--
                            onMore: dialog.lastPage++
                        }
                    }
                    Choice {
                        width: parent.width; height: 48; enabled: dialog.ready
                        variant: dialog.fitImage ? "soft" : "key"
                        label: (dialog.fitImage ? "✓ " : "○ ")+"За розміром сторінки"
                        onClicked: dialog.fitImage=!dialog.fitImage
                    }
                    Choice {
                        width: parent.width; height: 48
                        enabled: dialog.ready && dialog.controller.pages>1 && dialog.firstPage<dialog.lastPage
                        variant: dialog.duplex ? "soft" : "key"
                        label: (dialog.duplex ? "✓ " : "○ ")+"Ручний двобічний друк (1 копія)"
                        onClicked: {dialog.duplex=!dialog.duplex;if(dialog.duplex)dialog.copies=1}
                    }
                    Label {
                        width: parent.width; visible: dialog.duplex
                        text: "Спершу непарні сторінки вибраного діапазону. Потім — парні після підтвердження. Напрямок подавання перевірте на пробному аркуші."
                    }
                    Choice {
                        width: parent.width; height: 48
                        visible: dialog.duplex; enabled: dialog.ready
                        label: "Парні: "+(dialog.reverseEven ? "зворотний порядок" : "прямий порядок")
                        onClicked: dialog.reverseEven=!dialog.reverseEven
                    }
                }
                Label {
                    width: parent.width; height: 48
                    visible: !dialog.options; color: dialog.theme.ink
                    text: dialog.controller.job ? "Завдання "+dialog.controller.job : ""
                }
                Label {
                    width: parent.width
                    visible: dialog.controller.stage==="reload"; color: dialog.theme.ink
                    font.pixelSize: dialog.theme.fontBody
                    text: dialog.controller.reloadHint
                }
                ToolKey {
                    width: parent.width; height: 64; theme: dialog.theme
                    visible: dialog.controller.stage==="reload"; variant: dialog.stackConfirmed ? "soft" : "fn"
                    label: (dialog.stackConfirmed ? "✓ " : "○ ")+"Стос перевернуто, папір готовий"
                    onClicked: dialog.stackConfirmed=!dialog.stackConfirmed
                }
                ToolKey {
                    width: parent.width; height: 48; theme: dialog.theme
                    visible: dialog.controller.stage==="queued"; enabled: !dialog.controller.busy
                    label: "Перевірити стан"; onClicked: dialog.controller.refreshJob()
                }
                ToolKey {
                    width: parent.width; height: 48; theme: dialog.theme
                    visible: dialog.controller.polling && !dialog.controller.cancelling
                    label: "Припинити перевірку стану"; onClicked: dialog.controller.abort()
                }
                ToolKey {
                    width: parent.width; height: 48; theme: dialog.theme
                    visible: dialog.controller.stage==="queued"; enabled: !dialog.controller.busy
                    label: "Закрити, залишивши завдання CUPS"; onClicked: dialog.controller.leaveQueued()
                }
            }
        }
        Label {
            x: 20; y: parent.height-156; width: parent.width-40; height: 68
            text: [dialog.controller.jobMessage, dialog.controller.busy ? "Виконується…" : dialog.controller.message].filter(s=>!!s).join("\n")
            maximumLineCount: 3; elide: Text.ElideRight
        }
        Row {
            x: 20; y: parent.height-76; width: parent.width-40; spacing: 12
            ToolKey {
                width: (parent.width-12)/2; height: 56; radius: dialog.theme.radiusPanel; theme: dialog.theme
                label: dialog.controller.cancelRequested ? "Скасування запитано" :
                       dialog.controller.stage==="queued" ? "Скасувати завдання CUPS" :
                       dialog.controller.stage==="reload" ? "Відмовитися від 2-го етапу" :
                       dialog.controller.busy ? "Припинити операцію" : "Закрити"
                enabled: !dialog.controller.cancelling && !dialog.controller.cancelRequested
                onClicked: {if(!dialog.controller.dismiss())dialog.controller.cancelPrint()}
            }
            ToolKey {
                width: (parent.width-12)/2; height: 56; radius: dialog.theme.radiusPanel; theme: dialog.theme
                variant: "primary"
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
