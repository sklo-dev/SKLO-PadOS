// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 768; height: 1024
    required property var settings
    required property var theme
    required property var live
    readonly property var type: theme.typeScale
    SvgLabel {
        objectName: "homeDate"
        anchorX: 384; baselineY: 112; metric: panel.type.title2; centered: true
        color: panel.theme.colorFor("date"); typeface: panel.settings.font
        text: panel.live.date === undefined ? "" : panel.live.date
    }
}
