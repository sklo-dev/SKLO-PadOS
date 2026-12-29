// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Панель генератора. Випадковість — лише з Python (secrets), через controller.generate.
Rectangle {
    id: generator
    objectName: "vaultGenerator"
    required property var theme
    required property var controller
    property int length: 24
    property var classes: [true,true,true,true]
    property string preview: ""
    signal chosen(string value)
    height: column.height + 24
    radius: theme.radiusPanel
    color: theme.surface
    border.width: 1; border.color: theme.accent
    function regenerate(){
        const c = classes
        preview = controller.generate(length, c[0], c[1], c[2], c[3])
    }
    function clear(){ preview = "" }
    function setLength(value){ length = Math.max(12, Math.min(128, value)); regenerate() }
    Column {
        id: column
        x: 12; y: 12; width: parent.width-24; spacing: 10
        Row {
            width: parent.width; spacing: 8
            TnText {
                objectName: "vaultGeneratorPreview"
                width: parent.width-128; elide: Text.ElideNone
                theme: generator.theme; mono: true; size: 18; weight: Font.DemiBold
                wrapMode: Text.WrapAnywhere; maximumLineCount: 4
                text: generator.preview || "Виберіть хоча б один клас символів"
            }
            TnButton {
                objectName: "vaultGeneratorRefresh"
                width: 120; height: 52; theme: generator.theme; kind: "alt"; label: "Оновити"
                onClicked: generator.regenerate()
            }
        }
        Row {
            width: parent.width; spacing: 8
            TnButton {
                width: 56; height: 48; theme: generator.theme; kind: "alt"; icon: "minus"; accessibleName: "Коротше"
                enabled: generator.length > 12; onClicked: generator.setLength(generator.length-1)
            }
            TnText {
                width: parent.width - 2*56 - 3*72 - 5*8; height: 48
                theme: generator.theme; size: 16; horizontalAlignment: Text.AlignHCenter
                text: "Довжина: " + generator.length
            }
            TnButton {
                width: 56; height: 48; theme: generator.theme; kind: "alt"; icon: "plus"; accessibleName: "Довше"
                enabled: generator.length < 128; onClicked: generator.setLength(generator.length+1)
            }
            Repeater {
                model: [12,18,24]
                TnButton {
                    required property int modelData
                    objectName: "vaultLength-" + modelData
                    width: 72; height: 48; theme: generator.theme; label: String(modelData)
                    kind: generator.length === modelData ? "primary" : "alt"
                    onClicked: generator.setLength(modelData)
                }
            }
        }
        Grid {
            width: parent.width; columns: 2; spacing: 8
            Repeater {
                model: ["Малі літери","Великі літери","Цифри","Спеціальні символи"]
                TnButton {
                    required property int index; required property string modelData
                    objectName: "vaultClass-" + index
                    width: (column.width-8)/2; height: 46; theme: generator.theme
                    kind: generator.classes[index] ? "soft" : "surface"
                    label: (generator.classes[index] ? "✓  " : "") + modelData
                    onClicked: {
                        const c = generator.classes.slice(); c[index] = !c[index]
                        generator.classes = c; generator.regenerate()
                    }
                }
            }
        }
        TnButton {
            objectName: "vaultGeneratorApply"
            width: parent.width; height: 52; theme: generator.theme; kind: "primary"; label: "Підставити пароль"
            enabled: generator.preview.length > 0
            onClicked: generator.chosen(generator.preview)
        }
    }
}
