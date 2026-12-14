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
        anchors.fill: parent; visible:!notes.trashOpen;enabled: visible && notes.confirmation === "" && !notes.controller.noteBusy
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
    SettingButton {
        objectName:"notesTrashFolder"
        x:0;y:120;width:270;height:48
        theme:notes.theme;typeface:notes.typeface;label:"Нещодавно видалені"
        onClicked:notes.openTrash()
    }
    ListView {
        id: list
        x:0;y:174;width:270;height:Math.max(0,notes.height-y)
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
        x:286;y:60;width:notes.width-x;height:Math.max(0,notes.height-y)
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
        x:286;y:0;width:150;height:48
        theme:notes.theme;typeface:notes.typeface;label:"Зберегти";filled:true
        enabled:!!notes.controller.selectedNote
        onClicked:{notes.keyboardHideRequested();notes.controller.flush()}
    }
    SettingButton {
        objectName: "notesPrintButton"
        x: 444; y: 0; width: 140; height: 48
        theme: notes.theme; typeface: notes.typeface; label: "Друк"
        enabled: !!notes.controller.selectedNote && !notes.controller.noteBusy
        onClicked: { notes.keyboardHideRequested(); notes.controller.printNote() }
    }
    SettingButton {
        objectName:"notesTrashButton"
        anchors.right:parent.right;y:0;width:54;height:48
        theme:notes.theme;typeface:notes.typeface;label:""
        // Draw the bin, rather than relying on an emoji glyph.
        textColor:"transparent"
        Accessible.name:"До кошика"
        enabled:!!notes.controller.selectedNote
        Rectangle{x:18;y:16;width:18;height:22;radius:3;color:"transparent";border.width:2;border.color:notes.theme.colorFor("primary")}
        Rectangle{x:15;y:12;width:24;height:2;color:notes.theme.colorFor("primary")}
        Rectangle{x:23;y:8;width:8;height:3;radius:1;color:notes.theme.colorFor("primary")}
        onClicked:{notes.keyboardHideRequested();notes.targetNote=notes.controller.selectedNote;notes.confirmation="trash"}
    }
    }
    Item {
        anchors.fill:parent;visible:notes.trashOpen
        enabled:visible&&!notes.controller.noteBusy&&notes.confirmation===""
        SettingButton{
            x:0;y:0;width:180;height:48
            theme:notes.theme;typeface:notes.typeface;label:"‹ Усі нотатки"
            onClicked:notes.trashOpen=false
        }
        SettingText{
            x:190;y:0;width:parent.width-380;height:48
            theme:notes.theme;typeface:notes.typeface;text:"Нещодавно видалені"
            horizontalAlignment:Text.AlignHCenter;metric:theme.typeScale.headline
        }
        SettingButton{
            anchors.right:parent.right;y:0;width:180;height:48
            theme:notes.theme;typeface:notes.typeface;label:"Очистити все";role:"criticalFill"
            onClicked:{notes.clearRevision=notes.controller.trashRevision;notes.confirmation="clear"}
        }
        SettingText {
            x:0;y:52;width:parent.width;height:56
            visible:!!notes.controller.error
            theme:notes.theme;typeface:notes.typeface;role:"muted"
            text:notes.controller.error
        }
        ListView{
            id:trashList;objectName:"notesTrashList"
            x:0;y:notes.controller.error ? 112 : 60;width:parent.width;height:Math.max(0,parent.height-y)
            clip:true;spacing:8;model:notes.controller.trashRows
            delegate:Rectangle{
                id:deletedRow;objectName:"deletedNoteRow"
                required property var modelData
                width:trashList.width;height:132;radius:12;color:notes.theme.colorFor("card")
                SettingText{
                    x:12;y:8;width:parent.width-24;height:28
                    theme:notes.theme;typeface:notes.typeface;metric:theme.typeScale.headline
                    text:deletedRow.modelData.title;elide:Text.ElideRight;wrapMode:Text.NoWrap
                }
                SettingText{
                    x:12;y:36;width:parent.width-360;height:60
                    theme:notes.theme;typeface:notes.typeface;role:"muted";metric:theme.typeScale.footnote
                    text:deletedRow.modelData.preview;maximumLineCount:2;elide:Text.ElideRight
                }
                SettingText{
                    objectName:"deletedNoteDays"
                    x:12;y:96;width:parent.width-24;height:28
                    theme:notes.theme;typeface:notes.typeface;role:"muted";metric:theme.typeScale.footnote
                    text:deletedRow.modelData.daysLeft>=0?"Залишилось "+deletedRow.modelData.daysLeft+" днів":"Строк видалення невідомий"
                }
                SettingButton{
                    x:parent.width-342;y:48;width:132;height:48
                    theme:notes.theme;typeface:notes.typeface;label:"Відновити"
                    onClicked:notes.controller.restoreTrash(deletedRow.modelData.id)
                }
                SettingButton{
                    x:parent.width-206;y:48;width:198;height:48
                    theme:notes.theme;typeface:notes.typeface;label:"Видалити назавжди";role:"criticalFill"
                    Accessible.name:"Видалити назавжди"
                    onClicked:{notes.targetNote=deletedRow.modelData.id;notes.confirmation="delete"}
                }
            }
            SettingText{
                anchors.centerIn:parent;width:parent.width-24
                theme:notes.theme;typeface:notes.typeface;role:"muted";horizontalAlignment:Text.AlignHCenter
                text:"Немає видалених нотаток";visible:trashList.count===0&&!notes.controller.noteBusy
            }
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
                text: notes.confirmation === "clear" ? "Остаточно видалити показані нотатки з кошика?" :
                      notes.confirmation==="delete"?"Видалити цю нотатку назавжди?":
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
                label: notes.confirmation === "clear" ? "Очистити" : notes.confirmation==="delete"?"Видалити назавжди":"Перемістити"; role: "criticalFill"
                onClicked: {
                    if (notes.confirmation === "clear") notes.controller.clearTrash(notes.clearRevision)
                    else if(notes.confirmation==="delete")notes.controller.deleteTrash(notes.targetNote)
                    else notes.controller.trashNoteById(notes.targetNote)
                    notes.targetNote = ""
                    notes.confirmation = ""
                }
            }
        }
    }
}
