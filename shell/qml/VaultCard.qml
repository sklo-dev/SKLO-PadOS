// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Картка перегляду запису. Секрет приходить з моделі лише після «Показати»;
// «Копіювати» бере його в моделі й не заносить у вигляд.
Item {
    id: card
    objectName: "vaultCard"
    required property var theme
    required property var controller
    readonly property var record: controller.card
    readonly property bool isKey: record.kind === "key"
    readonly property bool revealed: record.secret !== undefined
    function back(){
        if(revealed){controller.hideSecret();return true}
        controller.closeCard()
        return true
    }
    function copy(field){controller.copy(record.kind, record.id, field)}

    // Вбудовані компоненти не бачать id цього файла: вигляд передається властивістю view.
    component Plate: Rectangle {
        id: plate
        required property var view
        default property alias content: inner.data
        width: parent ? parent.width : 0
        height: inner.height + 24
        radius: view.theme.radiusPanel
        color: view.theme.surface
        border.width: 1; border.color: view.theme.border
        Column { id: inner; x: 16; y: 12; width: parent.width-32; spacing: 8 }
    }
    component Caption: TnText {
        required property var view
        width: parent ? parent.width : 0
        theme: view.theme; color: view.theme.inkMuted; size: 14; weight: Font.DemiBold
    }
    component Value: Item {
        id: line
        required property var view
        property string text: ""
        property string copyName: ""
        property string field: ""
        width: parent ? parent.width : 0
        height: Math.max(48, shown.contentHeight)
        TnText {
            id: shown
            width: parent.width - (button.visible ? 140 : 0); anchors.verticalCenter: parent.verticalCenter
            theme: line.view.theme; mono: true; size: 17; text: line.text || "—"
            wrapMode: Text.WrapAnywhere; maximumLineCount: 3
        }
        TnButton {
            id: button
            objectName: line.copyName
            anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            width: 130; height: 48; theme: line.view.theme; kind: "alt"; label: "Копіювати"
            visible: line.text.length > 0; enabled: !line.view.controller.busy
            onClicked: line.view.copy(line.field)
        }
    }

    Flickable {
        anchors.fill: parent; clip: true
        contentWidth: width; contentHeight: column.height + 12
        boundsBehavior: Flickable.StopAtBounds
        onMovementStarted: card.controller.touch()
        Column {
            id: column
            width: card.width; spacing: 12
            Column {
                width: parent.width; spacing: 2
                TnText {
                    objectName: "vaultCardTitle"
                    width: parent.width; theme: card.theme; size: 22; weight: Font.Bold
                    text: card.record.title || ""
                }
                Caption {
                    view: card
                    text: (card.isKey ? "Ключ · " + (card.record.keyType || "") : "Пароль") +
                          (card.record.updated ? " · Оновлено: " + card.record.updated : "")
                }
            }
            Plate {
                view: card
                visible: !card.isKey
                Caption { view: card; text: "Логін" }
                Value { view: card; text: card.record.login || ""; field: "login"; copyName: "vaultCardCopyLogin" }
            }
            Plate {
                view: card
                border.color: card.theme.borderStrong
                Caption {
                    view: card
                    text: (card.isKey ? "Ключ" : "Пароль") + (card.revealed ? " (відкрито)" : " (приховано)")
                }
                TnText {
                    objectName: "vaultCardSecret"
                    width: parent.width; theme: card.theme; mono: true; size: card.isKey ? 15 : 20
                    weight: Font.DemiBold; wrapMode: Text.WrapAnywhere; elide: Text.ElideNone
                    text: card.revealed ? card.record.secret : card.record.hasSecret ? "••••••••••••••••" : "—"
                }
                Row {
                    width: parent.width; spacing: 8; visible: !!card.record.hasSecret
                    TnButton {
                        objectName: "vaultCardReveal"
                        width: (parent.width-8)/2; height: 52; theme: card.theme; kind: "soft"
                        label: card.revealed ? "Сховати" : "Показати"; enabled: !card.controller.busy
                        onClicked: card.revealed ? card.controller.hideSecret() : card.controller.revealSecret()
                    }
                    TnButton {
                        objectName: "vaultCardCopy"
                        width: (parent.width-8)/2; height: 52; theme: card.theme; kind: "primary"
                        label: "Копіювати"; enabled: !card.controller.busy
                        onClicked: card.copy("secret")
                    }
                }
                VaultStrength {
                    visible: !card.isKey && !!card.record.hasSecret
                    width: parent.width; theme: card.theme; score: card.record.strength || 0
                    textName: "vaultCardStrength"
                }
            }
            Plate {
                view: card
                visible: !card.isKey && !!card.record.url
                Caption { view: card; text: "Адреса" }
                Value { view: card; text: card.record.url || ""; field: "url"; copyName: "vaultCardCopyUrl" }
            }
            Plate {
                view: card
                Caption { view: card; text: "Нотатка" }
                TnText {
                    width: parent.width; theme: card.theme; size: 16; wrapMode: Text.Wrap; elide: Text.ElideNone
                    text: card.record.note || "Без нотатки"
                }
            }
            Row {
                width: parent.width; spacing: 8
                TnButton {
                    objectName: "vaultCardClose"
                    width: (parent.width-16)/3; height: 52; theme: card.theme; label: "До списку"
                    onClicked: card.controller.closeCard()
                }
                TnButton {
                    objectName: "vaultCardEdit"
                    width: (parent.width-16)/3; height: 52; theme: card.theme; kind: "primary"; label: "Редагувати"
                    enabled: !card.controller.busy
                    onClicked: card.controller.editEntry(card.record.kind, card.record.id)
                }
                TnButton {
                    objectName: "vaultCardTrash"
                    width: (parent.width-16)/3; height: 52; theme: card.theme; kind: "dangerSoft"; label: "У кошик"
                    enabled: !card.controller.busy
                    onClicked: card.controller.moveToTrash(card.record.kind, card.record.id)
                }
            }
        }
    }
}
