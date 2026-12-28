// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

FocusScope {
    id: menu
    objectName: "powerMenu"
    width: 768; height: 1024
    required property var theme
    required property string typeface
    required property var controller
    // Над відкритими «Паролі й ключі» тло суцільне: вміст не просвічує.
    property bool concealed: false
    Keys.onPressed: function(e) {
        if (e.key===Qt.Key_Back || e.key===Qt.Key_Escape) { controller.closeMenu();e.accepted=true }
    }
    Rectangle { objectName: "powerBackdrop"; anchors.fill: parent; color: menu.concealed ? menu.theme.canvasDeep : menu.theme.scrim }
    // Дотик повз картку закриває меню; під час виконання дії — лише поглинається.
    MouseArea { objectName: "powerOutside"; anchors.fill: parent; onClicked: menu.controller.closeMenu() }
    Rectangle {
        objectName: "powerCard"
        anchors.centerIn: parent
        width: 420; height: column.height + 48
        radius: menu.theme.radiusDialog
        color: menu.theme.surface
        border.width: 1; border.color: menu.theme.borderStrong
        MouseArea { anchors.fill: parent }  // проміжки картки нічого не роблять
        Column {
            id: column
            x: 24; y: 24; width: parent.width - 48; spacing: 12
            Text {
                objectName: "powerTitle"
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                textFormat: Text.PlainText
                text: menu.controller.menuRunning ? "Виконую…" : "Живлення"
                color: menu.theme.ink
                font.family: menu.theme.fontFamily; font.pixelSize: menu.theme.fontHeading; font.weight: Font.Bold
            }
            Text {
                width: parent.width; bottomPadding: 8
                horizontalAlignment: Text.AlignHCenter
                textFormat: Text.PlainText
                text: "Оберіть дію для планшета SKLO Pad"
                color: menu.theme.inkMuted
                font.family: menu.theme.fontFamily; font.pixelSize: menu.theme.fontSecondary
            }
            Repeater {
                model: [{id:"poweroff",label:"Вимкнути",glyph:"power"},
                        {id:"reboot",label:"Перезапустити",glyph:"restart"},
                        {id:"cancel",label:"Скасувати",glyph:""}]
                Rectangle {
                    id: button
                    required property var modelData
                    required property int index
                    readonly property string label: modelData.label
                    readonly property bool danger: modelData.id === "poweroff"
                    readonly property bool quiet: modelData.id === "cancel"
                    readonly property alias pressed: hit.pressed
                    readonly property color textColor: danger ? menu.theme.danger :
                        quiet ? menu.theme.inkMuted : menu.theme.ink
                    objectName: "powerMenu-"+modelData.id
                    width: column.width; height: quiet ? 48 : menu.theme.controlHeightLarge + 4
                    radius: menu.theme.radiusPanel
                    color: danger ? menu.theme.dangerSoft : quiet ? "transparent" : menu.theme.surfaceAlt
                    border.width: quiet ? 0 : 1
                    border.color: danger ? menu.theme.danger : menu.theme.border
                    enabled: !menu.controller.menuRunning
                    opacity: enabled ? 1 : .45
                    Rectangle {
                        anchors.fill: parent; radius: parent.radius
                        color: menu.theme.accentSoft; visible: button.pressed
                    }
                    Row {
                        anchors.centerIn: parent
                        spacing: 10
                        UiGlyph {
                            visible: button.modelData.glyph !== ""
                            anchors.verticalCenter: parent.verticalCenter
                            width: 20; name: button.modelData.glyph
                            ink: button.danger ? menu.theme.danger : menu.theme.accent
                        }
                        Text {
                            textFormat: Text.PlainText
                            text: button.label; color: button.textColor
                            font.family: menu.theme.fontFamily; font.pixelSize: menu.theme.fontBody; font.weight: Font.Bold
                        }
                    }
                    // Вибір апаратними кнопками гучності.
                    Rectangle {
                        objectName: "powerSelection-"+button.modelData.id
                        anchors.fill: parent; anchors.margins: -4
                        radius: button.radius + 4; color: "transparent"
                        border.width: 3; border.color: menu.theme.accent
                        visible: menu.controller.menuSelected===button.index
                    }
                    TapHandler {
                        id: hit
                        enabled: button.enabled
                        gesturePolicy: TapHandler.ReleaseWithinBounds
                        onTapped: menu.controller.menuAction(button.modelData.id)
                    }
                    Accessible.role: Accessible.Button
                    Accessible.name: label
                }
            }
            Text {
                width: parent.width; height: text === "" ? 0 : 40
                horizontalAlignment: Text.AlignHCenter
                textFormat: Text.PlainText; wrapMode: Text.Wrap
                text: menu.controller.menuError
                color: menu.theme.danger
                font.family: menu.theme.fontFamily; font.pixelSize: menu.theme.fontSecondary
            }
        }
    }
}
