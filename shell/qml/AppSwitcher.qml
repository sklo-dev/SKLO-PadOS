// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

FocusScope {
    id: menu
    objectName: "appSwitcher"
    width: 768; height: 1024
    required property var theme
    required property string typeface
    required property var controller
    required property real renderScale
    property var iconSources: ({})
    Keys.onPressed: function(e) {
        if (e.key === Qt.Key_Back || e.key === Qt.Key_Escape) {
            menu.controller.close(); e.accepted = true
        }
    }
    Rectangle { anchors.fill: parent; color: "#000000" }
    MouseArea { anchors.fill: parent; onClicked: menu.controller.close() }
    Item {
        anchors.centerIn: parent
        width: 608
        height: 128 + Math.max(100, Math.min(736, menu.controller.rows.length * 106 - 10))
        MouseArea { anchors.fill: parent }
        SettingText {
            x: 16; y: 0; width: 576; height: 60
            theme: menu.theme; typeface: menu.typeface
            metric: ({size: 36, line: 44, tracking: 0, weight: 600})
            color: "#FFFFFF"; horizontalAlignment: Text.AlignHCenter
            text: "Програми"
        }
        ListView {
            id: list
            objectName: "switcherList"
            x: 16; y: 76; width: 576
            height: Math.max(100, Math.min(736, menu.controller.rows.length * 106 - 10))
            model: menu.controller.rows
            clip: true; spacing: 10
            boundsBehavior: Flickable.StopAtBounds
            enabled: !menu.controller.busy
            delegate: Rectangle {
                id: row
                required property var modelData
                objectName: "switcherRow"
                width: list.width; height: 96; radius: 12
                color: "#FFFFFF"
                border.color: modelData.focused ? "#7FE2CC" : "#CBD5E1"
                border.width: modelData.focused ? 3 : 1
                Item {
                    width: parent.width - 80; height: parent.height
                    AppTile {
                        x: 12; y: 16; tileSize: 64; corner: tileSize*menu.theme.iconCornerFraction
                        tileKind: "app"; tileData: row.modelData
                        renderScale: menu.renderScale
                        externalSource: menu.iconSources["app:" + row.modelData.app_id] || ""
                        asyncAssets: menu.theme.asyncAssets
                    }
                    SettingText {
                        x: 92; y: row.modelData.slow ? 8 : 18
                        width: parent.width-104; height: row.modelData.slow ? 44 : 60
                        theme: menu.theme; typeface: menu.typeface
                        color: "#111827"
                        metric: menu.theme.typeScale.title1
                        text: row.modelData.name
                        wrapMode: Text.NoWrap; elide: Text.ElideRight
                    }
                    SettingText {
                        x: 92; y: 54; width: parent.width-104; height: 32
                        theme: menu.theme; typeface: menu.typeface
                        color: "#92400E"; metric: menu.theme.typeScale.subheadline
                        text: "Довше відкриватиметься"; visible: row.modelData.slow
                    }
                    TapHandler {
                        onTapped: menu.controller.select(row.modelData.app_id, row.modelData.conId, false)
                    }
                    Accessible.role: Accessible.Button
                    Accessible.name: row.modelData.name
                }
                SettingButton {
                    objectName: "switcherCloseWindow"
                    anchors.right: parent.right; anchors.rightMargin: 12
                    anchors.verticalCenter: parent.verticalCenter
                    width: 60; height: 68
                    theme: menu.theme; typeface: menu.typeface
                    label: "×"; textColor: "#B4232D"; metric: menu.theme.typeScale.largeTitle
                    Accessible.name: "Закрити " + row.modelData.name
                    onClicked: menu.controller.select(row.modelData.app_id, row.modelData.conId, true)
                }
            }
        }
        SettingText {
            x: 16; y: 76; width: 576; height: 100
            theme: menu.theme; typeface: menu.typeface
            color: "#FFFFFF"; horizontalAlignment: Text.AlignHCenter
            text: menu.controller.busy ? "Завантажую…" : "Немає відкритих програм"
            visible: list.count === 0
        }
        SettingText {
            x: 16; y: list.y+list.height; width: 576; height: 48
            theme: menu.theme; typeface: menu.typeface
            color: "#D1D5DB"; horizontalAlignment: Text.AlignHCenter
            text: menu.controller.error
        }
    }
}
