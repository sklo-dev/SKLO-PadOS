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
    property bool copied: false
    readonly property bool currency: controller.category === "Валюти"
    readonly property real margin: theme.screenMargin
    readonly property real inner: width - 2 * margin
    function back() {
        if (amountHold.opened || searchHold.opened) { amountHold.dismiss(); searchHold.dismiss(); return true }
        if (chooser !== "") { chooser = ""; query = ""; keyboardHideRequested(); return true }
        if (amountField.activeFocus) { keyboardHideRequested(); return true }
        return false
    }
    function openChooser(kind) {
        keyboardHideRequested(); query = ""; chooser = kind
    }
    function pressKey(key) {
        keyboardHideRequested()
        const value = controller.amount
        let next = value
        if (key === "AC") next = "0"
        else if (key === "⌫") next = value.slice(0, -1)
        else if (key === "±") next = value.startsWith("-") ? value.slice(1) : "-" + value
        else if (key === ".") {
            if (/[.,eE]/.test(value)) return
            next = value === "" || value === "-" ? value + "0." : value + "."
        } else if (value === "0" || value === "-0") {
            next = value.slice(0, -1) + (key === "00" ? "0" : key)
        } else next = value + key
        controller.setAmount(next)
    }
    Timer { id: copiedTimer; interval: 1400; onTriggered: converter.copied = false }

    component Caption: Text {
        color: converter.theme.inkMuted
        font.family: converter.theme.fontFamily
        font.pixelSize: converter.theme.fontSecondary
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
    }
    component UnitHeader: Item {
        id: header
        property string title: ""
        property string which: "source"
        property string unit: ""
        width: parent ? parent.width : 0
        height: converter.currency ? 44 : Math.max(44, chips.height)
        Caption {
            width: converter.currency ? parent.width - pick.width - 8 : 100
            height: 44; verticalAlignment: Text.AlignVCenter
            text: header.title; font.weight: Font.DemiBold
        }
        ToolKey {
            id: pick
            objectName: header.which === "source" ? "converterSource" : "converterTarget"
            visible: converter.currency
            anchors.right: parent.right
            width: Math.min(280, Math.max(160, implicitWidth))
            theme: converter.theme; variant: "soft"
            label: header.unit + "  ▾"
            onClicked: converter.openChooser(header.which)
        }
        Flow {
            id: chips
            visible: !converter.currency
            x: 100; width: parent.width - x; spacing: 4
            layoutDirection: Qt.RightToLeft
            Repeater {
                // Праворуч ліворуч: зворотний порядок зберігає звичну послідовність.
                model: converter.currency ? [] : converter.controller.units.slice().reverse()
                ToolKey {
                    required property var modelData
                    objectName: "converterUnit-" + header.which + "-" + modelData.key
                    theme: converter.theme
                    variant: modelData.key === header.unit ? "soft" : "ghost"
                    ink: modelData.key === header.unit ? converter.theme.accent : converter.theme.inkMuted
                    fontSize: converter.theme.fontSecondary
                    label: modelData.label
                    onClicked: {
                        converter.keyboardHideRequested()
                        converter.controller.setUnit(header.which, modelData.key)
                    }
                }
            }
        }
    }

    Item {
        anchors.fill: parent
        enabled: converter.chooser === ""
        Column {
            id: body
            x: converter.margin; y: 12; width: converter.inner; spacing: 8
            Item {
                width: parent.width; height: 58
                Text {
                    height: 36; verticalAlignment: Text.AlignVCenter
                    text: "Конвертер"; color: converter.theme.ink
                    font.family: converter.theme.fontFamily
                    font.pixelSize: converter.theme.fontDisplay; font.weight: Font.Bold
                }
                Caption {
                    objectName: "converterPrimaryCurrency"
                    y: 38; width: parent.width; height: 20; wrapMode: Text.NoWrap; elide: Text.ElideRight
                    text: converter.currency ? converter.controller.primaryCurrency : "Миттєвий перерахунок величин офлайн"
                }
            }
            Rectangle {
                width: parent.width; height: tabs.height + 12; radius: converter.theme.radiusPanel
                color: converter.theme.surfaceAlt; border.width: 1; border.color: converter.theme.border
                Flow {
                    id: tabs
                    x: 6; y: 6; width: parent.width - 12; spacing: 4
                    Repeater {
                        model: converter.controller.categories
                        ToolKey {
                            required property var modelData
                            readonly property bool current: modelData.key === converter.controller.category
                            objectName: "converterCategory-" + modelData.key
                            width: Math.floor((tabs.width - 16) / 5)
                            theme: converter.theme; variant: current ? "primary" : "ghost"
                            ink: current ? converter.theme.accentInk : converter.theme.inkMuted
                            fontSize: converter.theme.fontSecondary
                            label: modelData.label
                            onClicked: { converter.keyboardHideRequested(); converter.controller.setCategory(modelData.key) }
                        }
                    }
                }
            }
            Rectangle {
                width: parent.width; height: sourceColumn.height + 20; radius: converter.theme.radiusPanel
                color: converter.theme.surface; border.width: 1; border.color: converter.theme.borderStrong
                Column {
                    id: sourceColumn
                    x: 16; y: 10; width: parent.width - 32; spacing: 4
                    UnitHeader { title: "Значення"; which: "source"; unit: converter.controller.source }
                    Row {
                        width: parent.width; spacing: 8
                        TextInput {
                            id: amountField
                            property string keyboardPurpose: "number"
                            property string keyboardEnter: "Готово"
                            objectName: "converterAmount"
                            width: parent.width - sourceSymbol.width - 8; height: 52
                            color: converter.theme.ink
                            selectionColor: converter.theme.accent
                            selectedTextColor: converter.theme.accentInk
                            font.family: converter.theme.monoFamily; font.pixelSize: 36; font.weight: Font.Bold
                            verticalAlignment: TextInput.AlignVCenter; clip: true; maximumLength: 96
                            activeFocusOnTab: false; selectByMouse: true; inputMethodHints: Qt.ImhFormattedNumbersOnly
                            text: converter.controller.amount
                            onTextEdited: converter.controller.setAmount(text)
                            onAccepted: converter.keyboardHideRequested()
                            TextHold { id: amountHold; field: amountField; host: converter; theme: converter.theme; typeface: converter.typeface; onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { converter.keyboardRequested(field,purpose,enterLabel,terminalTarget) } }
                        }
                        Caption {
                            id: sourceSymbol
                            height: 52; verticalAlignment: Text.AlignVCenter; wrapMode: Text.NoWrap
                            text: converter.controller.source; font.pixelSize: converter.theme.fontTitle
                        }
                    }
                }
            }
            Item {
                width: parent.width; height: 44
                Caption {
                    objectName: "converterRateLine"
                    width: parent.width - swap.width - 12; height: 44
                    verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight; maximumLineCount: 2
                    font.family: converter.theme.monoFamily
                    text: converter.controller.rateLine
                }
                ToolKey {
                    id: swap
                    objectName: "converterSwap"
                    anchors.right: parent.right; width: 144
                    theme: converter.theme; ink: converter.theme.accent
                    label: "⇄  Поміняти"
                    accessibleName: "Поміняти одиниці місцями"
                    onClicked: { converter.keyboardHideRequested(); converter.controller.swap() }
                }
            }
            Rectangle {
                width: parent.width; height: targetColumn.height + 20; radius: converter.theme.radiusPanel
                color: converter.theme.surfaceAlt; border.width: 1; border.color: converter.theme.border
                Column {
                    id: targetColumn
                    x: 16; y: 10; width: parent.width - 32; spacing: 4
                    UnitHeader { title: "Результат"; which: "target"; unit: converter.controller.target }
                    Row {
                        width: parent.width; spacing: 8
                        Text {
                            objectName: "converterResult"
                            width: parent.width - targetSymbol.width - copy.width - 16; height: 52
                            text: converter.controller.result || "—"; textFormat: Text.PlainText
                            color: converter.theme.accent
                            font.family: converter.theme.monoFamily; font.pixelSize: 36; font.weight: Font.Bold
                            fontSizeMode: Text.Fit; minimumPixelSize: 14
                            wrapMode: Text.WrapAnywhere; verticalAlignment: Text.AlignVCenter
                        }
                        Caption {
                            id: targetSymbol
                            height: 52; verticalAlignment: Text.AlignVCenter; wrapMode: Text.NoWrap
                            text: converter.controller.target; font.pixelSize: converter.theme.fontTitle
                        }
                        ToolKey {
                            id: copy
                            objectName: "converterCopy"
                            y: 4; width: 124
                            theme: converter.theme; variant: "ghost"; fontSize: converter.theme.fontSecondary
                            label: converter.copied ? "Скопійовано" : "Копіювати"
                            accessibleName: "Копіювати результат"
                            enabled: !!converter.controller.result
                            onClicked: if (converter.controller.copyResult()) { converter.copied = true; copiedTimer.restart() }
                        }
                    }
                }
            }
            Flow {
                width: parent.width; spacing: 6
                visible: equivalents.count > 0
                Caption { height: 44; verticalAlignment: Text.AlignVCenter; text: "Також:"; color: converter.theme.inkSubtle }
                Repeater {
                    id: equivalents
                    model: converter.controller.equivalents
                    ToolKey {
                        required property var modelData
                        objectName: "converterEquivalent"
                        width: Math.min(implicitWidth, 208)
                        theme: converter.theme; variant: "ghost"; ink: converter.theme.ink
                        fontSize: converter.theme.fontSecondary
                        label: modelData.value + " " + modelData.key
                        onClicked: converter.controller.setUnit("target", modelData.key)
                    }
                }
            }
            Caption {
                width: parent.width; visible: !!text; color: converter.theme.danger
                maximumLineCount: 2; elide: Text.ElideRight
                text: converter.controller.error
            }
            Column {
                width: parent.width; spacing: 4; visible: converter.currency
                Row {
                    width: parent.width; spacing: 12
                    Caption {
                        objectName: "converterRateStatus"
                        width: parent.width - 148; height: Math.max(44, implicitHeight)
                        verticalAlignment: Text.AlignVCenter; maximumLineCount: 3; elide: Text.ElideRight
                        font.pixelSize: converter.theme.fontCaption
                        text: converter.controller.rateStatus
                    }
                    ToolKey {
                        objectName: "converterUpdateRates"
                        width: 136; theme: converter.theme; ink: converter.theme.accent
                        label: "Оновити"; enabled: !converter.controller.busy
                        onClicked: converter.controller.updateRates()
                    }
                }
                Caption {
                    width: parent.width; visible: !!text; maximumLineCount: 2; elide: Text.ElideRight
                    font.pixelSize: converter.theme.fontCaption; color: converter.theme.warning
                    text: converter.controller.rateWarning
                }
                Caption {
                    width: parent.width; maximumLineCount: 2
                    font.pixelSize: converter.theme.fontCaption
                    text: "У банку чи обміннику курс може відрізнятися на 1–3 % або більше."
                }
            }
        }
        Item {
            id: pad
            objectName: "converterKeypad"
            readonly property real gap: 8
            x: converter.margin; y: body.y + body.height + 12
            width: converter.inner; height: converter.height - y - converter.margin
            visible: height >= 4 * 44 + 3 * gap
            readonly property real cellWidth: (width - 3 * gap) / 4
            readonly property real cellHeight: Math.floor((height - 3 * gap) / 4)
            Repeater {
                model: ["7","8","9","⌫", "4","5","6","AC", "1","2","3","±", "00","0",".","⇄"]
                ToolKey {
                    required property string modelData
                    required property int index
                    objectName: "converterKey-" + modelData
                    x: (index % 4) * (pad.cellWidth + pad.gap)
                    y: Math.floor(index / 4) * (pad.cellHeight + pad.gap)
                    width: pad.cellWidth; height: pad.cellHeight
                    radius: converter.theme.radiusPanel
                    theme: converter.theme; label: modelData; mono: modelData !== "AC"
                    variant: modelData === "⇄" ? "primary" : ["⌫","AC","±"].includes(modelData) ? "fn" : "key"
                    ink: modelData === "⇄" ? converter.theme.accentInk
                        : modelData === "AC" ? converter.theme.danger : converter.theme.ink
                    fontSize: modelData === "AC" ? converter.theme.fontTitle : 24
                    accessibleName: modelData === "⌫" ? "Стерти цифру" : modelData === "⇄" ? "Поміняти одиниці" : modelData
                    onClicked: {
                        if (modelData === "⇄") { converter.keyboardHideRequested(); converter.controller.swap() }
                        else converter.pressKey(modelData)
                    }
                }
            }
        }
    }
    Rectangle {
        id: selector
        anchors.fill: parent; z: 2; visible: converter.chooser !== ""
        color: converter.theme.canvas
        MouseArea { anchors.fill: parent }
        Text {
            x: converter.margin; y: 14; height: 44; verticalAlignment: Text.AlignVCenter
            text: converter.chooser === "source" ? "Одиниця значення" : "Одиниця результату"
            color: converter.theme.ink
            font.family: converter.theme.fontFamily
            font.pixelSize: converter.theme.fontHeading; font.weight: Font.Bold
        }
        ToolKey {
            x: parent.width - width - converter.margin; y: 14; width: 132
            theme: converter.theme; label: "Готово"
            onClicked: converter.back()
        }
        Rectangle {
            x: converter.margin; y: 72; width: converter.inner; height: 52
            radius: converter.theme.radiusPanel
            color: converter.theme.surface; border.width: 1
            border.color: search.activeFocus ? converter.theme.accent : converter.theme.border
            visible: converter.currency
            TextInput {
                id: search; property string keyboardPurpose: "search"; property string keyboardEnter: "Шукати"
                objectName: "converterCurrencySearch"
                anchors.fill: parent; padding: 14
                color: converter.theme.ink; font.family: converter.theme.fontFamily
                font.pixelSize: converter.theme.fontSubtitle
                clip: true; activeFocusOnTab: false; maximumLength: 120; selectByMouse: true
                text: converter.query
                onTextEdited: converter.query = text
                TextHold { id: searchHold; field: search; host: converter; theme: converter.theme; typeface: converter.typeface; onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { converter.keyboardRequested(field,purpose,enterLabel,terminalTarget) } }
                Caption {
                    anchors.fill: parent; anchors.leftMargin: 14; verticalAlignment: Text.AlignVCenter
                    color: converter.theme.inkSubtle
                    text: "Пошук за кодом або назвою"; visible: !search.text && !search.activeFocus
                }
            }
        }
        ListView {
            id: options
            objectName: "converterChoices"
            x: converter.margin; y: converter.currency ? 136 : 72
            width: converter.inner; height: parent.height - y - 12
            clip: true; spacing: 6; reuseItems: true; cacheBuffer: 0
            model: converter.chooser === "" ? [] : converter.controller.units
                .filter(row => row.label.toLowerCase().includes(converter.query.toLowerCase()))
            delegate: ToolKey {
                required property var modelData
                width: options.width; height: 56; theme: converter.theme
                label: modelData.label
                variant: modelData.key === (converter.chooser === "source" ? converter.controller.source : converter.controller.target) ? "soft" : "key"
                ink: converter.theme.ink
                onClicked: {
                    converter.controller.setUnit(converter.chooser, modelData.key)
                    converter.back()
                }
            }
        }
        Text {
            objectName: "converterNoResults"
            anchors.centerIn: parent; width: parent.width - 48
            horizontalAlignment: Text.AlignHCenter; visible: options.count === 0
            text: "Немає результатів"; color: converter.theme.inkMuted
            font.family: converter.theme.fontFamily; font.pixelSize: converter.theme.fontBody
        }
    }
}
