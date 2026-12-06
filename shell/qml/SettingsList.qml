// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Flickable {
    id: list
    required property var theme
    required property string typeface
    required property var groups
    required property bool busy
    signal activated(var entry)
    signal toggled(var entry,bool value)
    signal extraActivated(var entry)
    contentWidth: width
    contentHeight: body.height
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    Column {
        id: body
        width: list.width
        spacing: 20
        Repeater {
            model: list.groups
            Column {
                id: group
                required property var modelData
                width: body.width
                spacing: 8
                SettingText {
                    visible: text.length>0
                    x: 16; width: parent.width-32
                    text: group.modelData.title || ""
                    theme: list.theme; typeface: list.typeface
                    metric: theme.typeScale.footnote; role: "muted"
                }
                Rectangle {
                    width: parent.width; height: rows.height
                    radius: 16
                    color: list.theme.colorFor("card")
                    border.width: 1; border.color: list.theme.colorFor("line")
                    Column {
                        id: rows
                        width: parent.width
                        Repeater {
                            model: group.modelData.rows
                            SettingRow {
                                required property int index
                                required property var modelData
                                spec: modelData
                                theme: list.theme; typeface: list.typeface; busy: list.busy
                                divider: index<group.modelData.rows.length-1
                                onActivated: function(entry) { list.activated(entry) }
                                onToggled: function(entry,value) { list.toggled(entry,value) }
                                onExtraActivated: function(entry) { list.extraActivated(entry) }
                            }
                        }
                    }
                }
            }
        }
    }
}
