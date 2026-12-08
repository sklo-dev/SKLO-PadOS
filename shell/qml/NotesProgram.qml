// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: notes
    objectName: "notesProgram"
    required property var theme
    required property string typeface
    required property var controller
    signal keyboardRequested()
    signal keyboardHideRequested()
    property string confirmation: ""
    function back() {
        if (confirmation !== "") { confirmation = ""; return true }
        return false
    }
    Item {
        anchors.fill: parent; enabled: notes.confirmation === "" && !notes.controller.noteBusy
    Rectangle {
        id: searchBox
        x: 0; y: 0; width: 270; height: 48; radius: 12
        color: theme.colorFor("card"); border.color: theme.colorFor("line")
        TextInput {
            id: search
            objectName: "notesSearch"
            anchors.fill: parent; anchors.margins: 12
            color: notes.theme.colorFor("primary"); font.family: notes.typeface; font.pixelSize: 17
            clip: true; maximumLength: 256; selectByMouse: true; activeFocusOnTab: false
            onTextEdited: searchDelay.restart()
            TapHandler { onTapped: { search.forceActiveFocus(); notes.keyboardRequested() } }
            SettingText {
                anchors.fill: parent; theme: notes.theme; typeface: notes.typeface
                role: "muted"; text: "Пошук нотаток"; visible: !search.text && !search.activeFocus
            }
        }
        Timer { id: searchDelay; interval: 250; onTriggered: notes.controller.searchNotes(search.text) }
    }
    SettingButton {
        x: 0; y: 60; width: 270; height: 48
        theme: notes.theme; typeface: notes.typeface; label: "+ Нова нотатка"; filled: true
        onClicked: { searchDelay.stop(); search.text = ""; notes.controller.newNote(); notes.keyboardHideRequested() }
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
            TapHandler { onTapped: { notes.keyboardHideRequested(); notes.controller.selectNote(noteRow.modelData.id) } }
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
                id: editor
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
                TapHandler { onTapped: { editor.forceActiveFocus(); notes.keyboardRequested() } }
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
        onClicked: { notes.controller.flush(); notes.keyboardHideRequested() }
    }
    SettingButton {
        x: 490; y: notes.height - 52; width: 230
        theme: notes.theme; typeface: notes.typeface; label: "До кошика"; role: "criticalFill"
        enabled: !!notes.controller.selectedNote
        onClicked: { notes.keyboardHideRequested(); notes.confirmation = "trash" }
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
                                                     "Перемістити до кошика? Незбережені зміни буде втрачено."
                horizontalAlignment: Text.AlignHCenter
            }
            SettingButton {
                width: parent.width; theme: notes.theme; typeface: notes.typeface
                label: "Скасувати"; filled: true; onClicked: notes.confirmation = ""
            }
            SettingButton {
                width: parent.width; theme: notes.theme; typeface: notes.typeface
                label: notes.confirmation === "clear" ? "Очистити" : "Перемістити"; role: "criticalFill"
                onClicked: {
                    if (notes.confirmation === "clear") notes.controller.clearTrash()
                    else notes.controller.trashNote()
                    notes.confirmation = ""
                }
            }
        }
    }
}
