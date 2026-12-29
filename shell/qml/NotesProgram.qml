// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: notes
    objectName: "notesProgram"
    required property var theme
    required property string typeface
    required property var controller
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    property string confirmation: ""
    property bool trashOpen:false
    function openTrash(){keyboardHideRequested();searchDelay.stop();trashOpen=true;controller.listTrash()}
    property string targetNote: ""
    property int clearRevision: 0
    property var noteMenuRow: null
    property point menuPoint: Qt.point(0, 0)
    readonly property var months: ["січня","лютого","березня","квітня","травня","червня","липня","серпня","вересня","жовтня","листопада","грудня"]
    function dateText(ms) {
        if (!ms) return ""
        const d = new Date(ms)
        return d.getDate() + " " + months[d.getMonth()]
    }
    function snippet(preview) {
        const lines = String(preview).split("\n").map(l => l.trim()).filter(l => l)
        return lines.slice(1).join(" ") || "Без додаткового тексту"
    }
    function newNote() { keyboardHideRequested(); searchDelay.stop(); search.text = ""; controller.newNote() }
    Connections {
        target: notes.controller
        function onChanged() { if (notes.controller.noteBusy) notes.noteMenuRow = null }
    }
    function back() {
        if (searchHold.opened || editorHold.opened) { searchHold.dismiss(); editorHold.dismiss(); return true }
        if (noteMenuRow) { noteMenuRow = null; return true }
        if (confirmation !== "") { confirmation = ""; targetNote = ""; return true }
        if(trashOpen){trashOpen=false;return true}
        return false
    }
    Item {
        id: content
        x: 24; width: notes.width - 48; height: notes.height - 16
        TnText {
            id: heading
            y: 16; height: 44; theme: notes.theme; size: 26; weight: Font.Bold
            text: notes.trashOpen ? "Нещодавно видалені" : "Нотатки"
        }
        TnText {
            x: heading.width + 12; y: 20; height: 40; theme: notes.theme; mono: true; size: 14; color: notes.theme.inkMuted
            text: notes.trashOpen ? notes.controller.trashRows.length : notes.controller.noteRows.length
        }
        Item {
            y: 76; width: parent.width; height: parent.height - y
            visible: !notes.trashOpen
            enabled: visible && notes.confirmation === "" && !notes.controller.noteBusy
            Item {
                id: side
                width: 232; height: parent.height
                Rectangle {
                    width: parent.width; height: 48; radius: notes.theme.radiusPanel
                    color: notes.theme.surface; border.width: 1
                    border.color: search.activeFocus ? notes.theme.accent : notes.theme.border
                    TnIcon { x: 14; anchors.verticalCenter: parent.verticalCenter; width: 18; name: "search"; ink: notes.theme.inkMuted }
                    TextInput {
                        id: search; property string keyboardPurpose: "search"; property string keyboardEnter: "Шукати"
                        objectName: "notesSearch"
                        anchors.fill: parent; leftPadding: 42; rightPadding: text ? 44 : 12
                        verticalAlignment: TextInput.AlignVCenter
                        color: notes.theme.ink; selectionColor: notes.theme.accent; selectedTextColor: notes.theme.accentInk
                        font.family: notes.theme.fontFamily; font.pixelSize: 16
                        clip: true; maximumLength: 256; selectByMouse: true; activeFocusOnTab: false
                        onTextEdited: searchDelay.restart()
                        TextHold { id: searchHold; field: search; host: notes; theme: notes.theme; typeface: notes.theme.fontFamily; onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { notes.keyboardRequested(field,purpose,enterLabel,terminalTarget) } }
                        TnText {
                            anchors.fill: parent; anchors.leftMargin: 42; theme: notes.theme; color: notes.theme.inkSubtle; size: 15
                            text: "Пошук нотаток"; visible: !search.text && !search.activeFocus
                        }
                    }
                    TnButton {
                        objectName: "notesSearchClear"
                        anchors.right: parent.right; y: 2; width: 44; theme: notes.theme; kind: "plain"; icon: "close"
                        accessibleName: "Очистити пошук"; visible: !!search.text
                        onClicked: { search.clear(); searchDelay.stop(); notes.controller.searchNotes("") }
                    }
                    Timer { id: searchDelay; interval: 250; onTriggered: notes.controller.searchNotes(search.text) }
                }
                TnButton {
                    id: newButton
                    y: 60; width: parent.width; height: 48; radius: notes.theme.radiusPanel
                    theme: notes.theme; label: "+ Нова нотатка"; kind: "primary"
                    onClicked: notes.newNote()
                }
                ListView {
                    id: list
                    y: 120; width: parent.width; height: Math.max(0, trashFolder.y - 12 - y)
                    clip: true; spacing: 8
                    model: notes.controller.noteRows
                    delegate: Rectangle {
                        id: noteRow
                        objectName: "noteRow"
                        required property var modelData
                        readonly property bool current: modelData.id === notes.controller.selectedNote
                        width: list.width; height: 104; radius: notes.theme.radiusPanel
                        color: current ? notes.theme.accentSoft : notes.theme.surface
                        border.width: 1; border.color: current ? notes.theme.accent : notes.theme.border
                        TnText {
                            x: 14; y: 8; width: parent.width - 28; height: 24
                            theme: notes.theme; size: 15; weight: Font.Bold; text: noteRow.modelData.title
                        }
                        TnText {
                            x: 14; y: 34; width: parent.width - 28; height: 38
                            theme: notes.theme; size: 13; color: notes.theme.inkMuted; verticalAlignment: Text.AlignTop
                            text: notes.snippet(noteRow.modelData.preview); wrapMode: Text.Wrap; maximumLineCount: 2
                        }
                        TnText {
                            objectName: "noteUpdated"
                            x: 14; y: 76; width: parent.width - 28; height: 18
                            theme: notes.theme; size: 12; color: notes.theme.inkSubtle
                            text: notes.dateText(noteRow.modelData.updated)
                        }
                        TapHandler {
                            gesturePolicy: TapHandler.DragThreshold; longPressThreshold: 0.5
                            property bool held: false
                            onPressedChanged: if (pressed) held = false
                            onLongPressed: {
                                held = true
                                notes.keyboardHideRequested()
                                notes.menuPoint = noteRow.mapToItem(notes, noteRow.width/2, noteRow.height/2)
                                notes.noteMenuRow = noteRow.modelData
                            }
                            onTapped: if (!held) { notes.keyboardHideRequested(); notes.controller.selectNote(noteRow.modelData.id) }
                        }
                    }
                    TnText {
                        anchors.centerIn: parent; width: parent.width - 24
                        theme: notes.theme; color: notes.theme.inkMuted
                        text: "Немає нотаток"; horizontalAlignment: Text.AlignHCenter; visible: list.count === 0
                    }
                }
                TnButton {
                    id: trashFolder
                    objectName:"notesTrashFolder"
                    y: parent.height - height; width: parent.width
                    theme: notes.theme; label: "Нещодавно видалені"; size: 13
                    suffix: notes.controller.trashCount ? String(notes.controller.trashCount) : ""
                    onClicked: notes.openTrash()
                }
            }
            Rectangle {
                x: side.width + 16; width: parent.width - x; height: parent.height
                radius: notes.theme.cardRadius; color: notes.theme.surface
                border.width: 1; border.color: notes.theme.border
                clip: true
                Flickable {
                    id: editorScroll
                    anchors.fill: parent; anchors.margins: 20
                    clip: true; visible: !!notes.controller.selectedNote
                    contentWidth: width; contentHeight: Math.max(height, editor.implicitHeight + 16)
                    boundsBehavior: Flickable.StopAtBounds
                    TextEdit {
                        id: editor; property string keyboardPurpose: "multiline"; property string keyboardEnter: "↵"
                        objectName: "notesEditor"
                        width: editorScroll.width; height: Math.max(editorScroll.height, implicitHeight)
                        color: notes.theme.ink; selectionColor: notes.theme.accent; selectedTextColor: notes.theme.accentInk
                        font.family: notes.theme.fontFamily; font.pixelSize: 18
                        textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap; selectByMouse: true; activeFocusOnTab: false
                        text: notes.controller.noteText
                        onTextChanged: notes.controller.editNote(text)
                        onCursorRectangleChanged: {
                            if (cursorRectangle.y < editorScroll.contentY) editorScroll.contentY = cursorRectangle.y
                            else if (cursorRectangle.y + cursorRectangle.height > editorScroll.contentY + editorScroll.height)
                                editorScroll.contentY = cursorRectangle.y + cursorRectangle.height - editorScroll.height
                        }
                        TextHold { id: editorHold; field: editor; host: notes; theme: notes.theme; typeface: notes.theme.fontFamily; onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { notes.keyboardRequested(field,purpose,enterLabel,terminalTarget) } }
                    }
                    TnText {
                        width: parent.width; height: 44; theme: notes.theme; color: notes.theme.inkSubtle
                        text: "Торкніться, щоб написати…"; visible: !editor.text && !editor.activeFocus
                    }
                }
                Column {
                    anchors.centerIn: parent; width: parent.width - 48; spacing: 16
                    visible: !notes.controller.selectedNote
                    TnText {
                        width: parent.width; theme: notes.theme; color: notes.theme.inkMuted; horizontalAlignment: Text.AlignHCenter
                        text: "Виберіть нотатку або створіть нову"; wrapMode: Text.Wrap
                    }
                    TnButton {
                        objectName: "notesEmptyNew"
                        anchors.horizontalCenter: parent.horizontalCenter; height: 48; theme: notes.theme
                        kind: "primary"; label: "+ Нова нотатка"; onClicked: notes.newNote()
                    }
                }
            }
        }
        Row {
            id: actions
            anchors.right: parent.right; y: 16; spacing: 8
            visible: !notes.trashOpen && !!notes.controller.selectedNote
            enabled: visible && notes.confirmation === "" && !notes.controller.noteBusy
            Row {
                height: 44; spacing: 4
                TnIcon {
                    anchors.verticalCenter: parent.verticalCenter; width: 16; name: "check"
                    ink: notes.theme.accent; visible: notes.controller.noteSaved
                }
                TnText {
                    objectName: "notesSaveState"
                    height: 44; theme: notes.theme; size: 13; color: notes.theme.inkMuted
                    text: notes.controller.noteSaved ? "Автозбережено" : "Зберігається…"
                }
            }
            TnButton {
                theme: notes.theme; label: "Зберегти"
                onClicked: { notes.keyboardHideRequested(); notes.controller.flush() }
            }
            TnButton {
                objectName: "notesPrintButton"
                theme: notes.theme; label: "Друк"; icon: "print"
                onClicked: { notes.keyboardHideRequested(); notes.controller.printNote() }
            }
            TnButton {
                objectName:"notesTrashButton"
                width: 44; theme: notes.theme; kind: "dangerSoft"; icon: "trash"; accessibleName: "До кошика"
                onClicked:{notes.keyboardHideRequested();notes.targetNote=notes.controller.selectedNote;notes.confirmation="trash"}
            }
        }
        Item {
            y: 76; width: parent.width; height: parent.height - y
            visible:notes.trashOpen
            enabled:visible&&!notes.controller.noteBusy&&notes.confirmation===""
            TnText {
                id: trashError
                width:parent.width;height:visible?56:0
                visible:!!notes.controller.error
                theme:notes.theme;color:notes.theme.danger;wrapMode:Text.Wrap;maximumLineCount:2
                text:notes.controller.error
            }
            ListView{
                id:trashList;objectName:"notesTrashList"
                y:trashError.height;width:parent.width;height:Math.max(0,parent.height-y)
                clip:true;spacing:12;model:notes.controller.trashRows
                delegate:Rectangle{
                    id:deletedRow;objectName:"deletedNoteRow"
                    required property var modelData
                    width:trashList.width;height:124;radius:notes.theme.radiusLarge;color:notes.theme.surface
                    border.width:1;border.color:notes.theme.border
                    TnText{
                        x:16;y:12;width:parent.width-32;height:28
                        theme:notes.theme;weight:Font.Bold;text:deletedRow.modelData.title
                    }
                    TnText{
                        x:16;y:44;width:parent.width-392;height:44
                        theme:notes.theme;size:14;color:notes.theme.inkMuted;wrapMode:Text.Wrap;verticalAlignment:Text.AlignTop
                        text:notes.snippet(deletedRow.modelData.preview);maximumLineCount:2
                    }
                    TnText{
                        objectName:"deletedNoteDays"
                        x:16;y:94;width:parent.width-32;height:22
                        theme:notes.theme;size:12;color:notes.theme.inkSubtle
                        text:(deletedRow.modelData.deletedAt?"Видалено: "+notes.dateText(deletedRow.modelData.deletedAt)+" · ":"")+
                             (deletedRow.modelData.daysLeft>=0?"Залишилось "+deletedRow.modelData.daysLeft+" днів":"Строк видалення невідомий")
                    }
                    TnButton{
                        x:parent.width-360;y:40;width:136;theme:notes.theme;kind:"primary";icon:"reset";label:"Відновити"
                        onClicked:notes.controller.restoreTrash(deletedRow.modelData.id)
                    }
                    TnButton{
                        x:parent.width-212;y:40;width:196;theme:notes.theme;kind:"dangerSoft";label:"Видалити назавжди"
                        onClicked:{notes.targetNote=deletedRow.modelData.id;notes.confirmation="delete"}
                    }
                }
                TnText{
                    anchors.centerIn:parent;width:parent.width-24
                    theme:notes.theme;color:notes.theme.inkMuted;horizontalAlignment:Text.AlignHCenter
                    text:"Немає видалених нотаток";visible:trashList.count===0&&!notes.controller.noteBusy
                }
            }
        }
        Row {
            anchors.right: parent.right; y: 16; spacing: 8
            visible: notes.trashOpen
            enabled: visible && !notes.controller.noteBusy && notes.confirmation === ""
            TnButton {
                theme: notes.theme; label: "До списку нотаток"
                onClicked: notes.trashOpen = false
            }
            TnButton {
                theme: notes.theme; kind: "dangerSoft"; label: "Очистити все"
                onClicked: { notes.clearRevision = notes.controller.trashRevision; notes.confirmation = "clear" }
            }
        }
    }
    Loader {
        anchors.fill: parent; z: 1
        active: !!notes.noteMenuRow && !notes.controller.noteBusy
        sourceComponent: DockContextMenu {
            objectName: "noteContextMenu"
            theme: notes.theme; typeface: notes.theme.fontFamily
            title: notes.noteMenuRow ? notes.noteMenuRow.title : ""
            anchorX: notes.menuPoint.x
            bottomLimit: Math.min(height - 8, Math.max(260, notes.menuPoint.y + 240))
            rows: [
                {action:"open",label:"Відкрити",enabled:true,conId:""},
                {action:"share",label:"Копіювати текст",enabled:true,conId:""},
                {action:"trash",label:"Видалити",enabled:true,conId:""}
            ]
            onDismissed: notes.noteMenuRow = null
            onChosen: function(action, conId) {
                const ident = notes.noteMenuRow.id
                notes.noteMenuRow = null
                if (action === "open") notes.controller.selectNote(ident)
                else if (action === "share") notes.controller.copyNote(ident)
                else if (action === "trash") { notes.targetNote = ident; notes.confirmation = "trash" }
            }
        }
    }
    Loader {
        anchors.fill: parent; z: 2
        active: notes.confirmation !== ""
        sourceComponent: TnConfirm {
            theme: notes.theme
            message: notes.confirmation === "clear" ? "Остаточно видалити показані нотатки з кошика?" :
                     notes.confirmation==="delete"?"Видалити цю нотатку назавжди?":
                     notes.targetNote === notes.controller.selectedNote ?
                     "Перемістити до кошика? Незбережені зміни буде втрачено." : "Перемістити вибрану нотатку до кошика?"
            acceptText: notes.confirmation === "clear" ? "Очистити" : notes.confirmation==="delete"?"Видалити назавжди":"Перемістити"
            onRejected: { notes.confirmation = ""; notes.targetNote = "" }
            onAccepted: {
                if (notes.confirmation === "clear") notes.controller.clearTrash(notes.clearRevision)
                else if(notes.confirmation==="delete")notes.controller.deleteTrash(notes.targetNote)
                else notes.controller.trashNoteById(notes.targetNote)
                notes.targetNote = ""
                notes.confirmation = ""
            }
        }
    }
}
