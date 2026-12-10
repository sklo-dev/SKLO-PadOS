// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: converter
    objectName: "converterProgram"
    required property var theme
    required property string typeface
    required property var controller
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    Component.onCompleted: controller.activate()
    Component.onDestruction: if (controller) controller.deactivate()
    property string chooser: ""
    property string query: ""
    readonly property bool currency: controller.category === "Валюти"
    function back() {
        if (amountHold.opened || searchHold.opened) { amountHold.dismiss(); searchHold.dismiss(); return true }
        if (chooser !== "") { chooser = ""; query = ""; keyboardHideRequested(); return true }
        if (amountField.activeFocus) { keyboardHideRequested(); return true }
        return false
    }
    function openChooser(kind) {
        keyboardHideRequested(); query = ""; chooser = kind
    }
    Column {
        anchors.fill: parent; spacing: 8
        enabled: converter.chooser === ""
        SettingButton {
            width: parent.width; height: 52; theme: converter.theme; typeface: converter.typeface
            label: converter.controller.category + "   ▾"; filled: true
            onClicked: converter.openChooser("category")
        }
        SettingText {
            width: parent.width; height: 28; theme: converter.theme; typeface: converter.typeface
            text: "Значення"; role: "muted"
        }
        Rectangle {
            width: parent.width; height: 64; radius: theme.cardRadius; color: theme.colorFor("card")
            border.color: theme.colorFor("line")
            TextInput {
                id: amountField; property string keyboardPurpose: "number"; property string keyboardEnter: "Готово"
                objectName: "converterAmount"
                anchors.fill: parent; padding: 16
                color: converter.theme.colorFor("primary"); font.family: converter.typeface; font.pixelSize: 32
                verticalAlignment: TextInput.AlignVCenter; clip: true; maximumLength: 96
                activeFocusOnTab: false; selectByMouse: true; inputMethodHints: Qt.ImhFormattedNumbersOnly
                text: converter.controller.amount
                onTextEdited: converter.controller.setAmount(text)
                onAccepted: converter.keyboardHideRequested()
                TextHold { id: amountHold; field: amountField; host: converter; theme: converter.theme; typeface: converter.typeface; onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { converter.keyboardRequested(field,purpose,enterLabel,terminalTarget) } }
            }
        }
        Row {
            width: parent.width; spacing: 12
            SettingButton {
                width: (parent.width - 96) / 2; height: 64; theme: converter.theme; typeface: converter.typeface
                objectName: "converterSource"; filled: true
                label: converter.controller.source + "   ▾"
                onClicked: converter.openChooser("source")
            }
            SettingButton {
                width: 72; height: 64; theme: converter.theme; typeface: converter.typeface
                objectName: "converterSwap"; label: "⇄"; metric: theme.typeScale.title1
                onClicked: { converter.keyboardHideRequested(); converter.controller.swap() }
                Accessible.name: "Поміняти одиниці місцями"
            }
            SettingButton {
                width: (parent.width - 96) / 2; height: 64; theme: converter.theme; typeface: converter.typeface
                objectName: "converterTarget"; filled: true
                label: converter.controller.target + "   ▾"
                onClicked: converter.openChooser("target")
            }
        }
        Rectangle {
            width: parent.width; height: 108; radius: theme.cardRadius; color: theme.colorFor("card")
            SettingText {
                x: 16; y: 8; width: parent.width - 32; height: 32
                theme: converter.theme; typeface: converter.typeface; text: "Результат · " + converter.controller.target
                role: "muted"
            }
            SettingText {
                objectName: "converterResult"
                x: 16; y: 40; width: parent.width - 32; height: 60
                theme: converter.theme; typeface: converter.typeface; metric: theme.typeScale.title1
                text: converter.controller.result || "—"; wrapMode: Text.WrapAnywhere; maximumLineCount: 2
            }
        }
        SettingText {
            width: parent.width; height: 44; theme: converter.theme; typeface: converter.typeface
            text: converter.controller.error; role: "criticalFill"; visible: !!text; maximumLineCount: 2
        }
        Row {
            width: parent.width; spacing: 8; visible: converter.currency
            SettingText {
                width: parent.width - 144; height: 48; theme: converter.theme; typeface: converter.typeface
                objectName: "converterPrimaryCurrency"
                text: converter.controller.primaryCurrency; role: "muted"; elide: Text.ElideRight
                maximumLineCount: 2
            }
            SettingButton {
                width: 136; height: 48; theme: converter.theme; typeface: converter.typeface
                objectName: "converterUpdateRates"
                label: "Оновити"; filled: true; enabled: !converter.controller.busy
                onClicked: converter.controller.updateRates()
            }
        }
        SettingText {
            width: parent.width; height: 58; theme: converter.theme; typeface: converter.typeface
            objectName: "converterRateStatus"
            text: converter.controller.rateStatus; role: "muted"; visible: converter.currency
            metric: theme.typeScale.footnote; maximumLineCount: 3; elide: Text.ElideRight
        }
        SettingText {
            width: parent.width; height: 44; theme: converter.theme; typeface: converter.typeface
            text: converter.controller.rateWarning; role: "muted"; visible: converter.currency && !!text
            metric: theme.typeScale.footnote; maximumLineCount: 2; elide: Text.ElideRight
        }
        SettingText {
            width: parent.width; height: 44; theme: converter.theme; typeface: converter.typeface
            text: "У банку чи обміннику курс може відрізнятися на 1–3 % або більше."; role: "muted"; visible: converter.currency
            metric: theme.typeScale.footnote; maximumLineCount: 2
        }
    }
    Rectangle {
        id: selector
        anchors.fill: parent; z: 2; visible: converter.chooser !== ""
        color: converter.theme.colorFor("backdrop"); radius: converter.theme.cardRadius
        SettingText {
            x: 12; y: 0; width: parent.width - 164; height: 52
            theme: converter.theme; typeface: converter.typeface; metric: theme.typeScale.title2
            text: converter.chooser === "category" ? "Категорія" : "Одиниця"
        }
        SettingButton {
            x: parent.width - 144; y: 0; width: 132; height: 52
            theme: converter.theme; typeface: converter.typeface; label: "Готово"
            onClicked: converter.back()
        }
        Rectangle {
            x: 0; y: 64; width: parent.width; height: 56; radius: 12
            color: theme.colorFor("card"); border.color: theme.colorFor("line")
            visible: converter.currency && converter.chooser !== "category"
            TextInput {
                id: search; property string keyboardPurpose: "search"; property string keyboardEnter: "Шукати"
                objectName: "converterCurrencySearch"
                anchors.fill: parent; padding: 12
                color: converter.theme.colorFor("primary"); font.family: converter.typeface; font.pixelSize: 24
                clip: true; activeFocusOnTab: false; maximumLength: 120; selectByMouse: true
                text: converter.query
                onTextEdited: converter.query = text
                TextHold { id: searchHold; field: search; host: converter; theme: converter.theme; typeface: converter.typeface; onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { converter.keyboardRequested(field,purpose,enterLabel,terminalTarget) } }
                SettingText {
                    anchors.fill: parent; anchors.margins: 12; theme: converter.theme; typeface: converter.typeface
                    text: "Пошук за кодом або назвою"; role: "muted"; visible: !search.text && !search.activeFocus
                }
            }
        }
        ListView {
            id: options
            objectName: "converterChoices"
            x: 0; y: converter.currency && converter.chooser !== "category" ? 132 : 64
            width: parent.width; height: parent.height - y
            clip: true; spacing: 6; reuseItems: true; cacheBuffer: 0
            model: (converter.chooser === "category" ? converter.controller.categories : converter.controller.units)
                .filter(row => row.label.toLowerCase().includes(converter.query.toLowerCase()))
            delegate: SettingButton {
                required property var modelData
                width: options.width; height: 60; theme: converter.theme; typeface: converter.typeface
                label: modelData.label; elide: Text.ElideRight; filled: modelData.key === (converter.chooser === "category" ? converter.controller.category :
                    converter.chooser === "source" ? converter.controller.source : converter.controller.target)
                onClicked: {
                    if (converter.chooser === "category") converter.controller.setCategory(modelData.key)
                    else converter.controller.setUnit(converter.chooser, modelData.key)
                    converter.back()
                }
            }
        }
        SettingText {
            objectName: "converterNoResults"
            anchors.centerIn: parent; width: parent.width - 24; height: 80
            theme: converter.theme; typeface: converter.typeface; role: "muted"
            horizontalAlignment: Text.AlignHCenter; visible: options.count === 0
            text: "Немає результатів"
        }
    }
}
