// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: calc
    objectName: "calculatorProgram"
    required property var theme
    required property string typeface
    required property var controller
    Rectangle {
        x: 0; y: 0; width: calc.width; height: 132; radius: theme.cardRadius
        color: theme.colorFor("card")
        SettingText {
            x: 20; y: 10; width: parent.width - 40; height: 48
            theme: calc.theme; typeface: calc.typeface; metric: theme.typeScale.title2; role: "muted"
            text: calc.controller.expression || "0"; horizontalAlignment: Text.AlignRight
            wrapMode: Text.NoWrap; elide: Text.ElideLeft
        }
        SettingText {
            x: 20; y: 60; width: parent.width - 40; height: 60
            theme: calc.theme; typeface: calc.typeface; metric: theme.typeScale.largeTitle
            text: calc.controller.result || ""; horizontalAlignment: Text.AlignRight
            wrapMode: Text.NoWrap; elide: Text.ElideLeft
        }
    }
    Grid {
        id: keys
        x: 0; y: 150; width: 440; columns: 4; spacing: 10
        Repeater {
            model: ["AC","(",")","⌫", "7","8","9","÷", "4","5","6","×", "1","2","3","−", "±","0",".","+", "%","="]
            SettingButton {
                required property string modelData
                width: 102; height: 92; radius: 24; filled: true
                theme: calc.theme; typeface: calc.typeface; label: modelData
                metric: theme.typeScale.title1
                role: ["AC","⌫","÷","×","−","+","=","%","±"].includes(modelData) ? "accent" : "primary"
                onClicked: calc.controller.calcKey(modelData)
            }
        }
    }
    SettingText {
        x: 466; y: 150; width: 254; height: 44
        theme: calc.theme; typeface: calc.typeface; metric: theme.typeScale.title2; text: "Історія"
    }
    ListView {
        id: history
        x: 466; y: 204; width: 254; height: calc.height - y
        model: calc.controller.history; clip: true; spacing: 8
        delegate: Rectangle {
            id: historyRow
            required property var modelData
            width: history.width; height: 84; radius: 14; color: calc.theme.colorFor("card")
            SettingText {
                x: 12; y: 6; width: parent.width - 24; height: 32
                theme: calc.theme; typeface: calc.typeface; role: "muted"; metric: theme.typeScale.callout
                text: historyRow.modelData.expression; elide: Text.ElideLeft; wrapMode: Text.NoWrap
            }
            SettingText {
                x: 12; y: 40; width: parent.width - 24; height: 36
                theme: calc.theme; typeface: calc.typeface; metric: theme.typeScale.title2
                text: historyRow.modelData.result; elide: Text.ElideLeft; wrapMode: Text.NoWrap
            }
            TapHandler { onTapped: calc.controller.recall(historyRow.modelData.result) }
        }
    }
}
