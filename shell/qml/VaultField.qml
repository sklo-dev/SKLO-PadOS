// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: vaultField
    required property var theme
    required property string typeface
    required property Item host
    required property string label
    property alias value: input.text
    property bool sensitive: true
    property bool secret: false
    property bool revealed: false
    property string purpose: secret ? "password" : "text"
    property int limit: 256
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
    property string fieldName: ""
    property string placeholder: ""
    property bool mono: false
    readonly property real boxTop: label ? 34 : 0
    function dismissMenu(){
        if(!hold.opened)return false
        hold.dismiss()
        return true
    }
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal activity()
    signal accepted()
    function paste() { input.paste(); activity() }
    function clear() {
        clearing=true
        hold.dismiss()
        input.focus=false
        input.text=""
        input.deselect()
        revealed=false
        clearing=false
    }
    width: parent ? parent.width : 720
    height: boxTop + (tooLong ? 92 : 56)
    TnText {
        width: parent.width; height: 30; visible: vaultField.label.length > 0
        theme: vaultField.theme; text: vaultField.label; color: vaultField.theme.inkMuted
        size: 15; weight: Font.DemiBold
    }
    TnText {
        y:vaultField.boxTop+58;width:parent.width;height:32;visible:vaultField.tooLong
        theme:vaultField.theme;color:vaultField.theme.danger;size:15
        text:"Перевищено межу: "+vaultField.limit+" символів"
    }
    Rectangle {
        y: vaultField.boxTop; width: parent.width; height: 56; radius: vaultField.theme.radiusControl
        color: vaultField.theme.surfaceAlt
        border.width: 1
        border.color: vaultField.tooLong ? vaultField.theme.danger : input.activeFocus ? vaultField.theme.accent : vaultField.theme.borderStrong
        TextInput {
            id: input
            objectName: vaultField.fieldName
            property string keyboardPurpose: vaultField.purpose
            property string keyboardEnter: "Готово"
            property var keyboardCompanion: eye
            anchors.fill: parent; anchors.rightMargin: vaultField.secret ? 58 : 0
            padding: 12; verticalAlignment: TextInput.AlignVCenter
            color: vaultField.theme.ink
            selectionColor: vaultField.theme.accent
            selectedTextColor: vaultField.theme.accentInk
            font.family: vaultField.mono || vaultField.secret && vaultField.revealed ? vaultField.theme.monoFamily : vaultField.typeface
            font.pixelSize: 20
            maximumLength: 2147483647; clip: true
            echoMode: vaultField.secret && !vaultField.revealed ? TextInput.Password : TextInput.Normal
            readonly property bool passwordRevealed: echoMode === TextInput.Normal
            inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | (vaultField.secret ? Qt.ImhHiddenText : 0)
            selectByMouse: !vaultField.sensitive
            Keys.priority: Keys.BeforeItem
            Keys.onPressed: function(e) {
                vaultField.activity()
                const ctrl=!!(e.modifiers&Qt.ControlModifier), shift=!!(e.modifiers&Qt.ShiftModifier)
                if (vaultField.sensitive && ((ctrl&&[Qt.Key_C,Qt.Key_X,Qt.Key_Insert].includes(e.key)) ||
                    (shift&&e.key===Qt.Key_Delete))) e.accepted=true
            }
            onEchoModeChanged: if(typeof shellKeyboardBridge!=="undefined"&&shellKeyboardBridge)shellKeyboardBridge.disableIme(input)
            onTextChanged: if(!vaultField.clearing)vaultField.activity()
            onAccepted: vaultField.accepted()
            TextHold {
                id:hold
                field: input; host: vaultField.host; theme: vaultField.theme; typeface: vaultField.typeface
                sensitive: vaultField.sensitive
                onKeyboardRequested: function(f,p,e,t) { vaultField.keyboardRequested(f,p,e,t) }
            }
            TnText {
                anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14
                theme: vaultField.theme; color: vaultField.theme.inkSubtle; size: 16
                visible: !input.text && !input.activeFocus; text: vaultField.placeholder
            }
        }
        Rectangle {
            id: eye
            objectName: vaultField.fieldName+"Eye"
            anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            width: 56; height: 56; radius: 10; visible: vaultField.secret
            color: eyeTap.pressed ? vaultField.theme.accentSoft : "transparent"
            Canvas {
                id: eyeCanvas
                anchors.centerIn: parent; width: 30; height: 24
                onPaint: {
                    const ctx=getContext("2d"); ctx.clearRect(0,0,width,height)
                    ctx.strokeStyle=vaultField.theme.ink; ctx.lineWidth=2
                    ctx.beginPath(); ctx.moveTo(2,12);ctx.quadraticCurveTo(15,-3,28,12)
                    ctx.quadraticCurveTo(15,27,2,12);ctx.stroke()
                    ctx.beginPath();ctx.arc(15,12,4,0,Math.PI*2);ctx.stroke()
                    if (!vaultField.revealed) {ctx.beginPath();ctx.moveTo(4,22);ctx.lineTo(26,2);ctx.stroke()}
                }
                Connections {target:vaultField; function onRevealedChanged(){eyeCanvas.requestPaint()}}
                Connections {target:vaultField.theme; function onBlendChanged(){eyeCanvas.requestPaint()}}
            }
            TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds;id:eyeTap; onTapped: {vaultField.revealed=!vaultField.revealed;vaultField.activity()}}
            Accessible.role: Accessible.Button
            Accessible.name: vaultField.revealed ? "Приховати" : "Показати"
        }
    }
}
