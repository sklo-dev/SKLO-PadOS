// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: area
    required property var theme
    required property string typeface
    required property Item host
    required property string label
    property alias value: input.text
    property bool secret: false
    property bool revealed: false
    property int limit: 16384
    readonly property bool tooLong: overLimit(input.text, limit)
    property bool clearing: false
    function overLimit(text, maximum){
        if(text.length<=maximum)return false
        let count=0
        for(let i=0;i<text.length;i++){
            const unit=text.charCodeAt(i)
            if(unit>=0xD800&&unit<=0xDBFF&&i+1<text.length){
                const next=text.charCodeAt(i+1)
                if(next>=0xDC00&&next<=0xDFFF)i++
            }
            if(++count>maximum)return true
        }
        return false
    }
    function clear(){
        clearing=true
        hold.dismiss()
        input.focus=false
        input.text=""
        input.deselect()
        revealed=false
        clearing=false
    }
    property string fieldName: ""
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal activity()
    width: parent ? parent.width : 720
    height: tooLong ? 266 : 230
    SettingText {
        width: parent.width-290; height: 56
        theme: area.theme; typeface: area.typeface; text: area.label; role:"muted"
    }
    SettingButton {
        anchors.right: showButton.left; anchors.rightMargin: 8
        width: 120; height: 52; theme: area.theme; typeface: area.typeface; label: "Вставити"
        onClicked: {input.paste(); area.activity()}
    }
    Rectangle {
        id:showButton;objectName:area.fieldName+"Eye"
        anchors.right:parent.right;width:area.secret?56:0;height:52;radius:12
        visible:area.secret;color:area.theme.colorFor("accentSoft")
        Canvas {
            id:eye;anchors.centerIn:parent;width:30;height:24
            onPaint:{
                const ctx=getContext("2d");ctx.clearRect(0,0,width,height)
                ctx.strokeStyle=area.theme.colorFor("primary");ctx.lineWidth=2
                ctx.beginPath();ctx.moveTo(2,12);ctx.quadraticCurveTo(15,-3,28,12)
                ctx.quadraticCurveTo(15,27,2,12);ctx.stroke()
                ctx.beginPath();ctx.arc(15,12,4,0,Math.PI*2);ctx.stroke()
                if(!area.revealed){ctx.beginPath();ctx.moveTo(4,22);ctx.lineTo(26,2);ctx.stroke()}
            }
            Connections{target:area;function onRevealedChanged(){eye.requestPaint()}}
            Connections{target:area.theme;function onBlendChanged(){eye.requestPaint()}}
        }
        TapHandler{onTapped:{area.revealed=!area.revealed;area.activity()}}
        Accessible.role:Accessible.Button
        Accessible.name:area.revealed?"Приховати ключ":"Показати ключ"
    }
    SettingText {
        y:230;width:parent.width;height:36;visible:area.tooLong
        theme:area.theme;typeface:area.typeface;role:"criticalFill"
        text:"Перевищено межу: "+area.limit+" символів"
    }
    Rectangle {
        y:60; width:parent.width;height:170;radius:12
        color:area.theme.colorFor("card");border.color:area.theme.colorFor(area.tooLong?"criticalFill":"line")
        SettingText {
            anchors.fill: parent; anchors.margins: 12
            theme:area.theme;typeface:area.typeface;role:"muted"
            visible:area.secret&&!area.revealed
            text:input.text.length?"Значення приховано":"Вставте ключ або відкрийте поле для введення"
        }
        Flickable {
            id: scroll
            anchors.fill:parent;anchors.margins:12;clip:true
            visible:!area.secret||area.revealed
            contentWidth:width;contentHeight:Math.max(height,input.implicitHeight)
            boundsBehavior:Flickable.StopAtBounds
            TextEdit {
                id:input
                objectName:area.fieldName
                property string keyboardPurpose: "multiline"
                property string keyboardEnter: "↵"
                property var keyboardCompanion:showButton
                width:scroll.width;height:Math.max(scroll.height,implicitHeight)
                color:area.theme.colorFor("primary")
                font.family:area.typeface;font.pixelSize:20
                textFormat:TextEdit.PlainText;wrapMode:TextEdit.Wrap
                inputMethodHints:Qt.ImhSensitiveData|Qt.ImhNoPredictiveText
                selectByMouse:false
                onTextChanged:if(!area.clearing)area.activity()
                Keys.priority:Keys.BeforeItem
                Keys.onPressed:function(e){
                    area.activity()
                    const ctrl=!!(e.modifiers&Qt.ControlModifier),shift=!!(e.modifiers&Qt.ShiftModifier)
                    if((ctrl&&[Qt.Key_C,Qt.Key_X,Qt.Key_Insert].includes(e.key))||
                       (shift&&e.key===Qt.Key_Delete))e.accepted=true
                }
                TextHold {
                    id:hold
                    field:input;host:area.host;theme:area.theme;typeface:area.typeface;sensitive:true
                    onKeyboardRequested:function(f,p,e,t){area.keyboardRequested(f,p,e,t)}
                }
            }
        }
    }
}
