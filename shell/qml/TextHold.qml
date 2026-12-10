// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// A passive handler cooperates with the field's own pointer/IME handling.
Item {
    id: hold
    anchors.fill: parent
    required property Item field
    required property Item host
    required property var theme
    required property string typeface
    property bool sensitive: false
    property bool opened: false
    property point menuPoint: Qt.point(0, 0)
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    function dismiss() { opened = false }
    Component.onCompleted: if (typeof shellKeyboardBridge !== "undefined" && shellKeyboardBridge) shellKeyboardBridge.disableIme(field)
    onVisibleChanged: if (!visible) dismiss()
    onEnabledChanged: if (!enabled) dismiss()
    Connections {
        target: hold.field
        function onActiveFocusChanged() {
            if (!hold.field.activeFocus) hold.dismiss()
            else if(typeof shellKeyboardBridge!=="undefined"&&shellKeyboardBridge)shellKeyboardBridge.disableIme(hold.field)
        }
    }
    TapHandler {
        id: tap
        // Observe the press before the field processes it. The passive grab
        // leaves native mouse selection and scrolling intact.
        parent: hold.field
        gesturePolicy: TapHandler.DragThreshold
        longPressThreshold: 0.5
        property bool held: false
        property int selectionAnchor: 0
        property int selectionCursor: 0
        onPressedChanged: if (pressed) {
            held = false
            selectionCursor = hold.field.cursorPosition
            selectionAnchor = selectionCursor === hold.field.selectionStart ?
                hold.field.selectionEnd : hold.field.selectionStart
        }
        onLongPressed: {
            held = true
            hold.field.forceActiveFocus()
            if (selectionAnchor !== selectionCursor) {
                hold.field.select(selectionAnchor, selectionCursor)
            } else if (hold.field.selectionStart === hold.field.selectionEnd) {
                hold.field.cursorPosition = hold.field.positionAt(point.position.x, point.position.y)
                if (!hold.sensitive) hold.field.selectWord()
            }
            hold.menuPoint = hold.field.mapToItem(hold.host, point.position.x, point.position.y)
            hold.opened = true
        }
        onTapped: function(eventPoint, button) {
            if (!held) {
                hold.field.forceActiveFocus()
                if (tap.tapCount === 1 && button === Qt.NoButton) {
                    hold.field.deselect()
                    hold.field.cursorPosition = hold.field.positionAt(eventPoint.position.x, eventPoint.position.y)
                }
                if (!hold.field.readOnly) hold.keyboardRequested(hold.field,hold.field.keyboardPurpose||"text",hold.field.keyboardEnter||"",null)
            }
        }
        onDoubleTapped: function(eventPoint, button) {
            if (!held && !hold.sensitive && button === Qt.NoButton) {
                hold.field.cursorPosition = hold.field.positionAt(eventPoint.position.x, eventPoint.position.y)
                hold.field.selectWord()
            }
        }
    }
    Loader {
        parent: hold.host
        anchors.fill: parent
        z: 20
        active: hold.opened && hold.visible && hold.enabled
        sourceComponent: DockContextMenu {
            objectName: "textContextMenu"
            takeFocus: false
            title: "Текст"
            theme: hold.theme; typeface: hold.typeface
            anchorX: hold.menuPoint.x
            bottomLimit: Math.min(height - 8, Math.max(290, hold.menuPoint.y + 265))
            readonly property bool selected: hold.field.selectionStart !== hold.field.selectionEnd
            rows: [
                {action:"all",label:"Виділити все",enabled:hold.field.text.length > 0,conId:""},
                {action:"copy",label:"Копіювати",enabled:selected && !hold.sensitive,conId:""},
                {action:"paste",label:"Вставити",enabled:!hold.field.readOnly && hold.field.canPaste,conId:""},
                {action:"cut",label:"Вирізати",enabled:selected && !hold.sensitive && !hold.field.readOnly,conId:""}
            ]
            onDismissed: hold.dismiss()
            onChosen: function(action, conId) {
                hold.field.forceActiveFocus()
                if (action === "all") {
                    hold.field.selectAll()
                    return
                }
                if (action === "copy") hold.field.copy()
                else if (action === "paste") hold.field.paste()
                else if (action === "cut") hold.field.cut()
                hold.dismiss()
            }
        }
    }
}
