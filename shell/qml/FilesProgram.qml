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
    property string restoreMode: ""
    property int emptyCount: 0
    property int emptyRevision: 0
    property var fileInfo: ({})
    property string moveTarget: ""
    property string sentQuery: ""
    property point menuPoint: Qt.point(0, 0)
    readonly property bool inTrash: !!controller && controller.inTrash
    readonly property bool ready: !!controller && !controller.busy
    readonly property int count: controller ? controller.selected.length : 0
    readonly property bool hasSelection: count > 0
    readonly property var crumbs: controller ? controller.crumbs : []
    readonly property string folderName: crumbs.length ? crumbs[crumbs.length - 1].name : "Домівка"
    readonly property bool viewingDocument: !!controller && controller.preview !== ""
    readonly property var rows: controller ? controller.rows : []
    readonly property var selectedRows: controller ? rows.filter(row => controller.selected.includes(row.name)) : []
    readonly property var singleRow: count === 1 && selectedRows.length === 1 ? selectedRows[0] : null
    readonly property bool canRestore: inTrash && selectedRows.some(row => !!row.restorable)
    readonly property bool naming: dialog === "mkdir" || dialog === "rename"
    readonly property string activePlace: {
        if (!controller) return ""
        let best = ""
        for (const place of controller.places)
            if ((controller.path === place.path || controller.path.startsWith(place.path + "/"))
                    && place.path.length > best.length) best = place.path
        return best
    }
    Connections {
        target: page.controller
        function onRestorePlanChanged() {
            if (page.controller.restorePlan.origin) {
                page.restoreMode=page.controller.restorePlan.missing?"":"original"
                restorePath.text=""
                page.dialog="restore"
            }
        }
        function onRowsChanged() {
            if (!searchDelay.running && page.controller.query !== page.sentQuery) page.showQuery()
        }
        function onCrumbsChanged() {
            searchDelay.stop()
            page.showQuery()
            page.choosing=false
            if (page.dialog !== "") page.closeDialog()
        }
    }
    onCountChanged: if (count !== 1) menuName = ""
    onReadyChanged: if (!ready) menuName = ""

    function showQuery() {
        sentQuery = controller.query
        searchField.text = controller.query
    }
    function applySearch() {
        searchDelay.stop()
        if (!controller) return
        if (controller.busy) { searchDelay.restart(); return }
        sentQuery = searchField.text
        controller.setQuery(searchField.text)
    }
    function clearSearch() {
        keyboardHideRequested()
        searchField.text = ""
        applySearch()
    }
    function sizeText(value) {
        const n = Number(value)
        if (n < 1024) return n + " Б"
        if (n < 1048576) return (n / 1024).toFixed(1).replace(".", ",") + " КБ"
        if (n < 1073741824) return (n / 1048576).toFixed(1).replace(".", ",") + " МБ"
        return (n / 1073741824).toFixed(1).replace(".", ",") + " ГБ"
    }
    function itemsText(n) {
        if (n === undefined) return "Тека"
        return n === 0 ? "Порожня" : "Елементів: " + (n >= 1000 ? "999+" : n)
    }
    function metaText(row) {
        if (row.kind === "staging") return "Можливий залишок копіювання"
        if (inTrash) return "Видалено: " + row.date
        if (row.kind === "folder") return row.date + " · " + itemsText(row.items)
        return row.date + " · " + (row.size ? sizeText(row.size) : row.kind === "link" ? "посилання" : "спеціальний")
    }
    function placeIcon(place) {
        if (place.path === "trash:") return "trash"
        const names = {"Домівка": "home", "Документи": "document", "Завантаження": "download",
                       "Зображення": "image", "Відео": "video", "Музика": "music", "Знімки екрана": "camera"}
        return names[place.name] || "drive"
    }
    function prepareScreenshot() {
        if (dialog !== "") closeDialog()
        menuName = ""
        endSelection()
    }
    function closeDialog() {
        nameHold.dismiss()
        restoreHold.dismiss()
        keyboardHideRequested()
        if (dialog==="restore") controller.clearRestorePlan()
        dialog = ""
    }
    function submitDialog() {
        if (!ready) return
        const mode = dialog
        closeDialog()
        const value = nameField.text
        choosing = false
        if (mode === "trash") controller.trash()
        else if (mode === "deleteTrash") controller.deleteTrash()
        else if (mode === "emptyTrash") controller.emptyTrash(emptyCount,emptyRevision)
        else if (mode === "mkdir") controller.mkdir(value)
        else if (mode === "rename") controller.rename(value)
    }
    function choosePolicy(policy) {
        const mode = dialog
        closeDialog()
        choosing = false
        if (mode === "paste") controller.paste(policy)
        else if (mode === "movePolicy") controller.moveTo(moveTarget, policy)
        else if (mode === "restoreMany") controller.restoreMany(policy)
    }
    function endSelection() {
        choosing = false
        controller.clearSelection()
    }
    // По черзі: діалог, меню, вибір, пошук, рівень теки. false — вийти з програми.
    function back() {
        if (nameHold.opened) { nameHold.dismiss(); return true }
        if (restoreHold.opened) { restoreHold.dismiss(); return true }
        if (searchHold.opened) { searchHold.dismiss(); return true }
        if (menuName !== "") { menuName = ""; return true }
        if (dialog !== "") { closeDialog(); return true }
        if (!controller) return false
        if (viewingDocument || controller.busy) return controller.back()
        if (choosing || hasSelection) { endSelection(); return true }
        if (searchField.text !== "" || controller.query !== "") { clearSearch(); return true }
        return controller.back()
    }
    function activate(name) {
        if (inTrash || choosing || hasSelection) { controller.select(name); return }
        const row = rows.find(r => r.name === name)
        if (!row) return
        if (row.kind === "folder" || row.kind === "staging") controller.open(name)
        else openDialog(name)
    }
    function openDialog(name) {
        const info = controller.describe(name)
        if (!info.name) return
        fileInfo = info
        dialog = "open"
    }
    function toggle(name) {
        choosing = true
        controller.select(name)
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
    function beginDialog(kind) {
        if (kind==="emptyTrash") { emptyCount=controller.trashCount; emptyRevision=controller.trashRevision }
        if (kind==="move") { moveTarget=""; controller.requestFolders() }
        dialog = kind
        if (kind === "rename" && hasSelection) nameField.text = controller.selected[0]
        else nameField.text = ""
    }
    function stage(move) {
        controller.stage(move)
        choosing = false
    }
    function moveAllowed(path) {
        if (!controller || path === controller.path) return false
        return !selectedRows.some(row => row.kind === "folder" &&
            (path === controller.path + "/" + row.name || path.startsWith(controller.path + "/" + row.name + "/")))
    }

    Item {
        id: content
        x: 24; width: page.width - 48; height: page.height - 16
        visible: !page.viewingDocument
        enabled: page.dialog === "" && !!page.controller
        TnText {
            objectName: "filesTitle"
            y: 16; width: headerActions.x - 12; height: 34
            theme: page.theme; size: 26; weight: Font.Bold
            text: page.crumbs.length === 1 && page.folderName === "Домівка" ? "Файли" : page.folderName
        }
        Flickable {
            y: 52; width: headerActions.x - 12; height: 44
            contentWidth: crumbsRow.width; contentHeight: height
            clip: true; boundsBehavior: Flickable.StopAtBounds
            onContentWidthChanged: contentX = Math.max(0, contentWidth - width)
            Row {
                id: crumbsRow; height: 44; spacing: 2
                Repeater {
                    model: page.crumbs.slice(0, -1)
                    Item {
                        id: crumb
                        objectName: "filesCrumb"
                        required property var modelData
                        readonly property string label: modelData.name
                        width: Math.max(page.theme.touchTarget, crumbName.width + 18); height: 44
                        enabled: page.ready
                        TnText {
                            id: crumbName
                            width: Math.min(212, implicitWidth); height: 44
                            theme: page.theme; size: 14; weight: Font.DemiBold; color: page.theme.accent; text: crumb.label
                        }
                        TnText { x: crumbName.width + 6; height: 44; theme: page.theme; size: 14; color: page.theme.inkSubtle; text: "›" }
                        TapHandler { onTapped: { page.endSelection(); page.controller.navigate(crumb.modelData.path) } }
                        Accessible.role: Accessible.Button; Accessible.name: label
                    }
                }
                TnText {
                    objectName: "filesFolderPathEnd"
                    width: Math.min(250, implicitWidth); height: 44
                    theme: page.theme; size: 14; color: page.theme.inkMuted
                    text: page.folderName
                }
            }
        }
        Row {
            id: headerActions
            anchors.right: parent.right; y: 24; spacing: 8
            TnButton {
                objectName: "filesNewFolder"
                visible: !page.inTrash
                theme: page.theme; kind: "primary"; icon: "plus"; label: "Нова тека"
                enabled: page.ready && page.controller.writable
                onClicked: page.beginDialog("mkdir")
            }
            TnButton {
                objectName: "filesEmptyTrash"
                visible: page.inTrash
                theme: page.theme; kind: "dangerSoft"; icon: "trash"; label: "Очистити кошик"
                enabled: page.ready && page.controller.canEmptyTrash
                onClicked: page.beginDialog("emptyTrash")
            }
            TnButton {
                objectName: "filesRefresh"
                width: 44; theme: page.theme
                icon: page.controller && page.controller.busy ? "close" : "reset"
                accessibleName: page.controller && page.controller.busy ? "Скасувати" : "Оновити"
                onClicked: { if (page.controller.busy) page.controller.cancel(); else page.controller.refresh() }
            }
        }
        Rectangle {
            id: viewSwitch
            y: 104; width: viewButtons.width + 8; height: 52
            radius: page.theme.radiusPanel; color: page.theme.surfaceAlt
            border.width: 1; border.color: page.theme.border
            Row {
                id: viewButtons
                x: 4; y: 4; spacing: 4
                TnButton {
                    objectName: "filesListMode"
                    theme: page.theme; label: "Список"; width: 88
                    kind: !page.gridMode || page.inTrash ? "primary" : "plain"
                    enabled: page.ready
                    onClicked: page.gridMode = false
                }
                TnButton {
                    objectName: "filesGridMode"
                    theme: page.theme; label: "Сітка"; width: 80
                    kind: page.gridMode && !page.inTrash ? "primary" : "plain"
                    enabled: page.ready && !page.inTrash
                    onClicked: page.gridMode = true
                }
            }
        }
        Row {
            x: viewSwitch.width + 8; y: 108; spacing: 8
            TnButton {
                objectName: "filesSort"
                width: 116; theme: page.theme
                label: !page.controller || page.controller.sort === "name" ? "Назва" : page.controller.sort === "date" ? "Дата" : "Розмір"
                suffix: page.controller && page.controller.reverse ? "↑" : "↓"
                accessibleName: "Сортування: " + label + (page.controller && page.controller.reverse ? ", обернене" : "")
                enabled: page.ready; onClicked: page.controller.cycleSort()
            }
            TnButton {
                objectName: "filesHidden"
                theme: page.theme; label: "Приховані"
                kind: page.controller && page.controller.hidden ? "soft" : "surface"
                suffix: page.controller && page.controller.hidden ? "✓" : ""
                enabled: page.ready && !page.inTrash; onClicked: page.controller.toggleHidden()
            }
        }
        TnButton {
            objectName: "filesSelectMode"
            anchors.right: parent.right; y: 108; theme: page.theme
            kind: page.choosing || page.hasSelection ? "soft" : "surface"
            label: page.hasSelection ? "Обрано: " + page.count : page.choosing ? "Готово" : "Вибрати"
            enabled: page.ready
            onClicked: { if (page.choosing || page.hasSelection) page.endSelection(); else page.choosing = true }
        }
        Rectangle {
            y: 168; width: parent.width - counter.width - 12; height: 48; radius: page.theme.radiusPanel
            color: page.theme.surface; border.width: 1
            border.color: searchField.activeFocus ? page.theme.accent : page.theme.border
            TnIcon { x: 14; anchors.verticalCenter: parent.verticalCenter; width: 18; name: "search"; ink: page.theme.inkMuted }
            TextInput {
                id: searchField; objectName: "filesSearch"
                property string keyboardPurpose: "search"
                property string keyboardEnter: "Шукати"
                anchors.fill: parent; leftPadding: 42; rightPadding: text ? 44 : 12
                verticalAlignment: TextInput.AlignVCenter
                clip: true; maximumLength: 256; selectByMouse: true; activeFocusOnTab: false
                color: page.theme.ink; selectionColor: page.theme.accent; selectedTextColor: page.theme.accentInk
                font.family: page.theme.fontFamily; font.pixelSize: 16
                onTextChanged: if (text !== page.sentQuery) searchDelay.restart()
                onAccepted: { page.keyboardHideRequested(); page.applySearch() }
                TextHold { id: searchHold; field: searchField; host: page; theme: page.theme; typeface: page.theme.fontFamily
                    onKeyboardRequested: function(f,p,e,t) { page.keyboardRequested(f,p,e,t) } }
                TnText {
                    anchors.fill: parent; anchors.leftMargin: 42; theme: page.theme; color: page.theme.inkSubtle; size: 15
                    text: "Пошук у цій теці"; visible: !searchField.text && !searchField.activeFocus
                }
            }
            TnButton {
                objectName: "filesSearchClear"
                anchors.right: parent.right; y: 2; width: 44; theme: page.theme; kind: "plain"; icon: "close"
                accessibleName: "Очистити пошук"; visible: !!searchField.text
                onClicked: page.clearSearch()
            }
            Timer { id: searchDelay; interval: 300; onTriggered: page.applySearch() }
        }
        TnText {
            id: counter
            objectName: "filesListingCount"
            anchors.right: parent.right; y: 168; height: 48
            theme: page.theme; mono: true; size: 14; color: page.theme.inkMuted
            text: !page.controller ? "" : page.controller.total > page.rows.length ?
                  "Показано " + page.rows.length + " з " + page.controller.total : "Елементів: " + page.controller.total
        }
        Item {
            id: workspace
            y: 228; width: parent.width; height: Math.max(0, bottom.y - y - (bottom.height ? 10 : 0))
            Rectangle {
                id: rail
                width: 180; height: parent.height
                radius: page.theme.radiusLarge; color: page.theme.surface
                border.width: 1; border.color: page.theme.border
                clip: true
                TnText { x: 18; y: 8; height: 28; theme: page.theme; size: 13; weight: Font.DemiBold; color: page.theme.inkMuted; text: "Місця" }
                ListView {
                    objectName: "filesPlaces"
                    x: 8; y: 40; width: parent.width - 16; height: Math.max(0, parent.height - 48)
                    clip: true; spacing: 4; boundsBehavior: Flickable.StopAtBounds
                    model: page.controller ? page.controller.places : []
                    delegate: Rectangle {
                        id: place
                        objectName: "filesPlace"
                        required property var modelData
                        readonly property bool current: page.activePlace === modelData.path
                        width: ListView.view.width; height: 48; radius: page.theme.radiusControl
                        color: current || placeTap.pressed ? page.theme.accentSoft : "transparent"
                        FilesGlyph {
                            x: 10; anchors.verticalCenter: parent.verticalCenter; width: 18
                            name: page.placeIcon(place.modelData)
                            ink: place.current ? page.theme.accent : page.theme.ink
                        }
                        TnText {
                            x: 36; width: parent.width - x - (badge.visible ? badge.width + 12 : 4); height: parent.height
                            theme: page.theme; size: 14; weight: place.current ? Font.Bold : Font.Medium
                            color: place.current ? page.theme.accent : page.theme.ink
                            text: place.modelData.name
                        }
                        TnText {
                            id: badge
                            anchors.right: parent.right; anchors.rightMargin: 8; height: parent.height
                            theme: page.theme; mono: true; size: 12
                            color: place.current ? page.theme.accent : page.theme.inkMuted
                            visible: place.modelData.path === "trash:" && !!page.controller && page.controller.trashBadge > 0
                            text: page.controller ? page.controller.trashBadge : ""
                        }
                        TapHandler {
                            id: placeTap; enabled: page.ready
                            onTapped: { page.endSelection(); page.controller.navigate(place.modelData.path) }
                        }
                        Accessible.role: Accessible.Button; Accessible.name: modelData.name
                    }
                }
            }
            Item {
                x: rail.width + 12; width: parent.width - x; height: parent.height
                Loader {
                    anchors.fill: parent
                    sourceComponent: page.gridMode && !page.inTrash ? gridComponent : listComponent
                }
                Rectangle {
                    anchors.fill: parent; radius: page.theme.radiusLarge; color: page.theme.surface
                    border.width: 1; border.color: page.theme.border
                    visible: page.rows.length === 0
                    clip: true
                    Column {
                        anchors.centerIn: parent; width: parent.width - 40; spacing: 10
                        FilesGlyph { anchors.horizontalCenter: parent.horizontalCenter; width: 44; name: page.inTrash ? "trash" : "folder"; ink: page.theme.inkSubtle }
                        TnText {
                            width: parent.width; theme: page.theme; size: 18; weight: Font.Bold; horizontalAlignment: Text.AlignHCenter
                            text: page.controller && page.controller.busy ? "Завантаження…" : page.controller && page.controller.query ? "Нічого не знайдено" : page.inTrash ? "Кошик порожній" : "У цій теці порожньо"
                        }
                        TnText {
                            width: parent.width; height: implicitHeight; theme: page.theme; size: 14; color: page.theme.inkMuted
                            horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; maximumLineCount: 3
                            visible: !!page.controller && !page.controller.busy
                            text: !page.controller ? "" : page.controller.query ? "Спробуйте інший запит або очистіть пошук." :
                                  page.inTrash ? "Видалене зберігається тут до остаточного видалення." : "Створіть теку або вставте сюди скопійоване."
                        }
                    }
                }
            }
        }
        // Нижні смуги складаються стовпцем і не перекривають одна одну.
        Column {
            id: bottom
            width: parent.width; y: parent.height - height; spacing: 8
            TnText {
                objectName: "filesStatus"
                width: parent.width; height: 36
                theme: page.theme; size: 14; wrapMode: Text.Wrap; maximumLineCount: 2
                color: page.controller && page.controller.error ? page.theme.danger : page.theme.inkMuted
                text: !page.controller ? "" : page.controller.error ? page.controller.error :
                      page.controller.busy && page.controller.progress !== "" && page.controller.progress !== "0.0 МіБ" ?
                      "Виконується… " + page.controller.progress : page.controller.status
                visible: text !== ""
            }
            Rectangle {
                objectName: "filesPasteStrip"
                width: parent.width; height: 60; radius: page.theme.radiusPanel
                color: page.theme.surfaceRaised; border.width: 1; border.color: page.theme.accent
                visible: !!page.controller && page.controller.canPaste && !page.hasSelection && !page.inTrash
                TnText {
                    x: 16; height: parent.height; width: pasteButtons.x - 28
                    theme: page.theme; size: 15
                    text: (page.controller && page.controller.clipMove ? "Переміщення" : "Копіювання") + " · " +
                          (page.controller ? page.controller.clipCount : 0) + " ел."
                }
                Row {
                    id: pasteButtons
                    anchors.right: parent.right; anchors.rightMargin: 8; y: 8; spacing: 8
                    TnButton { objectName: "filesPasteCancel"; theme: page.theme; kind: "alt"; label: "Скасувати"; enabled: page.ready; onClicked: page.controller.cancelClip() }
                    TnButton { objectName: "filesPaste"; theme: page.theme; kind: "primary"; label: "Вставити сюди"; enabled: page.ready && page.controller.writable; onClicked: page.beginDialog("paste") }
                }
            }
            Rectangle {
                objectName: "filesActions"
                width: parent.width; height: actionsColumn.height + 20; radius: page.theme.radiusPanel
                color: page.theme.surfaceRaised; border.width: 1; border.color: page.theme.borderStrong
                visible: page.hasSelection
                Column {
                    id: actionsColumn
                    x: 12; y: 10; width: parent.width - 24; spacing: 8
                    Item {
                        width: parent.width; height: 44
                        TnText { height: 44; theme: page.theme; size: 15; weight: Font.DemiBold; text: "Обрано: " + page.count }
                        TnButton { objectName: "filesClearSelection"; anchors.right: parent.right; theme: page.theme; kind: "plain"; label: "Зняти вибір"; onClicked: page.endSelection() }
                    }
                    Flow {
                        width: parent.width; spacing: 8; visible: !page.inTrash
                        TnButton { objectName: "filesCopy"; theme: page.theme; kind: "alt"; size: 14; label: "Копіювати"; enabled: page.ready; onClicked: page.stage(false) }
                        TnButton { objectName: "filesMove"; theme: page.theme; kind: "alt"; size: 14; label: "Перемістити"; enabled: page.ready && page.controller.writable; onClicked: page.beginDialog("move") }
                        TnButton { objectName: "filesRename"; theme: page.theme; kind: "alt"; size: 14; label: "Перейменувати"; visible: page.count === 1; enabled: page.ready && page.controller.writable; onClicked: page.beginDialog("rename") }
                        TnButton { objectName: "filesCopyPath"; theme: page.theme; kind: "alt"; size: 14; label: "Копіювати шлях"; enabled: page.ready; onClicked: page.controller.share() }
                        TnButton {
                            objectName: "filesPrintButton"; theme: page.theme; kind: "soft"; size: 14; icon: "print"; label: "Друк"
                            visible: !!page.singleRow && !!page.singleRow.size && /\.(pdf|jpe?g|png)$/i.test(page.singleRow.name)
                            enabled: page.ready; onClicked: page.controller.requestPrint(page.singleRow.name)
                        }
                        TnButton { objectName: "filesTrash"; theme: page.theme; kind: "dangerSoft"; size: 14; icon: "trash"; label: "У кошик"; enabled: page.ready && page.controller.writable; onClicked: page.beginDialog("trash") }
                    }
                    Row {
                        spacing: 8; visible: page.inTrash
                        TnButton {
                            objectName: "filesRestore"; width: (actionsColumn.width - 8) / 2; height: 48
                            theme: page.theme; kind: "primary"; icon: "reset"; label: "Відновити"
                            enabled: page.ready && page.canRestore
                            onClicked: { if (page.count === 1) page.controller.prepareRestore(); else page.beginDialog("restoreMany") }
                        }
                        TnButton {
                            objectName: "filesDeleteForever"; width: (actionsColumn.width - 8) / 2; height: 48
                            theme: page.theme; kind: "dangerSoft"; icon: "trash"; label: "Видалити назавжди"
                            enabled: page.ready; onClicked: page.beginDialog("deleteTrash")
                        }
                    }
                }
            }
        }
    }

    Component {
        id: listComponent
        ListView {
            objectName: "filesList"; clip: true; spacing: 8; cacheBuffer: 0; reuseItems: true
            model: page.rows
            delegate: Rectangle {
                id: entry
                objectName: "fileRow"
                required property var modelData
                readonly property bool selected: !!page.controller && page.controller.selected.includes(modelData.name)
                width: ListView.view.width; height: page.inTrash ? 92 : 68
                radius: page.theme.radiusPanel
                color: selected ? page.theme.accentSoft : page.theme.surface
                border.width: 1; border.color: selected ? page.theme.accent : page.theme.border
                FileThumb {
                    x: 10; anchors.verticalCenter: parent.verticalCenter; width: 50; height: 50; side: 34
                    theme: page.theme; name: entry.modelData.label || entry.modelData.name
                    kind: entry.modelData.kind; thumb: entry.modelData.thumb || ""
                }
                TnText {
                    x: 72; y: 10; width: entry.width - x - 52; height: 24
                    theme: page.theme; size: 16; weight: Font.DemiBold
                    text: entry.modelData.label || entry.modelData.name
                }
                TnText {
                    x: 72; y: 36; width: entry.width - x - 52; height: 20
                    theme: page.theme; mono: true; size: 12; color: page.theme.inkMuted
                    text: page.metaText(entry.modelData)
                }
                TnText {
                    x: 72; y: 60; width: entry.width - x - 52; height: 22; visible: page.inTrash
                    theme: page.theme; size: 12; color: page.theme.inkSubtle; elide: Text.ElideLeft
                    text: entry.modelData.origin || "Невідоме походження"
                }
                Item {
                    objectName: "filesCheck"
                    anchors.right: parent.right; anchors.rightMargin: 4; anchors.verticalCenter: parent.verticalCenter
                    width: 44; height: 44
                    Rectangle {
                        anchors.centerIn: parent; width: 24; height: 24; radius: page.theme.radiusSmall
                        color: entry.selected ? page.theme.accent : "transparent"
                        border.width: 2; border.color: entry.selected ? page.theme.accent : page.theme.borderStrong
                        TnIcon { anchors.centerIn: parent; width: 16; name: "check"; ink: page.theme.accentInk; visible: entry.selected }
                    }
                    Accessible.role: Accessible.CheckBox; Accessible.name: "Вибрати: " + entry.modelData.name
                }
                TapHandler {
                    enabled: page.ready; gesturePolicy: TapHandler.DragThreshold; longPressThreshold: 0.5
                    property bool held: false
                    onPressedChanged: if (pressed) held = false
                    onLongPressed: { held = true; page.hold(entry.modelData.name, entry.mapToItem(page, entry.width/2, entry.height/2)) }
                    onTapped: function(eventPoint) {
                        if (held) return
                        if (eventPoint.position.x >= entry.width - 52) page.toggle(entry.modelData.name)
                        else page.activate(entry.modelData.name)
                    }
                }
                Accessible.role: Accessible.Button; Accessible.name: modelData.name
            }
        }
    }
    Component {
        id: gridComponent
        GridView {
            id: grid
            objectName: "filesGrid"; clip: true; cacheBuffer: 0; reuseItems: true
            cellWidth: Math.floor(width / 3); cellHeight: 186
            model: page.rows
            delegate: Item {
                id: cell
                objectName: "fileRow"
                required property var modelData
                readonly property bool selected: !!page.controller && page.controller.selected.includes(modelData.name)
                width: grid.cellWidth; height: grid.cellHeight
                Rectangle {
                    width: parent.width - 8; height: parent.height - 8
                    radius: page.theme.radiusPanel
                    color: cell.selected ? page.theme.accentSoft : page.theme.surface
                    border.width: 1; border.color: cell.selected ? page.theme.accent : page.theme.border
                    FileThumb {
                        x: 8; y: 8; width: parent.width - 16; height: 112; side: 64
                        theme: page.theme; name: cell.modelData.name
                        kind: cell.modelData.kind; thumb: cell.modelData.thumb || ""
                    }
                    TnText {
                        x: 10; y: 126; width: parent.width - 20; height: 22
                        theme: page.theme; size: 14; weight: Font.DemiBold; text: cell.modelData.name
                    }
                    TnText {
                        x: 10; y: 149; width: parent.width - 20; height: 20
                        theme: page.theme; mono: true; size: 12; color: page.theme.inkMuted
                        text: cell.modelData.kind === "folder" ? page.itemsText(cell.modelData.items) :
                              cell.modelData.size ? page.sizeText(cell.modelData.size) : "—"
                    }
                    Rectangle {
                        anchors.right: parent.right; anchors.rightMargin: 12; y: 12
                        width: 32; height: 32; radius: page.theme.radiusSmall
                        color: cell.selected ? page.theme.accent : page.theme.surface
                        border.width: 2; border.color: cell.selected ? page.theme.accent : page.theme.borderStrong
                        TnIcon { anchors.centerIn: parent; width: 18; name: "check"; ink: page.theme.accentInk; visible: cell.selected }
                    }
                }
                TapHandler {
                    enabled: page.ready; gesturePolicy: TapHandler.DragThreshold; longPressThreshold: 0.5
                    property bool held: false
                    onPressedChanged: if (pressed) held = false
                    onLongPressed: { held = true; page.hold(cell.modelData.name, cell.mapToItem(page, cell.width/2, cell.height/2)) }
                    onTapped: function(eventPoint) {
                        if (held) return
                        if (eventPoint.position.x >= cell.width - 58 && eventPoint.position.y <= 54) page.toggle(cell.modelData.name)
                        else page.activate(cell.modelData.name)
                    }
                }
                Accessible.role: Accessible.Button; Accessible.name: modelData.name
            }
        }
    }

    Loader {
        anchors.fill: parent
        active: page.viewingDocument
        sourceComponent: FileViewer { theme: page.theme; controller: page.controller }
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
            rows: page.inTrash ? [
                {action:"restore",label:"Відновити",enabled:page.canRestore,conId:""},
                {action:"deleteTrash",label:"Видалити назавжди",enabled:true,conId:""}
            ] : [
                {action:"open",label:"Відкрити",enabled:true,conId:""},
                {action:"copy",label:"Копіювати",enabled:true,conId:""},
                {action:"move",label:"Перемістити",enabled:page.controller.writable,conId:""},
                {action:"rename",label:"Перейменувати",enabled:page.controller.writable,conId:""},
                {action:"share",label:"Копіювати шлях",enabled:true,conId:""},
                {action:"trash",label:"У кошик",enabled:page.controller.writable,conId:""}
            ]
            onDismissed: page.menuName = ""
            onChosen: function(action, conId) {
                const name = page.menuName
                page.menuName = ""
                if (!page.ready || page.count !== 1 || page.controller.selected[0] !== name) return
                if (action === "restore") page.controller.prepareRestore()
                else if (action === "open") { page.endSelection(); page.activate(name) }
                else if (action === "copy") page.stage(false)
                else if (action === "share") page.controller.share()
                else page.beginDialog(action)
            }
        }
    }

    Item {
        anchors.fill: parent; z: 3; visible: page.dialog !== ""
        Rectangle { anchors.fill: parent; color: page.theme.scrim }
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }
        Rectangle {
            objectName: "filesDialog"
            anchors.horizontalCenter: parent.horizontalCenter
            y: Math.max(8, Math.round((parent.height - height) / 2))
            width: page.dialog === "restore" ? 600 : 500
            height: body.height + 48
            radius: page.theme.radiusDialog; color: page.theme.surface
            border.width: 1; border.color: page.theme.borderStrong
            Column {
                id: body
                x: 24; y: 24; width: parent.width - 48; spacing: 14
                TnText {
                    width: parent.width; theme: page.theme; size: 20; weight: Font.Bold
                    visible: page.dialog !== "open"
                    text: page.dialog === "deleteTrash" ? "Видалити назавжди?" : page.dialog === "emptyTrash" ? "Очистити кошик?" :
                          page.dialog === "restore" ? "Відновити з кошика" : page.dialog === "restoreMany" ? "Відновити вибране" :
                          page.dialog === "trash" ? "Перемістити в кошик?" : page.dialog === "paste" || page.dialog === "movePolicy" ? "Якщо назва зайнята" :
                          page.dialog === "move" ? "Перемістити (" + page.count + ")" : page.dialog === "mkdir" ? "Нова тека" : "Перейменувати"
                }
                TnText {
                    width: parent.width; height: implicitHeight; theme: page.theme; size: 15; color: page.theme.inkMuted
                    wrapMode: Text.Wrap; maximumLineCount: 5
                    visible: text !== ""
                    text: page.dialog === "trash" ? "Вибрано: " + page.count + ". Відновити можна в розділі «Кошик»." :
                          page.dialog === "deleteTrash" ? "Вибрано: " + page.count + ". Повернути ці дані з кошика буде неможливо." :
                          page.dialog === "emptyTrash" ? "Усього: " + page.emptyCount + ". Очищення за підтвердженим списком (включно з непоказаними пошуком). Не змінюйте кошик іншими програмами під час очищення." :
                          page.dialog === "paste" || page.dialog === "movePolicy" ? "Для всіх конфліктів цієї операції. При заміні звичайного файла попередня версія йде в кошик. Теки не замінюються." :
                          page.dialog === "restoreMany" ? "Вибрано: " + page.count + ". Відновлення лише у вихідні теки; записи без теки лишаться в кошику. Якщо назва зайнята:" :
                          page.dialog === "mkdir" ? "Буде створена в «" + page.folderName + "»." :
                          page.dialog === "rename" && page.hasSelection ? "Поточна назва: " + page.controller.selected[0] : ""
                }
                Rectangle {
                    width: parent.width; height: 52; radius: page.theme.radiusControl
                    color: page.theme.surfaceAlt; visible: page.naming
                    border.width: 1; border.color: nameField.activeFocus ? page.theme.accent : page.theme.border
                    TextInput {
                        id: nameField; objectName: "filesNameField"
                        property string keyboardPurpose: "text"; property string keyboardEnter: "Готово"
                        anchors.fill: parent; leftPadding: 14; rightPadding: 14; verticalAlignment: TextInput.AlignVCenter
                        color: page.theme.ink; selectionColor: page.theme.accent; selectedTextColor: page.theme.accentInk
                        font.family: page.theme.fontFamily; font.pixelSize: 18
                        clip: true; maximumLength: 255; selectByMouse: true; activeFocusOnTab: false
                        onAccepted: page.submitDialog()
                        TextHold { id: nameHold; field: nameField; host: page; theme: page.theme; typeface: page.theme.fontFamily
                            onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { page.keyboardRequested(field,purpose,enterLabel,terminalTarget) } }
                        TnText { anchors.fill: parent; anchors.leftMargin: 14; theme: page.theme; color: page.theme.inkSubtle
                            text: "Назва"; visible: !nameField.text && !nameField.activeFocus }
                    }
                }
                // Відновлення одного запису.
                Column {
                    width: parent.width; spacing: 10; visible: page.dialog === "restore"
                    TnText {
                        width: parent.width; height: implicitHeight; theme: page.theme; size: 14; color: page.theme.inkMuted
                        text: (page.controller && page.controller.restorePlan.origin ? page.controller.restorePlan.origin : "") +
                              (page.controller && page.controller.restorePlan.missing ? "\nВихідної теки немає. Оберіть дію." : "")
                        wrapMode: Text.WrapAnywhere; maximumLineCount: 4
                    }
                    Row {
                        spacing: 8
                        TnButton {
                            objectName: "filesRestoreOriginal"; width: (body.width - 8) / 2; height: 48; theme: page.theme
                            label: page.controller && page.controller.restorePlan.missing ? "Створити вихідну теку" : "Вихідна тека"
                            kind: page.restoreMode === "original" || page.restoreMode === "create" ? "soft" : "alt"
                            onClicked: page.restoreMode = page.controller.restorePlan.missing ? "create" : "original"
                        }
                        TnButton { objectName: "filesRestoreOther"; width: (body.width - 8) / 2; height: 48; theme: page.theme; label: "Інша тека"; kind: page.restoreMode === "other" ? "soft" : "alt"; onClicked: page.restoreMode = "other" }
                    }
                    Rectangle {
                        width: parent.width; height: 52; radius: page.theme.radiusControl; color: page.theme.surfaceAlt
                        visible: page.restoreMode === "other"
                        border.width: 1; border.color: restorePath.activeFocus ? page.theme.accent : page.theme.border
                        TextInput {
                            id: restorePath; objectName: "filesRestorePath"; property string keyboardPurpose: "text"; property string keyboardEnter: "Готово"
                            anchors.fill: parent; leftPadding: 14; rightPadding: 14; verticalAlignment: TextInput.AlignVCenter
                            clip: true; maximumLength: 4096; color: page.theme.ink; activeFocusOnTab: false
                            selectionColor: page.theme.accent; selectedTextColor: page.theme.accentInk
                            font.family: page.theme.fontFamily; font.pixelSize: 16
                            TextHold { id: restoreHold; field: restorePath; host: page; theme: page.theme; typeface: page.theme.fontFamily
                                onKeyboardRequested: function(f,p,e,t) { page.keyboardRequested(f,p,e,t) } }
                            TnText { anchors.fill: parent; anchors.leftMargin: 14; theme: page.theme; color: page.theme.inkSubtle; size: 15
                                text: "Абсолютний шлях до наявної теки"; visible: !restorePath.text && !restorePath.activeFocus }
                        }
                    }
                    TnText {
                        width: parent.width; height: implicitHeight; theme: page.theme; size: 14; color: page.theme.inkMuted
                        text: "Якщо назва зайнята: пропустити, зберегти обидва або перемістити старий файл у кошик."
                        wrapMode: Text.Wrap; maximumLineCount: 2
                    }
                    Row {
                        spacing: 8
                        Repeater {
                            model: [{key:"skip",label:"Пропустити"},{key:"both",label:"Обидва"},{key:"replace",label:"Замінити"}]
                            TnButton {
                                required property var modelData
                                objectName: "filesRestore-" + modelData.key
                                width: (body.width - 16) / 3; height: 52; theme: page.theme; label: modelData.label; kind: "alt"
                                enabled: page.ready && !!page.restoreMode && (page.restoreMode !== "other" || restorePath.text.startsWith("/"))
                                onClicked: {
                                    const dest = page.restoreMode === "other" ? restorePath.text : ""
                                    page.keyboardHideRequested()
                                    page.controller.restoreTrash(modelData.key, dest, page.restoreMode === "create")
                                    page.closeDialog(); page.choosing = false
                                }
                            }
                        }
                    }
                }
                Row {
                    spacing: 8
                    visible: ["paste", "movePolicy", "restoreMany"].includes(page.dialog)
                    Repeater {
                        model: [{key:"skip",label:"Пропустити"},{key:"both",label:"Обидва"},{key:"replace",label:"Замінити"}]
                        TnButton {
                            required property var modelData
                            objectName: "filesPolicy-" + modelData.key
                            width: (body.width - 16) / 3; height: 52; theme: page.theme; label: modelData.label; kind: "alt"
                            enabled: page.ready
                            onClicked: page.choosePolicy(modelData.key)
                        }
                    }
                }
                // Переміщення: вибір теки призначення.
                Rectangle {
                    width: parent.width; height: Math.max(96, Math.min(288, page.height - 320))
                    visible: page.dialog === "move"
                    radius: page.theme.radiusPanel; color: page.theme.canvas
                    border.width: 1; border.color: page.theme.border
                    ListView {
                        objectName: "filesFolders"
                        anchors.fill: parent; anchors.margins: 6; clip: true; boundsBehavior: Flickable.StopAtBounds
                        model: page.dialog === "move" && page.controller ? page.controller.folders : []
                        delegate: Rectangle {
                            id: target
                            objectName: "filesFolder"
                            required property var modelData
                            readonly property bool current: page.moveTarget === modelData.path
                            width: ListView.view.width; height: 48; radius: page.theme.radiusControl
                            color: current ? page.theme.accentSoft : "transparent"
                            enabled: page.moveAllowed(modelData.path)
                            opacity: enabled ? 1 : .4
                            FilesGlyph { x: 10 + target.modelData.depth * 20; anchors.verticalCenter: parent.verticalCenter; width: 18; name: "folder"; ink: target.current ? page.theme.accent : page.theme.ink }
                            TnText {
                                x: 36 + target.modelData.depth * 20; width: parent.width - x - 8; height: parent.height
                                theme: page.theme; size: 15; text: target.modelData.name
                                color: target.current ? page.theme.accent : page.theme.ink
                                weight: target.current ? Font.Bold : Font.Medium
                            }
                            TapHandler { enabled: target.enabled; onTapped: page.moveTarget = target.modelData.path }
                        }
                    }
                }
                Row {
                    spacing: 8; visible: page.dialog === "move"
                    TnButton { objectName: "filesMoveBuffer"; width: (body.width - 16) / 3; height: 52; theme: page.theme; kind: "alt"; label: "У буфер"; enabled: page.ready; onClicked: { page.closeDialog(); page.stage(true) } }
                    TnButton { width: (body.width - 16) / 3; height: 52; theme: page.theme; kind: "alt"; label: "Скасувати"; onClicked: page.closeDialog() }
                    TnButton { objectName: "filesMoveConfirm"; width: (body.width - 16) / 3; height: 52; theme: page.theme; kind: "primary"; label: "Перемістити"; enabled: page.ready && !!page.moveTarget; onClicked: page.dialog = "movePolicy" }
                }
                // «Відкрити у програмі…».
                Column {
                    width: parent.width; spacing: 12; visible: page.dialog === "open"
                    Row {
                        spacing: 14
                        FileThumb {
                            width: 56; height: 56; side: 36; theme: page.theme
                            name: page.fileInfo.name || ""; kind: page.fileInfo.kind || "file"
                            thumb: page.dialog === "open" ? page.fileInfo.thumb || "" : ""
                        }
                        Column {
                            width: body.width - 70; anchors.verticalCenter: parent.verticalCenter; spacing: 2
                            TnText { objectName: "filesOpenName"; width: parent.width; theme: page.theme; size: 19; weight: Font.Bold; text: page.fileInfo.name || "" }
                            TnText { width: parent.width; theme: page.theme; size: 14; color: page.theme.inkMuted
                                text: (page.fileInfo.typeLabel || "") + (page.fileInfo.size ? " · " + page.sizeText(page.fileInfo.size) : "") }
                        }
                    }
                    Rectangle {
                        width: parent.width; height: pathText.height + 20; radius: page.theme.radiusControl
                        color: page.theme.canvas; border.width: 1; border.color: page.theme.border
                        TnText {
                            id: pathText
                            x: 12; y: 10; width: parent.width - 24; height: implicitHeight
                            theme: page.theme; mono: true; size: 13; color: page.theme.inkMuted
                            wrapMode: Text.WrapAnywhere; maximumLineCount: 3; text: page.fileInfo.path || ""
                        }
                    }
                    TnButton {
                        objectName: "filesOpenWith"
                        visible: !!page.fileInfo.app
                        width: parent.width; height: 54; theme: page.theme; kind: "primary"
                        label: "Відкрити у «" + (page.fileInfo.appLabel || "") + "»"
                        enabled: page.ready
                        onClicked: { const name = page.fileInfo.name; page.closeDialog(); page.controller.open(name) }
                    }
                    TnText {
                        objectName: "filesNoApp"
                        visible: !page.fileInfo.app
                        width: parent.width; height: implicitHeight; theme: page.theme; size: 15; color: page.theme.warning
                        horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; maximumLineCount: 2
                        text: page.fileInfo.reason || ""
                    }
                    Row {
                        spacing: 8
                        TnButton {
                            objectName: "filesDialogPrint"; visible: !!page.fileInfo.printable
                            width: (body.width - 8) / 2; height: 50; theme: page.theme; kind: "alt"; icon: "print"; label: "Друк"
                            enabled: page.ready
                            onClicked: { const name = page.fileInfo.name; page.closeDialog(); page.controller.requestPrint(name) }
                        }
                        TnButton {
                            objectName: "filesDialogCopyPath"
                            width: page.fileInfo.printable ? (body.width - 8) / 2 : body.width
                            height: 50; theme: page.theme; kind: "alt"; label: "Копіювати шлях"
                            enabled: page.ready
                            onClicked: { const name = page.fileInfo.name; page.closeDialog(); page.controller.copyPath(name) }
                        }
                    }
                    TnButton { objectName: "filesDialogClose"; width: parent.width; height: 48; theme: page.theme; kind: "plain"; label: "Закрити"; onClicked: page.closeDialog() }
                }
                Row {
                    spacing: 12
                    visible: !["open", "move"].includes(page.dialog)
                    TnButton {
                        objectName: "filesCancelAction"
                        width: confirm.visible ? (body.width - 12) / 2 : body.width
                        height: 52; theme: page.theme; kind: "alt"; label: "Скасувати"; onClicked: page.closeDialog()
                    }
                    TnButton {
                        id: confirm
                        objectName: "filesConfirmAction"
                        width: (body.width - 12) / 2; height: 52; theme: page.theme
                        kind: ["trash", "deleteTrash", "emptyTrash"].includes(page.dialog) ? "danger" : "primary"
                        label: page.dialog === "trash" ? "У кошик" : page.dialog === "deleteTrash" ? "Видалити" :
                               page.dialog === "emptyTrash" ? "Очистити" : page.dialog === "mkdir" ? "Створити" : "Зберегти"
                        visible: ["trash", "deleteTrash", "emptyTrash", "mkdir", "rename"].includes(page.dialog)
                        enabled: page.ready && (!page.naming || nameField.text.trim() !== "")
                        onClicked: page.submitDialog()
                    }
                }
            }
        }
    }
}
