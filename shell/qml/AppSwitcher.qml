// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Перемикач у вигляді Dock: значки відкритих вікон унизу, без мініатюр.
FocusScope {
    id: menu
    objectName: "appSwitcher"
    width: 768; height: 1024
    required property var theme
    required property string typeface
    required property var controller
    required property real renderScale
    property var iconSources: ({})
    // Над відкритими «Паролі й ключі» тло суцільне: вміст не просвічує.
    property bool concealed: false
    Keys.onPressed: function(e) {
        if (e.key === Qt.Key_Back || e.key === Qt.Key_Escape) {
            menu.controller.close(); e.accepted = true
        }
    }
    component Label: Text {
        textFormat: Text.PlainText
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
        font.family: menu.theme.fontFamily
        font.pixelSize: menu.theme.fontCaption
        color: menu.theme.ink
    }
    Rectangle { objectName: "switcherBackdrop"; anchors.fill: parent; color: menu.concealed ? menu.theme.canvasDeep : menu.theme.scrim }
    MouseArea { objectName: "switcherOutside"; anchors.fill: parent; onClicked: menu.controller.close() }
    Rectangle {
        id: panel
        objectName: "switcherPanel"
        readonly property int columns: 6
        readonly property int rowCount: Math.max(1, Math.ceil(menu.controller.rows.length / columns))
        readonly property real listHeight: Math.min(rowCount, 4) * list.cellHeight
        x: (parent.width-width)/2
        y: parent.height - menu.theme.gestureInset - height
        width: 6*112 + 32
        height: 80 + listHeight + errorText.height + 12
        radius: 24
        color: menu.theme.surface
        border.width: 1; border.color: menu.theme.borderStrong
        MouseArea { anchors.fill: parent }
        Label {
            x: 16; y: 14; width: parent.width-32; height: 26
            text: "Програми"
            font.pixelSize: menu.theme.fontSubtitle; font.weight: Font.Bold
        }
        Label {
            x: 16; y: 44; width: parent.width-32; height: 20
            text: "Відкриті вікна · довга позначка — активне"
            color: menu.theme.inkMuted
        }
        GridView {
            id: list
            objectName: "switcherList"
            // Неповний ряд лишається по центру.
            readonly property int shownColumns: Math.max(1, Math.min(panel.columns, count))
            x: (parent.width - width)/2; y: 72
            width: shownColumns * cellWidth; height: panel.listHeight
            cellWidth: 112; cellHeight: 176
            model: menu.controller.rows
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            enabled: !menu.controller.busy
            delegate: Item {
                id: row
                required property var modelData
                objectName: "switcherRow"
                width: list.cellWidth; height: list.cellHeight
                Item {
                    objectName: "switcherSelect"
                    y: menu.theme.touchTarget; width: parent.width; height: parent.height - y
                    Rectangle {
                        anchors.fill: parent; radius: menu.theme.radiusPanel
                        color: menu.theme.accentSoft; visible: tap.pressed
                    }
                    Rectangle {
                        visible: row.modelData.focused === true
                        x: icon.x-3; y: icon.y-3; width: icon.width+6; height: width
                        radius: icon.corner+3; color: "transparent"
                        border.width: 2; border.color: menu.theme.accent
                    }
                    AppTile {
                        id: icon
                        x: (parent.width-width)/2; y: 4; tileSize: 56; corner: tileSize*0.25
                        framed: true
                        tileKind: "app"; tileData: row.modelData
                        renderScale: menu.renderScale
                        externalSource: menu.iconSources["app:" + row.modelData.app_id] || ""
                        asyncAssets: menu.theme.asyncAssets
                    }
                    Rectangle {
                        objectName: "switcherDot"
                        x: (parent.width-width)/2; y: 66
                        width: row.modelData.focused === true ? 16 : 6; height: 6; radius: 3
                        color: row.modelData.slow ? menu.theme.warning : menu.theme.accent
                    }
                    Label {
                        x: 4; y: 76; width: parent.width-8; height: 18
                        text: row.modelData.name
                        font.weight: Font.DemiBold
                    }
                    Label {
                        x: 2; y: 94; width: parent.width-4; height: 34
                        visible: !!row.modelData.slow
                        text: "Довше відкриватиметься"
                        wrapMode: Text.WordWrap; maximumLineCount: 2
                        font.pixelSize: menu.theme.fontBadge; color: menu.theme.warning
                    }
                    TapHandler {
                        gesturePolicy: TapHandler.ReleaseWithinBounds
                        id: tap
                        onTapped: menu.controller.select(row.modelData.app_id, row.modelData.conId, false)
                    }
                    Accessible.role: Accessible.Button
                    Accessible.name: row.modelData.name
                }
                // Окремий ряд над значком: закриття не накриває перехід.
                Item {
                    objectName: "switcherCloseWindow"
                    x: parent.width - width - 4
                    width: menu.theme.touchTarget; height: menu.theme.touchTarget
                    Rectangle {
                        anchors.centerIn: parent; anchors.verticalCenterOffset: 6
                        width: 28; height: 28; radius: 14
                        color: closeTap.pressed ? menu.theme.dangerSoft : menu.theme.surfaceRaised
                        border.width: 1; border.color: menu.theme.borderStrong
                        UiGlyph { anchors.centerIn: parent; width: 16; name: "close"; stroke: 3; ink: menu.theme.danger }
                    }
                    TapHandler {
                        id: closeTap
                        gesturePolicy: TapHandler.ReleaseWithinBounds
                        onTapped: menu.controller.select(row.modelData.app_id, row.modelData.conId, true)
                    }
                    Accessible.role: Accessible.Button
                    Accessible.name: "Закрити " + row.modelData.name
                }
            }
        }
        Label {
            x: 16; y: 72; width: parent.width-32; height: panel.listHeight
            verticalAlignment: Text.AlignVCenter
            font.pixelSize: menu.theme.fontBody; color: menu.theme.inkMuted
            text: menu.controller.busy ? "Завантажую…" : "Немає відкритих програм"
            visible: list.count === 0
        }
        Label {
            id: errorText
            x: 16; y: 72 + panel.listHeight + 4; width: parent.width-32
            height: text === "" ? 0 : 28
            color: menu.theme.danger
            text: menu.controller.error
        }
    }
}
