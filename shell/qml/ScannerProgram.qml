// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: page
    objectName: "scannerProgram"
    required property var theme
    required property string typeface
    required property var controller
    property int scannerIndex: 0
    property int dpi: 300
    property string mode: "Color"
    property string format: "PDF"
    property bool paramsOpen: false
    property int selected: 0
    property int previousCount: 0
    readonly property bool ready: !controller.busy && !controller.closePending
    readonly property bool hasScanner: scannerIndex < controller.scanners.length
    readonly property bool canScan: ready && !controller.unconfirmed && hasScanner
    readonly property var current: controller.pages[Math.min(selected, controller.count - 1)] || null
    readonly property string deviceName: hasScanner ? controller.scanners[scannerIndex].name : "Сканер не знайдено"
    readonly property string modeName: mode === "Color" ? "Кольоровий" : "Сірий"
    readonly property real margin: theme.screenMargin
    function back() {
        if (controller.closePending) { controller.returnToScan(); return true }
        if (paramsOpen) { paramsOpen = false; return true }
        return false
    }
    function scanPage() { controller.scan(scannerIndex, dpi, mode) }
    function follow() {
        // Нова сторінка одразу стає вибраною.
        if (controller.count > previousCount) selected = controller.count - 1
        else selected = Math.max(0, Math.min(selected, controller.count - 1))
        previousCount = controller.count
    }
    Component.onCompleted: { previousCount = 0; follow() }
    Connections { target: page.controller; function onChanged() { page.follow() } }

    component Label: Text {
        color: page.theme.inkMuted
        font.family: page.theme.fontFamily
        font.pixelSize: page.theme.fontSecondary
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
    }

    Item {
        anchors.fill: parent
        enabled: !page.controller.closePending && !page.paramsOpen
        Text {
            x: page.margin; y: 10; height: 34; verticalAlignment: Text.AlignVCenter
            text: "Сканер"; color: page.theme.ink
            font.family: page.theme.fontFamily
            font.pixelSize: page.theme.fontDisplay; font.weight: Font.Bold
        }
        Label {
            objectName: "scannerSummary"
            x: page.margin; y: 46; width: parent.width - 2 * x - 156; wrapMode: Text.NoWrap; elide: Text.ElideRight
            text: page.deviceName + " · зі скла · " + page.dpi + " dpi · " + page.modeName
        }
        ToolKey {
            objectName: "scannerParams"
            x: parent.width - width - page.margin; y: 18; width: 144
            theme: page.theme; variant: "key"; label: "Параметри"
            onClicked: page.paramsOpen = true
        }
        Rectangle {
            id: stage
            objectName: "scannerStage"
            x: page.margin; y: 76
            width: parent.width - 2 * page.margin
            height: bottom.y - y - 12
            radius: page.theme.radiusLarge
            color: page.theme.surface; border.width: 1; border.color: page.theme.border

            Column {
                visible: page.controller.count === 0
                anchors.centerIn: parent; width: parent.width - 48; spacing: 16
                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 176; height: 248; radius: page.theme.radiusPanel
                    color: page.theme.canvas; border.width: 2; border.color: page.theme.borderStrong
                    Label {
                        anchors.centerIn: parent; width: parent.width - 24
                        horizontalAlignment: Text.AlignHCenter; color: page.theme.ink
                        text: "Скло сканера A4\nбез автоподавача"
                    }
                }
                Label {
                    width: parent.width; horizontalAlignment: Text.AlignHCenter
                    color: page.theme.ink; font.pixelSize: page.theme.fontTitle; font.weight: Font.Bold
                    text: "Покладіть аркуш на скло сканера"
                }
                Label {
                    width: parent.width; horizontalAlignment: Text.AlignHCenter
                    text: "Після сканування сторінка одразу з’явиться тут для перевірки."
                }
                ToolKey {
                    anchors.horizontalCenter: parent.horizontalCenter
                    theme: page.theme; variant: "ghost"; label: "Знайти сканер"
                    enabled: page.ready
                    onClicked: { page.scannerIndex = 0; page.controller.discover() }
                }
            }

            Item {
                anchors.fill: parent; anchors.margins: 12
                visible: page.controller.count > 0
                Label {
                    objectName: "scannerPageInfo"
                    width: parent.width - actions.width - 8; height: 44
                    verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight
                    color: page.theme.ink; font.weight: Font.Bold
                    text: page.current ? "Сторінка " + (page.selected + 1) + " з " + page.controller.count
                        + " · " + page.current.dpi + " dpi · " + (page.current.mode === "Color" ? "Колір" : "Сірий") : ""
                }
                Row {
                    id: actions
                    anchors.right: parent.right; spacing: 6
                    ToolKey {
                        objectName: "scannerRotate"
                        theme: page.theme; label: "Повернути"
                        accessibleName: "Повернути сторінку на 90 градусів"
                        enabled: page.ready && !page.controller.unconfirmed
                        onClicked: page.controller.rotatePage(page.selected)
                    }
                    ToolKey {
                        objectName: "scannerPrint"
                        theme: page.theme; label: "Друкувати"
                        enabled: page.ready
                        onClicked: page.controller.printScan()
                    }
                    ToolKey {
                        objectName: "scannerDelete"
                        theme: page.theme; label: "Видалити"; ink: page.theme.danger
                        accessibleName: "Видалити вибрану сторінку"
                        enabled: page.ready && !page.controller.unconfirmed
                        onClicked: page.controller.removePage(page.selected)
                    }
                }
                Rectangle {
                    y: 52; width: parent.width; height: strip.y - y - 10
                    radius: page.theme.radiusPanel; color: page.theme.canvasDeep
                    Image {
                        objectName: "scannerPreview"
                        anchors.fill: parent; anchors.margins: 10
                        source: page.current ? page.current.url : ""
                        sourceSize.width: 1000; sourceSize.height: 1000
                        autoTransform: true
                        fillMode: Image.PreserveAspectFit; asynchronous: true; cache: false
                    }
                }
                Item {
                    id: strip
                    y: parent.height - height; width: parent.width; height: 92
                    ListView {
                        id: thumbs
                        objectName: "scannerThumbs"
                        width: Math.min(contentWidth, parent.width - more.width - last.width - 20)
                        height: parent.height
                        orientation: ListView.Horizontal; spacing: 8; clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        model: page.controller.count
                        currentIndex: page.selected
                        delegate: Rectangle {
                            id: thumb
                            required property int index
                            objectName: "scannerThumb" + index
                            width: 66; height: 92; radius: page.theme.radiusSmall
                            color: page.theme.canvas
                            border.width: 2
                            border.color: index === page.selected ? page.theme.accent : page.theme.border
                            Image {
                                anchors.fill: parent; anchors.margins: 3
                                source: (page.controller.pages[thumb.index] || {}).url || ""
                                sourceSize.width: 120; sourceSize.height: 170
                                autoTransform: true
                                fillMode: Image.PreserveAspectFit; asynchronous: true; cache: false
                            }
                            Rectangle {
                                anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 3
                                width: 20; height: 18; radius: 4
                                color: thumb.index === page.selected ? page.theme.accent : page.theme.surfaceAlt
                                Label {
                                    anchors.centerIn: parent; text: thumb.index + 1
                                    font.pixelSize: page.theme.fontBadge
                                    color: thumb.index === page.selected ? page.theme.accentInk : page.theme.ink
                                }
                            }
                            TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: page.selected = thumb.index }
                            Accessible.role: Accessible.Button
                            Accessible.name: "Сторінка " + (index + 1)
                        }
                    }
                    ToolKey {
                        id: more
                        objectName: "scannerMore"
                        x: thumbs.width + 8; width: 66; height: 92
                        theme: page.theme; label: "+ Ще"; ink: page.theme.accent
                        accessibleName: "Додати сторінку"
                        enabled: page.canScan
                        onClicked: page.scanPage()
                    }
                    ToolKey {
                        id: last
                        anchors.right: parent.right; y: 24; width: 172
                        theme: page.theme; variant: "ghost"; ink: page.theme.inkMuted
                        fontSize: page.theme.fontSecondary
                        label: "Видалити останню"
                        enabled: page.ready && !page.controller.unconfirmed
                        onClicked: page.controller.removeLast()
                    }
                }
            }

            Rectangle {
                objectName: "scannerProgress"
                anchors.fill: parent; radius: stage.radius; z: 2
                visible: page.controller.busy
                color: page.theme.scrim
                MouseArea { anchors.fill: parent }
                Rectangle {
                    anchors.centerIn: parent; width: 360; height: 156
                    radius: page.theme.radiusLarge; color: page.theme.surface
                    border.width: 1; border.color: page.theme.borderStrong
                    Label {
                        x: 16; y: 16; width: parent.width - 32; height: 56
                        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                        color: page.theme.ink; font.pixelSize: page.theme.fontSubtitle; font.weight: Font.Bold
                        text: ({"scan": "Сканування сторінки…", "save": "Збереження…",
                                "discover": "Пошук сканера…", "rotate": "Поворот сторінки…"})[page.controller.activity] || "Виконується…"
                    }
                    ToolKey {
                        objectName: "scannerCancel"
                        anchors.horizontalCenter: parent.horizontalCenter; y: 88; width: 180; height: 52
                        theme: page.theme; label: "Скасувати"
                        onClicked: page.controller.abort()
                    }
                }
            }
        }
        Column {
            id: bottom
            x: page.margin; y: parent.height - height - 16
            width: parent.width - 2 * page.margin; spacing: 8
            Label {
                objectName: "scannerMessage"
                width: parent.width; visible: !!text; maximumLineCount: 2; elide: Text.ElideRight
                text: page.controller.busy ? "" : page.controller.message
            }
            Label {
                width: parent.width; visible: page.dpi === 600
                color: page.theme.warning
                text: "600 dpi потребує більше пам’яті й часу. Скануйте по одній сторінці."
            }
            ToolKey {
                width: parent.width; theme: page.theme; variant: "key"
                visible: page.controller.unconfirmed; enabled: page.ready
                label: "Зберегти в новий файл"
                onClicked: page.controller.saveNew(page.controller.count > 1 ? "PDF" : page.format)
            }
            ToolKey {
                width: parent.width; theme: page.theme; variant: "key"; ink: page.theme.accent
                visible: !!page.controller.result && !page.controller.unsaved; enabled: page.ready
                label: "Відкрити у Файлах"
                onClicked: page.controller.openResult()
            }
            ToolKey {
                objectName: "scannerScan"
                width: parent.width; height: 56; radius: page.theme.radiusPanel
                theme: page.theme; variant: "primary"; label: "Сканувати сторінку"
                visible: page.controller.count === 0
                enabled: page.canScan
                onClicked: page.scanPage()
            }
            Item {
                width: parent.width; height: 56
                visible: page.controller.count > 0
                ToolKey {
                    objectName: "scannerScanMore"
                    width: 244; height: 56; radius: page.theme.radiusPanel
                    theme: page.theme; variant: "key"; label: "Сканувати ще сторінку"
                    enabled: page.canScan
                    onClicked: page.scanPage()
                }
                Rectangle {
                    x: save.x - width - 10; width: 168; height: 56
                    radius: page.theme.radiusPanel; color: page.theme.surface
                    border.width: 1; border.color: page.theme.border
                    Row {
                        x: 6; y: 6; spacing: 4
                        ToolKey {
                            width: 76; theme: page.theme; label: "PDF"
                            variant: page.format === "PDF" || page.controller.count > 1 ? "soft" : "ghost"
                            enabled: page.ready
                            onClicked: page.format = "PDF"
                        }
                        ToolKey {
                            width: 76; theme: page.theme; label: "JPEG"
                            variant: page.format === "JPEG" && page.controller.count === 1 ? "soft" : "ghost"
                            enabled: page.ready && page.controller.count === 1
                            onClicked: page.format = "JPEG"
                        }
                    }
                }
                ToolKey {
                    id: save
                    objectName: "scannerSave"
                    anchors.right: parent.right; width: 188; height: 56; radius: page.theme.radiusPanel
                    theme: page.theme; variant: "primary"
                    label: page.controller.unconfirmed ? "Перевірити" : "Зберегти (" + page.controller.count + ")"
                    enabled: page.ready && page.controller.unsaved
                    onClicked: page.controller.save(page.controller.count > 1 ? "PDF" : page.format)
                }
            }
        }
    }

    Rectangle {
        objectName: "scannerParamsSheet"
        anchors.fill: parent; z: 20
        visible: page.paramsOpen
        color: page.theme.scrim
        MouseArea { anchors.fill: parent; onClicked: page.paramsOpen = false }
        Rectangle {
            x: 0; y: parent.height - height; width: parent.width
            height: params.height + 40
            radius: page.theme.radiusDialog; color: page.theme.surface
            border.width: 1; border.color: page.theme.borderStrong
            MouseArea { anchors.fill: parent }
            Column {
                id: params
                x: page.margin; y: 20; width: parent.width - 2 * x; spacing: 12
                Item {
                    width: parent.width; height: 44
                    Label {
                        height: 44; verticalAlignment: Text.AlignVCenter
                        color: page.theme.ink; font.pixelSize: page.theme.fontTitle; font.weight: Font.Bold
                        text: "Параметри сканування"
                    }
                    ToolKey {
                        anchors.right: parent.right
                        theme: page.theme; label: "×"; fontSize: page.theme.fontTitle
                        accessibleName: "Закрити параметри"
                        onClicked: page.paramsOpen = false
                    }
                }
                Item {
                    width: parent.width; height: 44
                    Label { height: 44; verticalAlignment: Text.AlignVCenter; text: "Сканер у мережі" }
                    ToolKey {
                        anchors.right: parent.right
                        theme: page.theme; variant: "ghost"; label: "Знайти сканер"
                        enabled: page.ready
                        onClicked: { page.scannerIndex = 0; page.controller.discover() }
                    }
                }
                Label { visible: page.controller.scanners.length === 0; text: page.controller.busy ? "Пошук…" : "Canon не знайдено" }
                Repeater {
                    model: page.controller.scanners
                    delegate: ToolKey {
                        required property var modelData
                        required property int index
                        width: params.width; height: 56; theme: page.theme
                        label: modelData.name
                        variant: index === page.scannerIndex ? "soft" : "fn"
                        enabled: page.ready
                        onClicked: page.scannerIndex = index
                    }
                }
                Label { text: "Роздільність" }
                Row {
                    spacing: 8
                    Repeater {
                        model: [150, 300, 600]
                        delegate: ToolKey {
                            required property int modelData
                            width: (params.width - 16) / 3; height: 48; theme: page.theme
                            label: modelData + " dpi"
                            variant: page.dpi === modelData ? "primary" : "fn"
                            enabled: page.ready
                            onClicked: page.dpi = modelData
                        }
                    }
                }
                Label {
                    width: parent.width; visible: page.dpi === 600; color: page.theme.warning
                    text: "600 dpi потребує більше пам’яті й часу. Скануйте по одній сторінці."
                }
                Label { text: "Колірність" }
                Row {
                    spacing: 8
                    ToolKey {
                        width: (params.width - 8) / 2; height: 48; theme: page.theme; label: "Кольоровий"
                        variant: page.mode === "Color" ? "primary" : "fn"; enabled: page.ready
                        onClicked: page.mode = "Color"
                    }
                    ToolKey {
                        width: (params.width - 8) / 2; height: 48; theme: page.theme; label: "Сірий"
                        variant: page.mode === "Gray" ? "primary" : "fn"; enabled: page.ready
                        onClicked: page.mode = "Gray"
                    }
                }
                ToolKey {
                    width: parent.width; height: 52; theme: page.theme; variant: "primary"; label: "Готово"
                    onClicked: page.paramsOpen = false
                }
            }
        }
    }

    Rectangle {
        objectName: "scanCloseDialog"
        anchors.fill: parent; z: 30
        visible: page.controller.closePending
        color: page.theme.scrim
        MouseArea { anchors.fill: parent }
        Rectangle {
            anchors.centerIn: parent
            width: Math.min(parent.width - 2 * page.margin, 560)
            height: choices.height + 2 * page.margin
            radius: page.theme.radiusDialog; color: page.theme.surface
            border.width: 1; border.color: page.theme.borderStrong
            Column {
                id: choices
                x: page.margin; y: page.margin; width: parent.width - 2 * x; spacing: 10
                Label {
                    width: parent.width
                    color: page.theme.ink; font.pixelSize: page.theme.fontTitle; font.weight: Font.Bold
                    text: page.controller.busy ? "Дочекайтеся завершення операції" : page.controller.unconfirmed ? "Збереження не підтверджено. Сторінки залишено." : "Є незбережені сторінки"
                }
                ToolKey {
                    width: parent.width; height: 52; theme: page.theme; variant: "primary"
                    label: page.controller.unconfirmed ? "Перевірити збереження" : "Зберегти"
                    enabled: !page.controller.busy && page.controller.unsaved
                    onClicked: page.controller.saveAndClose(page.controller.count > 1 ? "PDF" : page.format)
                }
                ToolKey {
                    width: parent.width; height: 52; theme: page.theme
                    visible: page.controller.unconfirmed; enabled: !page.controller.busy
                    label: "Зберегти в новий файл"
                    onClicked: page.controller.saveNew(page.controller.count > 1 ? "PDF" : page.format)
                }
                ToolKey {
                    width: parent.width; height: 52; theme: page.theme; ink: page.theme.danger
                    label: "Відкинути"; enabled: !page.controller.busy
                    onClicked: page.controller.discardAndClose()
                }
                ToolKey {
                    width: parent.width; height: 52; theme: page.theme
                    label: "Повернутися"
                    onClicked: page.controller.returnToScan()
                }
                Label {
                    width: parent.width; visible: !!text; maximumLineCount: 2; elide: Text.ElideRight
                    text: page.controller.message
                }
            }
        }
    }
}
