// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: calc
    objectName: "calculatorKeys"
    required property var theme
    required property string typeface
    required property var controller
    property bool historyOpen:false
    function back(){if(historyOpen){historyOpen=false;return true}return false}
    Rectangle {
        x: 0; y: 0; width: calc.width; height: 154; radius: theme.cardRadius
        color: theme.colorFor("card")
        Text {
            objectName:"calculatorExpression"
            x:20;y:8;width:parent.width-40;height:calc.controller.result?50:138
            font.family:calc.typeface;font.pixelSize:calc.controller.result?36:78
            minimumPixelSize:5;fontSizeMode:Text.Fit
            color:calc.theme.colorFor(calc.controller.result?"muted":"primary")
            text:calc.controller.expression||"0";horizontalAlignment:Text.AlignRight
            verticalAlignment:Text.AlignVCenter;textFormat:Text.PlainText
            wrapMode:Text.NoWrap
        }
        Text {
            objectName:"calculatorResult"
            x:20;y:58;width:parent.width-40;height:88
            font.family:calc.typeface;font.pixelSize:78;minimumPixelSize:5;fontSizeMode:Text.Fit
            color:calc.theme.colorFor("primary")
            text:calc.controller.result||"";horizontalAlignment:Text.AlignRight
            verticalAlignment:Text.AlignVCenter;textFormat:Text.PlainText
            wrapMode:Text.NoWrap
        }
    }
    Item {
        id: keys
        x:0;y:164;width:calc.historyOpen?Math.floor(calc.width*.61):calc.width
        readonly property real spacing: 10
        readonly property real cellWidth: (width-3*spacing)/4
        readonly property real cellHeight: Math.max(44,Math.floor((calc.height-y-5*spacing)/6))
        height: 6*cellHeight+5*spacing
        Repeater {
            model: ["AC","(",")","⌫", "7","8","9","÷", "4","5","6","×", "1","2","3","−", "±","0",".","+", "%","="]
            SettingButton {
                required property string modelData
                required property int index
                objectName:"calculatorKey-"+modelData
                x:(index%4)*(keys.cellWidth+keys.spacing); y:Math.floor(index/4)*(keys.cellHeight+keys.spacing)
                width:modelData==="="?3*keys.cellWidth+2*keys.spacing:keys.cellWidth
                height:keys.cellHeight; radius:24;filled:true
                theme: calc.theme; typeface: calc.typeface; label: modelData
                metric: ({size:calc.historyOpen?28:40,weight:400,tracking:0,line:calc.historyOpen?34:48})
                role: ["AC","⌫","÷","×","−","+","=","%","±"].includes(modelData) ? "accent" : "primary"
                onClicked: calc.controller.calcKey(modelData)
            }
        }
    }
    SettingText {
        x:keys.width+16;y:164;width:Math.max(0,calc.width-x);height:44;visible:calc.historyOpen
        theme: calc.theme; typeface: calc.typeface; metric: theme.typeScale.title2; text: "Історія"
    }
    ListView {
        id: history
        objectName:"calculatorHistory"
        x:keys.width+16;y:214;width:Math.max(0,calc.width-x);height:Math.max(0,calc.height-y);visible:calc.historyOpen
        model: calc.historyOpen ? calc.controller.history : []; clip: true; spacing: 8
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
