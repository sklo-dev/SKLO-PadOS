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
    property string targetNote: ""
    property var noteMenuRow: null
    property point menuPoint: Qt.point(0, 0)
    Connections {
        target: notes.controller
        function onChanged() { if (notes.controller.noteBusy) notes.noteMenuRow = null }
    }
    function back() {
        if (searchHold.opened || editorHold.opened) { searchHold.dismiss(); editorHold.dismiss(); return true }
        if (noteMenuRow) { noteMenuRow = null; return true }
        if (confirmation !== "") { confirmation = ""; targetNote = ""; return true }
        return false
    }
    Item {
        anchors.fill: parent; enabled: notes.confirmation === "" && !notes.controller.noteBusy
    Rectangle {
        id: searchBox
        x: 0; y: 0; width: 270; height: 48; radius: 12
        color: theme.colorFor("card"); border.color: theme.colorFor("line")
        TextInput {
            id: search; property string keyboardPurpose: "search"; property string keyboardEnter: "Шукати"
            objectName: "notesSearch"
            anchors.fill: parent; padding: 12
            color: notes.theme.colorFor("primary"); font.family: notes.typeface; font.pixelSize: 17
            clip: true; maximumLength: 256; selectByMouse: true; activeFocusOnTab: false
            onTextEdited: searchDelay.restart()
            TextHold { id: searchHold; field: search; host: notes; theme: notes.theme; typeface: notes.typeface; onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { notes.keyboardRequested(field,purpose,enterLabel,terminalTarget) } }
            SettingText {
                anchors.fill: parent; anchors.margins: 12; theme: notes.theme; typeface: notes.typeface
                role: "muted"; text: "Пошук нотаток"; visible: !search.text && !search.activeFocus
            }
        }
        Timer { id: searchDelay; interval: 250; onTriggered: notes.controller.searchNotes(search.text) }
    }
    SettingButton {
        x: 0; y: 60; width: 270; height: 48
        theme: notes.theme; typeface: notes.typeface; label: "+ Нова нотатка"; filled: true
        onClicked: { notes.keyboardHideRequested(); searchDelay.stop(); search.text = ""; notes.controller.newNote() }
    }
    ListView {
        id: list
        x: 0; y: 120; width: 270; height: notes.height - y - 60
        clip: true; spacing: 6
        model: notes.controller.noteRows
        delegate: Rectangle {
            id: noteRow
            objectName: "noteRow"
            required property var modelData
            width: list.width; height: 86; radius: 12
            color: modelData.id === notes.controller.selectedNote ? notes.theme.colorFor("accentSoft") : notes.theme.colorFor("card")
            SettingText {
                x: 12; y: 8; width: parent.width - 24; height: 25
                theme: notes.theme; typeface: notes.typeface; metric: theme.typeScale.headline
                text: noteRow.modelData.title; elide: Text.ElideRight; wrapMode: Text.NoWrap
            }
            SettingText {
                x: 12; y: 36; width: parent.width - 24; height: 44
                theme: notes.theme; typeface: notes.typeface; role: "muted"; metric: theme.typeScale.footnote
                text: noteRow.modelData.preview; elide: Text.ElideRight; maximumLineCount: 2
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
        SettingText {
            anchors.centerIn: parent; width: parent.width - 24
            theme: notes.theme; typeface: notes.typeface; role: "muted"
            text: "Немає нотаток"; horizontalAlignment: Text.AlignHCenter; visible: list.count === 0
        }
    }
    Rectangle {
        x: 286; y: 0; width: notes.width - x; height: notes.height - 60
        radius: notes.theme.cardRadius; color: notes.theme.colorFor("card")
        clip: true
        Flickable {
            id: editorScroll
            anchors.fill: parent; anchors.margins: 16
            clip: true; visible: !!notes.controller.selectedNote
            contentWidth: width; contentHeight: Math.max(height, editor.implicitHeight + 16)
            boundsBehavior: Flickable.StopAtBounds
            TextEdit {
                id: editor; property string keyboardPurpose: "multiline"; property string keyboardEnter: "↵"
                objectName: "notesEditor"
                width: editorScroll.width; height: Math.max(editorScroll.height, implicitHeight)
                color: notes.theme.colorFor("primary"); font.family: notes.typeface; font.pixelSize: 20
                textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap; selectByMouse: true; activeFocusOnTab: false
                text: notes.controller.noteText
                onTextChanged: notes.controller.editNote(text)
                onCursorRectangleChanged: {
                    if (cursorRectangle.y < editorScroll.contentY) editorScroll.contentY = cursorRectangle.y
                    else if (cursorRectangle.y + cursorRectangle.height > editorScroll.contentY + editorScroll.height)
                        editorScroll.contentY = cursorRectangle.y + cursorRectangle.height - editorScroll.height
                }
                TextHold { id: editorHold; field: editor; host: notes; theme: notes.theme; typeface: notes.typeface; onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { notes.keyboardRequested(field,purpose,enterLabel,terminalTarget) } }
            }
            SettingText {
                width: parent.width; height: 44; theme: notes.theme; typeface: notes.typeface
                role: "muted"; text: "Торкніться, щоб написати…"; visible: !editor.text && !editor.activeFocus
            }
        }
        SettingText {
            anchors.centerIn: parent; width: parent.width - 32
            theme: notes.theme; typeface: notes.typeface; role: "muted"; horizontalAlignment: Text.AlignHCenter
            text: "Виберіть нотатку або створіть нову"; visible: !notes.controller.selectedNote
        }
    }
    SettingButton {
        x: 0; y: notes.height - 52; width: 270
        theme: notes.theme; typeface: notes.typeface; label: "Очистити кошик"; role: "criticalFill"
        onClicked: { notes.keyboardHideRequested(); notes.confirmation = "clear" }
    }
    SettingButton {
        x: 286; y: notes.height - 52; width: 190
        theme: notes.theme; typeface: notes.typeface; label: "Зберегти"; filled: true
        enabled: !!notes.controller.selectedNote
        onClicked: { notes.keyboardHideRequested(); notes.controller.flush() }
    }
    SettingButton {
        x: 490; y: notes.height - 52; width: 230
        theme: notes.theme; typeface: notes.typeface; label: "До кошика"; role: "criticalFill"
        enabled: !!notes.controller.selectedNote
        onClicked: { notes.keyboardHideRequested(); notes.targetNote = notes.controller.selectedNote; notes.confirmation = "trash" }
    }
    }
    Loader {
        anchors.fill: parent; z: 1
        active: !!notes.noteMenuRow && !notes.controller.noteBusy
        sourceComponent: DockContextMenu {
            objectName: "noteContextMenu"
            theme: notes.theme; typeface: notes.typeface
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
    Rectangle {
        anchors.fill: parent; z: 2; visible: notes.confirmation !== ""
        color: notes.theme.colorFor("overlay")
        MouseArea { anchors.fill: parent }
        Column {
            anchors.centerIn: parent; width: 420; spacing: 16
            SettingText {
                width: parent.width; height: 104; theme: notes.theme; typeface: notes.typeface; metric: theme.typeScale.title2
                text: notes.confirmation === "clear" ? "Остаточно видалити нотатки з кошика?" :
                      notes.targetNote === notes.controller.selectedNote ?
                      "Перемістити до кошика? Незбережені зміни буде втрачено." : "Перемістити вибрану нотатку до кошика?"
                horizontalAlignment: Text.AlignHCenter
            }
            SettingButton {
                width: parent.width; theme: notes.theme; typeface: notes.typeface
                label: "Скасувати"; filled: true; onClicked: { notes.confirmation = ""; notes.targetNote = "" }
            }
            SettingButton {
                width: parent.width; theme: notes.theme; typeface: notes.typeface
                label: notes.confirmation === "clear" ? "Очистити" : "Перемістити"; role: "criticalFill"
                onClicked: {
                    if (notes.confirmation === "clear") notes.controller.clearTrash()
                    else notes.controller.trashNoteById(notes.targetNote)
                    notes.targetNote = ""
                    notes.confirmation = ""
                }
            }
        }
    }
}
