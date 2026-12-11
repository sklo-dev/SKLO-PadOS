// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: page
    objectName: "filesProgram"
    required property var theme
    required property string typeface
    required property var controller
    signal backRequested()
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    property bool gridMode: false
    property string dialog: ""
    property bool choosing: false
    property string menuName: ""
    property point menuPoint: Qt.point(0, 0)
    readonly property bool naming: dialog === "mkdir" || dialog === "rename"
    readonly property bool ready: !!controller && !controller.busy
    readonly property int count: controller ? controller.selected.length : 0
    readonly property bool hasSelection: count > 0
    readonly property var crumbs: controller ? controller.crumbs : []
    readonly property string folderName: crumbs.length ? crumbs[crumbs.length - 1].name : "Домівка"
    readonly property bool viewingDocument: !!controller && controller.preview !== ""
    onCountChanged: if (count !== 1) menuName = ""
    onReadyChanged: if (!ready) menuName = ""
    function prepareScreenshot() {
        if (dialog !== "") closeDialog()
        menuName = ""
        endSelection()
    }
    function closeDialog() {
        nameHold.dismiss()
        keyboardHideRequested()
        dialog = ""
    }
    function submitDialog() {
        if (!ready) return
        const mode = dialog
        closeDialog()
        const value = nameField.text
        choosing = false
        if (mode === "trash") controller.trash()
        else if (mode === "mkdir") controller.mkdir(value)
        else if (mode === "rename") controller.rename(value)
    }
    function endSelection() {
        choosing = false
        controller.clearSelection()
    }
    function back() {
        if (nameHold.opened) { nameHold.dismiss(); return true }
        if (menuName !== "") { menuName = ""; return true }
        if (dialog !== "") { closeDialog(); return true }
        if (controller && controller.back()) return true
        if (choosing) { choosing = false; return true }
        return false
    }
    function action(name) {
        if (choosing || hasSelection) controller.select(name)
        else controller.open(name)
    }
    function hold(name, point) {
        const single = !hasSelection || (count === 1 && controller.selected.includes(name))
        choosing = true
        if (!controller.selected.includes(name)) controller.select(name)
        if (single && count === 1 && controller.selected[0] === name) {
            menuPoint = point || Qt.point(width/2, height/2)
            menuName = name
        }
    }
    function artwork(kind) {
        if (kind === "folder") return "tile-folder.svg"
        if (["text","image","media","pdf","link"].includes(kind)) return "file-"+kind+".svg"
        return "file-generic.svg"
    }
    function beginDialog(kind) {
        dialog = kind
        if (kind === "rename" && hasSelection) nameField.text = controller.selected[0]
        else nameField.text = ""
    }
    SettingButton {
        objectName: "filesBack"
        y: 0; width: Math.min(page.width, implicitWidth)
        theme: page.theme; typeface: page.typeface; elide: Text.ElideRight
        label: page.viewingDocument ? "‹ " + page.folderName : "‹ Назад"
        enabled: page.dialog === ""
        onClicked: page.backRequested()
    }
    SettingText {
        objectName: "filesTitle"
        y: 52; width: parent.width; height: 48
        theme: page.theme; typeface: page.typeface; metric: theme.typeScale.largeTitle
        text: page.viewingDocument ? page.controller.previewName :
              page.crumbs.length === 1 && page.folderName === "Домівка" ? "Файли" : page.folderName
        elide: Text.ElideRight; maximumLineCount: 1
    }
    Item {
        anchors.fill: parent
        visible: !page.viewingDocument
        enabled: page.dialog === "" && !!page.controller
        Row {
            x: 0; y: 144; spacing: 6
            SettingButton { width: 86; height: 48; theme: page.theme; typeface: page.typeface; label: page.gridMode ? "Список" : "Сітка"; enabled: page.ready; onClicked: page.gridMode = !page.gridMode }
            SettingButton { width: 110; height: 48; theme: page.theme; typeface: page.typeface; label: !page.controller || page.controller.sort === "name" ? "Назва ▾" : page.controller.sort === "date" ? "Дата ▾" : "Розмір ▾"; enabled: page.ready; onClicked: page.beginDialog("sort") }
            SettingButton { width: 122; height: 48; theme: page.theme; typeface: page.typeface; label: page.controller && page.controller.hidden ? "Приховати" : "Приховані"; enabled: page.ready; onClicked: page.controller.toggleHidden() }
            SettingButton { width: 122; height: 48; theme: page.theme; typeface: page.typeface; label: page.choosing ? "Готово" : "Вибрати"; enabled: page.ready; onClicked: { page.choosing = !page.choosing; if (!page.choosing) page.controller.clearSelection() } }
            SettingButton { width: 148; height: 48; theme: page.theme; typeface: page.typeface; label: page.controller && page.controller.busy ? "Скасувати" : "Оновити"; onClicked: { if (page.controller.busy) page.controller.cancel(); else page.controller.refresh() } }
        }
        Flickable {
            id: trail
            x: 0; y: 100; width: page.width; height: 44
            contentWidth: crumbsRow.width; contentHeight: height
            clip: true; boundsBehavior: Flickable.StopAtBounds
            Row {
                id: crumbsRow; height: 44
                Repeater {
                    model: page.crumbs.slice(0, -1)
                    SettingButton {
                        required property var modelData
                        theme: page.theme; typeface: page.typeface; label: modelData.name + " ›"
                        metric: page.theme.typeScale.footnote
                        width: Math.min(250, implicitWidth)
                        elide: Text.ElideRight
                        enabled: page.ready; onClicked: { page.endSelection(); page.controller.navigate(modelData.path) }
                    }
                }
                SettingText {
                    objectName: "filesFolderPathEnd"
                    width: Math.min(250, implicitWidth); height: 44
                    theme: page.theme; typeface: page.typeface; role: "muted"; metric: theme.typeScale.footnote
                    text: page.folderName; elide: Text.ElideRight; maximumLineCount: 1
                }
            }
        }
        Rectangle {
            x: 0; y: 200; width: 176; height: page.height - y - 164
            radius: page.theme.cardRadius; color: page.theme.colorFor("card")
            SettingText { x: 12; y: 8; width: parent.width-24; height: 38; theme: page.theme; typeface: page.typeface; text: "Місця"; metric: theme.typeScale.headline }
            ListView {
                x: 8; y: 50; width: parent.width-16; height: parent.height-y-8
                clip: true; spacing: 4; cacheBuffer: 0; reuseItems: true
                model: page.controller ? page.controller.places : []
                delegate: SettingButton {
                    required property var modelData
                    width: ListView.view.width; height: 54; theme: page.theme; typeface: page.typeface
                    label: modelData.name; elide: Text.ElideRight; filled: page.controller.path === modelData.path
                    enabled: page.ready; onClicked: { page.endSelection(); page.controller.navigate(modelData.path) }
                }
            }
        }
        Item {
            id: browser
            x: 188; y: 200; width: page.width-x; height: page.height-y-164
            Loader {
                anchors.fill: parent
                sourceComponent: page.gridMode ? gridComponent : listComponent
            }
            SettingText {
                anchors.centerIn: parent; width: parent.width-20
                theme: page.theme; typeface: page.typeface; role: "muted"
                text: page.controller && page.controller.busy ? "Завантаження…" : "Тека порожня"
                horizontalAlignment: Text.AlignHCenter
                visible: !page.controller || page.controller.rows.length === 0
            }
        }
        Row {
            x: 0; y: page.height-154; spacing: 4
            SettingButton { width: 110; height: 50; theme: page.theme; typeface: page.typeface; label: "Нова тека"; elide: Text.ElideRight; enabled: page.ready && page.controller.writable; onClicked: page.beginDialog("mkdir") }
            SettingButton { width: 110; height: 50; theme: page.theme; typeface: page.typeface; label: "Копіювати"; elide: Text.ElideRight; enabled: page.ready && page.hasSelection; onClicked: { page.controller.stage(false); page.choosing = false } }
            SettingButton { width: 132; height: 50; theme: page.theme; typeface: page.typeface; label: "Перемістити"; elide: Text.ElideRight; enabled: page.ready && page.hasSelection && page.controller.writable; onClicked: { page.controller.stage(true); page.choosing = false } }
            SettingButton { width: 100; height: 50; theme: page.theme; typeface: page.typeface; label: "Вставити"; elide: Text.ElideRight; filled: true; enabled: page.ready && page.controller.canPaste && page.controller.writable; onClicked: page.beginDialog("paste") }
            SettingButton { width: 160; height: 50; theme: page.theme; typeface: page.typeface; label: "Перейменувати"; elide: Text.ElideRight; enabled: page.ready && page.count === 1 && page.controller.writable; onClicked: page.beginDialog("rename") }
            SettingButton { width: 84; height: 50; theme: page.theme; typeface: page.typeface; label: "Кошик"; elide: Text.ElideRight; role: "criticalFill"; enabled: page.ready && page.hasSelection && page.controller.writable; onClicked: page.beginDialog("trash") }
        }
        Row {
            x: 0; y: page.height-100; spacing: 8
            SettingButton { width: 180; height: 48; theme: page.theme; typeface: page.typeface; label: "Поділитися шляхом"; enabled: page.ready && page.hasSelection; onClicked: page.controller.share() }
            SettingText { width: page.width-190; height: 48; theme: page.theme; typeface: page.typeface; role: "muted"; text: !page.controller ? "" : page.controller.busy ? "Виконується… "+page.controller.progress : page.controller.status || (page.count ? "Вибрано: "+page.count : "Елементів: "+page.controller.rows.length); maximumLineCount: 2; elide: Text.ElideRight }
        }
        SettingText {
            x: 0; y: page.height-48; width: page.width; height: 48
            theme: page.theme; typeface: page.typeface; role: "criticalFill"
            text: page.controller ? page.controller.error : ""; maximumLineCount: 2; elide: Text.ElideRight
        }
    }
    Component {
        id: listComponent
        ListView {
            objectName: "filesList"; clip: true; spacing: 4; cacheBuffer: 0; reuseItems: true
            model: page.controller ? page.controller.rows : []
            delegate: fileDelegate
        }
    }
    Component {
        id: gridComponent
        GridView {
            objectName: "filesGrid"; clip: true; cellWidth: 132; cellHeight: 128; cacheBuffer: 0; reuseItems: true
            model: page.controller ? page.controller.rows : []
            delegate: fileDelegate
        }
    }
    Component {
        id: fileDelegate
        Rectangle {
            id: entry
            required property var modelData
            objectName: "fileRow"
            width: page.gridMode ? 126 : browser.width
            height: page.gridMode ? 122 : 66
            radius: 12
            readonly property bool selected: !!page.controller && page.controller.selected.includes(modelData.name)
            color: selected ? page.theme.colorFor("accentSoft") : page.theme.colorFor("card")
            Image {
                x: page.gridMode ? 37 : 8; y: page.gridMode ? 5 : 8
                width: page.gridMode ? 52 : 50; height: width
                source: "../icons/"+page.artwork(entry.modelData.kind)
                sourceSize: Qt.size(104,104); fillMode: Image.PreserveAspectFit
                cache: true; asynchronous: true
                visible: thumbImage.status !== Image.Ready || Math.max(thumbImage.implicitWidth, thumbImage.implicitHeight) <= 1
            }
            Image {
                id: thumbImage
                x: page.gridMode ? 37 : 8; y: page.gridMode ? 5 : 8
                width: page.gridMode ? 52 : 50; height: width
                source: entry.visible && entry.modelData.thumb ? entry.modelData.thumb : ""
                sourceSize: Qt.size(104,104); fillMode: Image.PreserveAspectFit
                cache: false; asynchronous: true; smooth: true
            }
            SettingText {
                x: page.gridMode ? 4 : 68; y: page.gridMode ? 60 : 4
                width: parent.width-x-(page.gridMode ? 4 : 42); height: page.gridMode ? 56 : 30
                theme: page.theme; typeface: page.typeface; text: entry.modelData.name
                horizontalAlignment: page.gridMode ? Text.AlignHCenter : Text.AlignLeft
                maximumLineCount: page.gridMode ? 2 : 1; elide: Text.ElideRight
                wrapMode: page.gridMode ? Text.Wrap : Text.NoWrap
            }
            SettingText {
                x: 68; y: 34; width: parent.width-110; height: 26
                theme: page.theme; typeface: page.typeface; role: "muted"; metric: theme.typeScale.footnote
                text: entry.modelData.kind === "staging" ? "Можливий залишок копіювання" :
                      entry.modelData.date+(entry.modelData.size ? " · "+entry.modelData.size+" Б" : "")
                visible: !page.gridMode; elide: Text.ElideRight; wrapMode: Text.NoWrap
            }
            SettingText {
                x: parent.width-36; y: 4; width: 32; height: 32
                theme: page.theme; typeface: page.typeface; role: "accent"
                visible: page.choosing || page.hasSelection; text: entry.selected ? "✓" : "○"
                horizontalAlignment: Text.AlignHCenter
            }
            TapHandler {
                id: tap
                enabled: page.ready; gesturePolicy: TapHandler.DragThreshold; longPressThreshold: 0.5
                property bool held: false
                onPressedChanged: if (pressed) held = false
                onLongPressed: { held = true; page.hold(entry.modelData.name, entry.mapToItem(page, entry.width/2, entry.height/2)) }
                onTapped: if (!held) page.action(entry.modelData.name)
            }
            Accessible.role: Accessible.Button; Accessible.name: modelData.name
        }
    }
    // Only one preview survives. Read-only text; image decoded in worker.
    Item {
        id: previewPanel
        anchors.fill: parent
        visible: page.viewingDocument
        readonly property bool isImage: page.viewingDocument && page.controller.preview === "image"
        SettingText {
            objectName: "filesDocumentDetails"
            y: 100; width: parent.width; height: 34
            theme: page.theme; typeface: page.typeface; role: "muted"; metric: theme.typeScale.footnote
            text: page.viewingDocument ? (previewPanel.isImage ? "Зображення" : "Текст") + " · " +
                                         page.controller.previewSize + " Б" : ""
        }
        Rectangle {
            objectName: "filesDocumentSheet"
            x: 0; y: 148; width: parent.width
            height: parent.height - y - (previewPanel.isImage ? 60 : 0)
            radius: 12; color: page.theme.colorFor("overlay")
            border.color: page.theme.colorFor("line"); border.width: 1
            Loader {
                anchors.fill: parent; anchors.margins: 28
                active: previewPanel.visible
                sourceComponent: previewPanel.isImage ? photoComponent : textComponent
            }
        }
        Row {
            x: 0; y: parent.height-58; spacing: 10
            visible: previewPanel.isImage
            SettingButton { width: 160; height: 48; theme: page.theme; typeface: page.typeface; label: "‹ Попереднє"; enabled: page.ready; onClicked: page.controller.stepImage(-1) }
            SettingButton { width: 160; height: 48; theme: page.theme; typeface: page.typeface; label: "Наступне ›"; enabled: page.ready; onClicked: page.controller.stepImage(1) }
            SettingButton { width: 200; height: 48; theme: page.theme; typeface: page.typeface; label: "Копіювати шлях"; enabled: page.ready; onClicked: page.controller.share() }
            SettingText { width: 160; height: 48; theme: page.theme; typeface: page.typeface; role: "muted"; text: page.controller ? page.controller.error || page.controller.status || (page.controller.busy ? "Завантаження…" : "Масштаб — двома пальцями") : ""; maximumLineCount: 2 }
        }
    }
    Component {
        id: textComponent
        Flickable {
            id: textScroll
            clip: true; contentWidth: width; contentHeight: Math.max(height, document.implicitHeight)
            TextEdit {
                id: document; width: textScroll.width; height: textScroll.contentHeight
                color: page.theme.colorFor("primary"); font.family: page.typeface; font.pixelSize: 20
                readOnly: true; textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap
                text: page.controller ? page.controller.previewText : ""
            }
        }
    }
    Component {
        id: photoComponent
        Item {
            clip: true
            Image {
                id: photo; x: 0; y: 0; width: parent.width; height: parent.height
                source: page.controller ? page.controller.previewSource : ""
                fillMode: Image.PreserveAspectFit; cache: false; asynchronous: false; smooth: true
                onSourceChanged: { scale = 1; x = (parent.width-width)/2; y = (parent.height-height)/2 }
                PinchHandler { target: photo; scaleAxis.minimum: 1; scaleAxis.maximum: 4; rotationAxis.enabled: false }
                DragHandler {
                    target: photo.scale > 1.01 ? photo : null
                    property real dx: 0
                    onActiveChanged: {
                        if (active) dx = 0
                        else if (photo.scale <= 1.01 && Math.abs(dx)>100) page.controller.stepImage(dx<0 ? 1 : -1)
                    }
                    onActiveTranslationChanged: if (active) dx = activeTranslation.x
                }
            }
        }
    }
    Loader {
        anchors.fill: parent; z: 2
        active: page.menuName !== "" && page.ready && page.count === 1 && page.controller.selected[0] === page.menuName
        sourceComponent: DockContextMenu {
            objectName: "fileContextMenu"
            theme: page.theme; typeface: page.typeface
            title: page.menuName
            anchorX: page.menuPoint.x
            bottomLimit: Math.min(height - 8, Math.max(410, page.menuPoint.y + 360))
            rows: [
                {action:"open",label:"Відкрити",enabled:true,conId:""},
                {action:"copy",label:"Копіювати",enabled:true,conId:""},
                {action:"move",label:"Перемістити",enabled:page.controller.writable,conId:""},
                {action:"rename",label:"Перейменувати",enabled:page.controller.writable,conId:""},
                {action:"share",label:"Поділитися шляхом",enabled:true,conId:""},
                {action:"trash",label:"До кошика",enabled:page.controller.writable,conId:""}
            ]
            onDismissed: page.menuName = ""
            onChosen: function(action, conId) {
                const name = page.menuName
                page.menuName = ""
                if (!page.ready || page.count !== 1 || page.controller.selected[0] !== name) return
                if (action === "open") { page.endSelection(); page.controller.open(name) }
                else if (action === "copy" || action === "move") { page.controller.stage(action === "move"); page.choosing = false }
                else if (action === "rename" || action === "trash") page.beginDialog(action)
                else if (action === "share") page.controller.share()
            }
        }
    }
    Rectangle {
        anchors.fill: parent; z: 3; color: "#77000000"; visible: page.dialog !== ""
        TapHandler { onTapped: {} }
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            y: page.naming ? 147 : (parent.height-height)/2
            width: 640; height: page.naming ? 220 : 330; radius: page.theme.cardRadius
            color: page.theme.colorFor("card")
            SettingText {
                x: 20; y: 16; width: parent.width-40; height: 54; theme: page.theme; typeface: page.typeface; metric: theme.typeScale.title2
                text: page.dialog === "trash" ? "Перемістити до кошика?" : page.dialog === "paste" ? "Конфлікт назв" : page.dialog === "sort" ? "Сортувати за" : page.dialog === "mkdir" ? "Нова тека" : "Перейменувати"
            }
            Rectangle {
                x: 20; y: 84; width: parent.width-40; height: 58; radius: 12
                color: page.theme.colorFor("backdrop")
                visible: page.naming
                TextInput {
                    id: nameField; property string keyboardPurpose: "text"; property string keyboardEnter: "Готово"; objectName: "filesNameField"; anchors.fill: parent; padding: 12
                    color: page.theme.colorFor("primary"); font.family: page.typeface; font.pixelSize: 20
                    clip: true; maximumLength: 255; selectByMouse: true; activeFocusOnTab: false
                    onAccepted: page.submitDialog()
                    TextHold { id: nameHold; field: nameField; host: page; theme: page.theme; typeface: page.typeface; onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { page.keyboardRequested(field,purpose,enterLabel,terminalTarget) } }
                }
            }
            SettingText {
                x: 20; y: 78; width: parent.width-40; height: 100; theme: page.theme; typeface: page.typeface
                text: page.dialog === "trash" ? "Вибрано: "+page.count+". Відновити можна в запасному файловому менеджері." : "Для всіх конфліктів цієї операції. При заміні звичайного файла попередня версія йде до кошика. Теки не замінюються."
                visible: page.dialog === "trash" || page.dialog === "paste"
            }
            Row {
                x: 20; y: 188; spacing: 8
                visible: page.dialog === "paste" || page.dialog === "sort"
                Repeater {
                    model: page.dialog === "sort" ? [{key:"name",label:"Назва"},{key:"date",label:"Дата"},{key:"size",label:"Розмір"}] : [{key:"skip",label:"Пропустити"},{key:"both",label:"Обидва"},{key:"replace",label:"Замінити"}]
                    SettingButton {
                        required property var modelData
                        theme: page.theme; typeface: page.typeface; label: modelData.label; width: 194; height: 52
                        onClicked: { let mode = page.dialog; page.closeDialog(); if (mode === "sort") page.controller.setSort(modelData.key); else { page.choosing = false; page.controller.paste(modelData.key) } }
                    }
                }
            }
            Row {
                x: 20; y: parent.height-height-16; spacing: 12
                SettingButton { width: 280; height: 48; theme: page.theme; typeface: page.typeface; label: "Скасувати"; onClicked: page.closeDialog() }
                SettingButton {
                    width: 300; height: 48; theme: page.theme; typeface: page.typeface; filled: true
                    label: page.dialog === "trash" ? "До кошика" : "Готово"; visible: page.dialog !== "paste" && page.dialog !== "sort"
                    onClicked: page.submitDialog()
                }
            }
        }
    }
}
