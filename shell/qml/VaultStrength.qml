// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Чотири сегменти надійності пароля (оцінка 0–4 з vault_store.password_strength).
Column {
    id: meter
    required property var theme
    property int score: 0
    property string textName: ""
    spacing: 6
    Row {
        width: parent.width; spacing: 6
        Repeater {
            model: 4
            Rectangle {
                required property int index
                width: (meter.width-18)/4; height: 6; radius: 3
                color: index >= meter.score ? meter.theme.surfaceAlt
                    : meter.score <= 1 ? meter.theme.danger : meter.score === 2 ? meter.theme.warning : meter.theme.accent
            }
        }
    }
    TnText {
        objectName: meter.textName
        width: parent.width; height: 22
        theme: meter.theme; color: meter.theme.inkMuted; size: 14
        text: "Оцінка сили: "+["низька","низька","середня","добра","висока"][meter.score]
    }
}
