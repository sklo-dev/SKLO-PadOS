// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Прокрутна форма: активне поле лишається видимим, коли відкривається клавіатура.
Flickable {
    id: form
    default property alias rows: column.data
    property alias spacing: column.spacing
    contentWidth: width
    contentHeight: column.height + 12
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    function reveal() {
        const item = form.Window.activeFocusItem
        let parent = item
        while (parent && parent !== column) parent = parent.parent
        if (!parent || !form.visible) return
        const top = item.mapToItem(column, 0, 0).y
        if (top - 8 < contentY) contentY = Math.max(0, top - 8)
        else if (top + item.height + 8 > contentY + height) contentY = Math.max(0, top + item.height + 8 - height)
    }
    onHeightChanged: Qt.callLater(reveal)
    Connections {
        target: form.Window.window
        function onActiveFocusItemChanged() { Qt.callLater(form.reveal) }
    }
    Column { id: column; width: form.width; spacing: 12 }
}
