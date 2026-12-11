// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Rectangle {
    id: box
    required property var theme
    required property string typeface
    required property Item host
    property alias text: input.text
    property alias maximumLength: input.maximumLength
    property string placeholder:""
    property string enterLabel:"Готово"
    signal accepted()
    signal keyboardRequested(var field,string purpose,string enterLabel,var terminalTarget)
    height:56;radius:12;color:theme.colorFor("card");border.color:theme.colorFor("line")
    TextInput {
        id:input;objectName:box.objectName+"Input"
        anchors.fill:parent;padding:12;clip:true;selectByMouse:true
        color:box.theme.colorFor("primary");font.family:box.typeface;font.pixelSize:20
        verticalAlignment:TextInput.AlignVCenter
        property string keyboardPurpose:"text"
        property string keyboardEnter:box.enterLabel
        onAccepted:box.accepted()
        TextHold {
            field:input;host:box.host;theme:box.theme;typeface:box.typeface
            onKeyboardRequested:function(f,p,e,t){box.keyboardRequested(f,p,e,t)}
        }
        SettingText {
            anchors.fill:parent;anchors.margins:12;theme:box.theme;typeface:box.typeface;role:"muted"
            visible:!input.text&&!input.activeFocus;text:box.placeholder;elide:Text.ElideRight;wrapMode:Text.NoWrap
        }
    }
}
