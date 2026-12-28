// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Flickable {
    id: list
    required property var theme
    required property var groups
    required property bool busy
    property string highlight: ""
    signal activated(var entry)
    signal toggled(var entry,bool value)
    signal extraActivated(var entry)
    contentWidth: width
    contentHeight: body.height+8
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ListModel { id: sections }
    onGroupsChanged: syncGroups()
    Component.onCompleted: syncGroups()

    function syncGroups() {
        if (!sections || !groups) return
        for (let i = 0; i < groups.length; ++i) {
            const group = groups[i]
            const note = group.note || ""
            if (i === sections.count) sections.append({title: group.title, note: note, entries: []})
            else {
                if (sections.get(i).title !== group.title) sections.setProperty(i, "title", group.title)
                if (sections.get(i).note !== note) sections.setProperty(i, "note", note)
            }
            syncRows(sections.get(i).entries, group.rows)
        }
        if (sections.count > groups.length) sections.remove(groups.length, sections.count - groups.length)
    }

    function syncRows(entries, rows) {
        for (let i = 0; i < rows.length; ++i) {
            const row = rows[i]
            // A string role keeps the optional fields of each row together.
            const entry = JSON.stringify(row)
            let existing = i
            while (existing < entries.count && entries.get(existing).rowId !== row.id) ++existing
            if (existing === entries.count) {
                entries.insert(i, {rowId: row.id, entryJson: entry})
            } else {
                if (existing !== i) entries.move(existing, i, 1)
                if (entries.get(i).entryJson !== entry) entries.setProperty(i, "entryJson", entry)
            }
        }
        if (entries.count > rows.length) entries.remove(rows.length, entries.count - rows.length)
    }

    Column {
        id: body
        width: list.width
        spacing: 16
        Repeater {
            model: sections
            Column {
                id: group
                required property string title
                required property string note
                required property var entries
                width: body.width
                spacing: 8
                TnText {
                    visible: text.length>0
                    x: 8; width: parent.width-16; wrapMode: Text.Wrap
                    text: group.title
                    theme: list.theme; size: 14; weight: Font.DemiBold; color: list.theme.inkMuted
                }
                Rectangle {
                    width: parent.width; height: rows.height
                    radius: list.theme.radiusLarge
                    color: list.theme.surface
                    border.width: 1; border.color: list.theme.border
                    Column {
                        id: rows
                        width: parent.width
                        Repeater {
                            model: group.entries
                            SettingsRow {
                                required property int index
                                required property string entryJson
                                spec: JSON.parse(entryJson)
                                theme: list.theme; busy: list.busy
                                marked: list.highlight !== "" && list.highlight === objectName
                                divider: index<group.entries.count-1
                                onActivated: function(entry) { list.activated(entry) }
                                onToggled: function(entry,value) { list.toggled(entry,value) }
                                onExtraActivated: function(entry) { list.extraActivated(entry) }
                            }
                        }
                    }
                }
                TnText {
                    visible: text.length>0
                    x: 8; width: parent.width-16; wrapMode: Text.Wrap
                    text: group.note
                    theme: list.theme; size: 14; color: list.theme.inkMuted
                }
            }
        }
    }
}
