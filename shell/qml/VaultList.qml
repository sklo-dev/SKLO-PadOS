// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Shapes

Item {
    id: vaultList
    objectName: "vaultList"
    required property var theme
    required property string typeface
    required property var controller
    required property Item host
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    property var menuRow: null
    property real menuX: 360
    property real menuY: 400
    property string deleting: ""
    property bool emptying: false
    property bool lockMenuOpen: false
    readonly property bool trash: controller.tab==="trash"
    function dismiss(){menuRow=null;deleting="";emptying=false;lockMenuOpen=false}
    function clearSecrets(){dismiss()}
    function back(){
        if(deleting||emptying||menuRow||lockMenuOpen){dismiss();return true}
        if(searchField.dismissMenu())return true
        if(trash){selectTab("password");return true}
        return false
    }
    function openMenu(row,x,y){
        keyboardHideRequested()
        menuRow=row;menuX=x;menuY=y;controller.touch()
    }
    function choose(action){
        const row=menuRow
        menuRow=null
        if(!row)return
        if(action==="edit")controller.editEntry(row.kind,row.id)
        else if(action==="trash")controller.moveToTrash(row.kind,row.id)
        else if(action==="restore")controller.restore(row.id)
        else if(action==="delete")deleting=row.id
        else controller.copy(row.kind,row.id,action)
    }
    function selectTab(tab){
        keyboardHideRequested()
        searchDelay.stop()
        dismiss()
        controller.selectTab(tab)
        searchField.value=controller.query
    }
    function formatCode(code){
        const half=code.length/2
        return code.length===6||code.length===8?code.slice(0,half)+" "+code.slice(half):code
    }
    function subtitle(row){
        const kinds={password:"Пароль",key:"Ключ",totp:"Код 2FA"}
        const own=row.kind==="key"?row.keyType||"Ключ":row.kind==="totp"?row.login||"Код 2FA":row.login||"Логін не вказано"
        return trash?kinds[row.kind]+" · "+own:own
    }

    Rectangle {
        id:tabs
        width:parent.width;height:56;radius:vaultList.theme.radiusPanel
        color:vaultList.theme.surfaceAlt
        Row {
            x:4;y:4;width:parent.width-8;spacing:4
            Repeater {
                model:[["password","Паролі"],["key","Ключі"],["totp","Коди"],["trash","Кошик"]]
                TnButton {
                    required property var modelData
                    objectName:"vaultTab-"+modelData[0]
                    width:(tabs.width-20)/4;height:48
                    theme:vaultList.theme;label:modelData[1]
                    kind:vaultList.controller.tab===modelData[0]?"primary":"plain"
                    onClicked:vaultList.selectTab(modelData[0])
                }
            }
        }
    }
    VaultField {
        id:searchField
        y:tabs.height+10; width:parent.width-(clearSearch.visible?clearSearch.width+8:0)
        label:"";placeholder:"Пошук за назвою, логіном або адресою";purpose:"search";fieldName:"vaultSearch"
        value:vaultList.controller.query
        theme:vaultList.theme;typeface:vaultList.typeface;host:vaultList.host
        onValueChanged:searchDelay.restart()
        onActivity:vaultList.controller.touch()
        onAccepted:{vaultList.keyboardHideRequested();searchDelay.restart()}
        onKeyboardRequested:function(f,p,e,t){vaultList.keyboardRequested(f,p,e,t)}
    }
    TnButton {
        id:clearSearch
        objectName:"vaultSearchClear"
        anchors.right:parent.right;y:searchField.y;width:56;height:56
        visible:searchField.value.length>0
        theme:vaultList.theme;kind:"alt";icon:"close";accessibleName:"Очистити пошук"
        onClicked:{searchField.value="";vaultList.controller.touch()}
    }
    Timer {
        id:searchDelay;interval:250;repeat:false
        onTriggered:{
            if(!vaultList.controller.unlocked)return
            if(vaultList.controller.busy){searchDelay.restart();return}
            if(searchField.value!==vaultList.controller.query)vaultList.controller.search(searchField.value)
        }
    }
    Row {
        id:actions
        y:searchField.y+searchField.height+10;width:parent.width;spacing:8
        TnButton {
            objectName:"vaultNew"
            visible:!vaultList.trash
            width:(actions.width-8)/2;height:52;kind:"primary";theme:vaultList.theme;icon:"plus"
            label:vaultList.controller.tab==="totp"?"Новий код 2FA":vaultList.controller.tab==="key"?"Новий ключ":"Новий запис"
            enabled:!vaultList.controller.busy
            onClicked:{vaultList.keyboardHideRequested();vaultList.dismiss();vaultList.controller.newEntry(vaultList.controller.tab)}
        }
        TnButton {
            objectName:"vaultEmptyTrash"
            visible:vaultList.trash
            width:(actions.width-8)/2;height:52;kind:"dangerSoft";theme:vaultList.theme;icon:"trash"
            label:"Очистити кошик"
            enabled:!vaultList.controller.busy&&vaultList.controller.rows.length>0
            onClicked:{vaultList.keyboardHideRequested();vaultList.dismiss();vaultList.emptying=true}
        }
        TnButton {
            objectName:"vaultIdle"
            width:(actions.width-8)/2;height:52;theme:vaultList.theme
            label:"Блокування: "+vaultList.controller.idleMinutes+" хв"
            suffix:{
                const s=vaultList.controller.lockSeconds
                return Math.floor(s/60)+":"+String(s%60).padStart(2,"0")
            }
            enabled:!vaultList.controller.busy
            onClicked:{vaultList.keyboardHideRequested();vaultList.lockMenuOpen=!vaultList.lockMenuOpen;vaultList.controller.touch()}
        }
    }
    ListView {
        id:entries
        objectName:"vaultEntries"
        y:actions.y+actions.height+10;width:parent.width;height:Math.max(0,parent.height-y)
        model:vaultList.controller.rows;clip:true;spacing:8
        boundsBehavior:Flickable.StopAtBounds
        onMovementStarted:vaultList.controller.touch()
        delegate:Rectangle {
            id:entry
            required property var modelData
            objectName:"vaultEntry"
            width:entries.width;height:80;radius:vaultList.theme.radiusPanel
            color:vaultList.theme.surface;border.width:1;border.color:vaultList.theme.border
            readonly property var codeInfo: vaultList.controller.codes[modelData.id] || null
            readonly property bool totp: modelData.kind==="totp" && !vaultList.trash
            readonly property bool expiring: !!codeInfo && codeInfo.remaining<=5
            readonly property real buttonsWidth: vaultList.trash?274:totp?64:132
            readonly property real textWidth: width-buttonsWidth-28-(totp?232:0)
            function menuHere(){
                const p=entry.mapToItem(vaultList,entry.width/2,entry.height)
                vaultList.openMenu(entry.modelData,p.x,p.y)
            }
            TnText {
                x:16;y:12;width:entry.textWidth;height:30
                theme:vaultList.theme;text:entry.modelData.title;size:19;weight:Font.DemiBold
            }
            TnText {
                x:16;y:42;width:entry.textWidth;height:26
                theme:vaultList.theme;color:vaultList.theme.inkMuted;size:15
                text:vaultList.subtitle(entry.modelData)
            }
            TnText {
                objectName:"vaultCode"
                x:entry.width-entry.buttonsWidth-232;width:170;height:entry.height
                visible:entry.totp&&!!entry.codeInfo
                theme:vaultList.theme;mono:true;size:26;weight:Font.DemiBold
                color:entry.expiring?vaultList.theme.warning:vaultList.theme.ink
                horizontalAlignment:Text.AlignHCenter
                text:entry.codeInfo?vaultList.formatCode(entry.codeInfo.code):""
            }
            Item {
                objectName:"vaultCodeRing"
                x:entry.width-entry.buttonsWidth-56;y:16;width:48;height:48
                visible:entry.totp&&!!entry.codeInfo
                readonly property real fraction:entry.codeInfo?entry.codeInfo.remaining/entry.codeInfo.period:0
                Shape {
                    anchors.fill:parent
                    ShapePath {
                        strokeColor:vaultList.theme.surfaceAlt;strokeWidth:4;fillColor:"transparent"
                        PathAngleArc {centerX:24;centerY:24;radiusX:20;radiusY:20;startAngle:-90;sweepAngle:360}
                    }
                    ShapePath {
                        strokeColor:entry.expiring?vaultList.theme.warning:vaultList.theme.accent
                        strokeWidth:4;fillColor:"transparent";capStyle:ShapePath.RoundCap
                        PathAngleArc {
                            centerX:24;centerY:24;radiusX:20;radiusY:20;startAngle:-90
                            sweepAngle:360*(entry.codeInfo?entry.codeInfo.remaining/entry.codeInfo.period:0)
                        }
                    }
                }
                TnText {
                    anchors.fill:parent;theme:vaultList.theme;size:13;mono:true
                    horizontalAlignment:Text.AlignHCenter
                    text:entry.codeInfo?entry.codeInfo.remaining:""
                }
            }
            // Дотик по рядку; кнопки праворуч лежать поза цією областю.
            Item {
                width:entry.width-entry.buttonsWidth;height:entry.height
                TapHandler {
                    gesturePolicy:TapHandler.DragThreshold;longPressThreshold:0.5
                    property bool held:false
                    onPressedChanged:if(pressed){held=false;vaultList.controller.touch()}
                    onLongPressed:{held=true;entry.menuHere()}
                    onTapped:if(!held){
                        if(vaultList.trash)entry.menuHere()
                        else if(entry.modelData.kind==="totp")
                            vaultList.controller.copy("totp",entry.modelData.id,"code")
                        else {
                            vaultList.keyboardHideRequested()
                            vaultList.controller.viewEntry(entry.modelData.kind,entry.modelData.id)
                        }
                    }
                }
            }
            Row {
                anchors.right:parent.right;anchors.rightMargin:12;anchors.verticalCenter:parent.verticalCenter
                spacing:8
                TnButton {
                    objectName:"vaultQuickCopy"
                    visible:!vaultList.trash&&!entry.totp
                    width:112;height:52;theme:vaultList.theme;kind:"alt"
                    label:entry.modelData.kind==="key"?"Ключ":"Пароль"
                    accessibleName:"Копіювати: "+label
                    enabled:!vaultList.controller.busy
                    onClicked:vaultList.controller.copy(entry.modelData.kind,entry.modelData.id,"secret")
                }
                TnButton {
                    objectName:"vaultEntryMore"
                    visible:entry.totp
                    width:52;height:52;theme:vaultList.theme;kind:"alt";label:"•••";size:16
                    accessibleName:"Дії із записом"
                    onClicked:entry.menuHere()
                }
                TnButton {
                    objectName:"vaultRestore"
                    visible:vaultList.trash
                    width:128;height:52;theme:vaultList.theme;kind:"soft";label:"Відновити"
                    enabled:!vaultList.controller.busy
                    onClicked:vaultList.controller.restore(entry.modelData.id)
                }
                TnButton {
                    objectName:"vaultPurge"
                    visible:vaultList.trash
                    width:126;height:52;theme:vaultList.theme;kind:"dangerSoft";label:"Видалити"
                    accessibleName:"Видалити назавжди"
                    onClicked:{vaultList.keyboardHideRequested();vaultList.deleting=entry.modelData.id}
                }
            }
        }
    }
    TnText {
        objectName:"vaultEmpty"
        y:entries.y+8;width:parent.width;height:80
        visible:!vaultList.controller.rows.length&&!vaultList.controller.busy
        theme:vaultList.theme;color:vaultList.theme.inkMuted;wrapMode:Text.WordWrap
        horizontalAlignment:Text.AlignHCenter
        text:vaultList.controller.query?"За цим запитом збігів немає.":vaultList.trash?"Кошик порожній":
            "Записів не знайдено. Паролі, ключі та коди 2FA зберігаються зашифровано лише на цьому планшеті."
    }
    MouseArea {
        anchors.fill:parent;z:19;visible:vaultList.lockMenuOpen
        onClicked:vaultList.lockMenuOpen=false
    }
    Rectangle {
        objectName:"vaultIdleMenu"
        visible:vaultList.lockMenuOpen;z:20
        x:parent.width-width;y:actions.y+actions.height+6
        width:300;height:choices.height+16;radius:vaultList.theme.radiusPanel
        color:vaultList.theme.surfaceRaised;border.width:1;border.color:vaultList.theme.borderStrong
        Column {
            id:choices
            x:8;y:8;width:parent.width-16;spacing:4
            TnText {
                width:parent.width;height:28;theme:vaultList.theme;size:13;color:vaultList.theme.inkMuted
                text:"Блокувати після бездіяльності"
            }
            Repeater {
                model:[1,5,10,15,30]
                TnButton {
                    required property int modelData
                    objectName:"vaultIdle-"+modelData
                    width:choices.width;height:48;theme:vaultList.theme;label:modelData+" хв"
                    kind:vaultList.controller.idleMinutes===modelData?"soft":"plain"
                    onClicked:{vaultList.lockMenuOpen=false;vaultList.controller.setIdleMinutes(modelData)}
                }
            }
        }
    }
    DockContextMenu {
        objectName:"vaultEntryMenu"
        anchors.fill:parent;z:20
        visible:!!vaultList.menuRow&&!vaultList.deleting
        title:vaultList.trash?"Нещодавно видалені":"Запис"
        theme:vaultList.theme;typeface:vaultList.typeface
        anchorX:vaultList.menuX;bottomLimit:Math.min(height-8,Math.max(280,vaultList.menuY+260))
        rows:{
            if(!vaultList.menuRow)return []
            const mk=(a,l)=>({action:a,label:l,enabled:true,conId:""})
            if(vaultList.trash)return [mk("restore","Відновити"),mk("delete","Видалити назавжди")]
            const kind=vaultList.menuRow.kind
            const result=kind==="password"?[mk("login","Копіювати логін"),mk("secret","Копіювати пароль")]:
                kind==="key"?[mk("secret","Копіювати ключ")]:[mk("code","Копіювати код")]
            return result.concat([mk("edit","Редагувати"),mk("trash","У кошик")])
        }
        onDismissed:vaultList.menuRow=null
        onChosen:function(action,conId){vaultList.choose(action)}
    }
    TnConfirm {
        objectName:"vaultDeleteDialog"
        parent:vaultList.host;anchors.fill:parent;z:21;visible:!!vaultList.deleting
        theme:vaultList.theme;busy:vaultList.controller.busy
        message:"Видалити запис назавжди з поточної бази? Копії попередніх версій ще можуть його містити."
        onAccepted:{const id=vaultList.deleting;vaultList.deleting="";vaultList.controller.deleteForever(id)}
        onRejected:vaultList.deleting=""
    }
    TnConfirm {
        objectName:"vaultEmptyDialog"
        parent:vaultList.host;anchors.fill:parent;z:21;visible:vaultList.emptying
        theme:vaultList.theme;busy:vaultList.controller.busy;acceptText:"Очистити"
        message:"Видалити всі записи з кошика назавжди? Копії попередніх версій ще можуть їх містити."
        onAccepted:{vaultList.emptying=false;vaultList.controller.emptyTrash()}
        onRejected:vaultList.emptying=false
    }
}
