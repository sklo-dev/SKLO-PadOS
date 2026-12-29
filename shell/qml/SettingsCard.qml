// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Підписана картка зі стовпцем вмісту та приміткою під нею.
Column {
    id: card
    required property var theme
    property string title: ""
    property string note: ""
    default property alias content: inner.data
    width: parent ? parent.width : 720
    spacing: 8
    TnText {
        visible: text.length>0
        x: 8; width: parent.width-16; wrapMode: Text.Wrap
        theme: card.theme; size: 14; weight: Font.DemiBold; color: card.theme.inkMuted
        text: card.title
    }
    Rectangle {
        width: parent.width; height: inner.height+28
        radius: card.theme.radiusLarge
        color: card.theme.surface
        border.width: 1; border.color: card.theme.border
        Column { id: inner; x: 16; y: 14; width: parent.width-32; spacing: 10 }
    }
    TnText {
        visible: text.length>0
        x: 8; width: parent.width-16; wrapMode: Text.Wrap
        theme: card.theme; size: 14; color: card.theme.inkMuted
        text: card.note
    }
}
