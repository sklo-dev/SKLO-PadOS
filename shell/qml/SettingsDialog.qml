// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Запит моделі Налаштувань: підтвердження або пароль/код з «оком».
Item {
    id: box
    required property var theme
    required property var request
    required property Item host
    property var keyboardController: null
    property bool secretVisible: false
    readonly property bool secretKind: ["password","pin","passkey"].includes(request.kind)
    readonly property alias menuOpen: secretHold.opened
    signal answered(bool accepted)
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    function dismissMenu() { secretHold.dismiss() }
    function takeValue() { return secret.text }
    function reset() { secretVisible=false; secretHold.dismiss(); secret.text="" }

    readonly property var powerActions: ({
        poweroff: ["Вимкнути планшет?","Вимкнути"],
        reboot: ["Перезапустити планшет?","Перезапустити"],
        "reboot-full": ["Повний перезапуск?","Перезапустити"],
        firmware: ["Перезапустити в UEFI?","В UEFI"],
        kernel: ["Запустити інше ядро?","Перезапустити"]
    })
    readonly property var wording: {
        const r=request
        if (r.source==="power") return powerActions[r.action] || ["Підтвердити дію?","Підтвердити"]
        if (r.source==="wifi-forget") return ["Забути мережу?","Забути"]
        if (r.source==="wifi") return ["Підключення до Wi-Fi","Підключитися"]
        if (r.source==="time") return ["Змінити системний час?","Змінити"]
        return ["Bluetooth", r.kind==="display" ? "Готово" : "Підтвердити"]
    }
    readonly property bool destructive: request.source==="power" || request.source==="wifi-forget"

    Rectangle { anchors.fill: parent; color: box.theme.scrim }
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }
    Rectangle {
        objectName: "settingsDialogCard"
        x:124; y: Math.max(8,Math.min(290,(box.height-height)/2)); width:520; height:content.height+48
        radius: box.theme.radiusDialog
        color: box.theme.surface
        border.width: 1; border.color: box.theme.borderStrong
        Column {
            id: content
            x: 24; y: 24; width: parent.width-48; spacing: 16
            TnText {
                width: parent.width; theme: box.theme; size: 20; weight: Font.Bold; wrapMode: Text.Wrap
                text: box.wording[0]
            }
            TnText {
                objectName: "settingsDialogMessage"
                width: parent.width; theme: box.theme; size: 16; wrapMode: Text.Wrap; maximumLineCount: 8
                color: box.theme.inkMuted
                text: box.request.message || ""
            }
            Rectangle {
                width: parent.width; height: 48; radius: box.theme.radiusControl
                visible: box.secretKind
                color: box.theme.surfaceAlt
                border.width: 1
                border.color: secret.activeFocus ? box.theme.accent : box.theme.border
                TextInput {
                    id: secret; property string keyboardPurpose: box.request.kind==="passkey"?"passkey":box.request.kind==="pin"?"pin":"password"; property string keyboardEnter:"Готово"
                    property var keyboardCompanion:eyeButton
                    objectName: "settingsSecret"
                    anchors.fill: parent; anchors.rightMargin:56; padding:12
                    color: box.theme.ink
                    selectionColor: box.theme.accent
                    selectedTextColor: box.theme.accentInk
                    font.family: box.theme.fontFamily; font.pixelSize: 17
                    echoMode: box.secretVisible ? TextInput.Normal : TextInput.Password
                    // Expose the actual enum comparison inside QML, not just the requested eye state.
                    readonly property bool passwordRevealed: echoMode === TextInput.Normal
                    onEchoModeChanged:if(typeof shellKeyboardBridge!=="undefined"&&shellKeyboardBridge)shellKeyboardBridge.disableIme(secret)
                    Keys.priority:Keys.BeforeItem
                    Keys.onPressed:function(event){
                        const ctrl=!!(event.modifiers&Qt.ControlModifier),shift=!!(event.modifiers&Qt.ShiftModifier)
                        if(ctrl&&[Qt.Key_C,Qt.Key_X,Qt.Key_Insert].includes(event.key)||shift&&event.key===Qt.Key_Delete)event.accepted=true
                    }
                    inputMethodHints: Qt.ImhHiddenText | Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
                    maximumLength: box.request.kind==="passkey" ? 6 : box.request.kind==="pin" ? 16 : 256
                    selectByMouse: true
                    onAccepted: if (secret.text.length > 0) box.answered(true)
                }
                TextHold { id: secretHold; field: secret; host: box.host; theme: box.theme; typeface: box.theme.fontFamily; sensitive: true; onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { box.keyboardRequested(field,purpose,enterLabel,terminalTarget) } }
                Rectangle {
                    id:eyeButton;objectName:"settingsSecretEye"
                    anchors.right:parent.right;anchors.verticalCenter:parent.verticalCenter
                    width:54;height:48;radius:10;color:eyeTap.pressed?box.theme.accentSoft:"transparent"
                    Canvas {
                        id:eyeCanvas
                        anchors.centerIn:parent;width:30;height:24
                        onPaint:{
                            const ctx=getContext("2d");ctx.clearRect(0,0,width,height)
                            ctx.strokeStyle=box.theme.ink;ctx.lineWidth=2
                            ctx.beginPath();ctx.moveTo(2,12);ctx.quadraticCurveTo(15,-3,28,12)
                            ctx.quadraticCurveTo(15,27,2,12);ctx.stroke()
                            ctx.beginPath();ctx.arc(15,12,4,0,Math.PI*2);ctx.stroke()
                            if(!box.secretVisible){ctx.beginPath();ctx.moveTo(4,22);ctx.lineTo(26,2);ctx.stroke()}
                        }
                        Connections {target:box;function onSecretVisibleChanged(){eyeCanvas.requestPaint()}}
                        Connections {target:box.theme;function onBlendChanged(){eyeCanvas.requestPaint()}}
                    }
                    TapHandler{ gesturePolicy: TapHandler.ReleaseWithinBounds;id:eyeTap;onTapped:box.secretVisible=!box.secretVisible}
                    Accessible.role:Accessible.Button
                    Accessible.name:box.secretVisible?"Приховати пароль":"Показати пароль"
                }
            }
            Row {
                width: parent.width; spacing: 12
                TnButton {
                    objectName: "settingsCancel"
                    width: (parent.width-12)/2; height: 52
                    theme: box.theme; kind: "alt"; label: "Скасувати"
                    onClicked: box.answered(false)
                }
                TnButton {
                    objectName: "settingsConfirm"
                    width: (parent.width-12)/2; height: 52
                    theme: box.theme
                    kind: box.destructive ? "danger" : "primary"
                    label: box.wording[1]
                    enabled: !box.secretKind || secret.text.length>0
                    onClicked: box.answered(true)
                }
            }
        }
    }
    Connections {
        target:box.keyboardController
        function onOpenedChanged(){if(box.keyboardController&&!box.keyboardController.opened)box.secretVisible=false}
    }
}
