// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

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
    function dismiss(){menuRow=null;deleting=""}
    function back(){
        if(menuRow||deleting){dismiss();return true}
        if(controller.tab==="trash"){controller.selectTab("password");return true}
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
        controller.selectTab(tab)
        searchField.value=controller.query
    }

    Row {
        id:tabs
        width:parent.width;spacing:8
        Repeater {
            model:[["password","Паролі"],["key","Ключі"],["totp","Коди"],["trash","Кошик"]]
            SettingButton {
                required property var modelData
                objectName:"vaultTab-"+modelData[0]
                width:(tabs.width-24)/4;height:56
                theme:vaultList.theme;typeface:vaultList.typeface;label:modelData[1]
                filled:vaultList.controller.tab===modelData[0]
                enabled:!vaultList.controller.busy
                onClicked:vaultList.selectTab(modelData[0])
            }
        }
    }
    VaultField {
        id:searchField
        y:tabs.height+4; width:parent.width
        label:"Пошук за назвою, логіном або адресою";purpose:"search";fieldName:"vaultSearch"
        value:vaultList.controller.query
        theme:vaultList.theme;typeface:vaultList.typeface;host:vaultList.host
        onValueChanged:searchDelay.restart()
        onActivity:vaultList.controller.touch()
        onAccepted:{vaultList.keyboardHideRequested();searchDelay.restart()}
        onKeyboardRequested:function(f,p,e,t){vaultList.keyboardRequested(f,p,e,t)}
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
        y:searchField.y+searchField.height+4;width:parent.width;spacing:8
        SettingButton {
            objectName:"vaultNew"
            width:(actions.width-8)/2;height:56;filled:true
            theme:vaultList.theme;typeface:vaultList.typeface
            label:vaultList.controller.tab==="trash"?"Нещодавно видалені":"Новий запис"
            enabled:!vaultList.controller.busy&&vaultList.controller.tab!=="trash"
            onClicked:{vaultList.keyboardHideRequested();vaultList.controller.newEntry(vaultList.controller.tab)}
        }
        SettingButton {
            objectName:"vaultIdle"
            width:(actions.width-8)/2;height:56
            theme:vaultList.theme;typeface:vaultList.typeface
            label:"Блокування: "+vaultList.controller.idleMinutes+" хв"
            enabled:!vaultList.controller.busy
            onClicked:{
                const choices=[1,5,10,15,30]
                vaultList.controller.setIdleMinutes(choices[(choices.indexOf(vaultList.controller.idleMinutes)+1)%choices.length])
            }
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
            width:entries.width;height:92;radius:14
            color:vaultList.theme.colorFor("card");border.color:vaultList.theme.colorFor("line")
            readonly property var codeInfo: vaultList.controller.codes[modelData.id] || null
            Text {
                x:16;y:10;width:entry.width-(entry.codeInfo?280:32);height:34
                text:entry.modelData.title;color:vaultList.theme.colorFor("primary")
                font.family:vaultList.typeface;font.pixelSize:24;elide:Text.ElideRight;textFormat:Text.PlainText
                verticalAlignment:Text.AlignVCenter
            }
            Text {
                x:16;y:46;width:entry.width-(entry.codeInfo?280:32);height:32
                text:entry.modelData.kind==="key"?entry.modelData.keyType||"Ключ":
                    entry.modelData.kind==="totp"?(entry.modelData.login||"Код 2FA"):entry.modelData.login
                color:vaultList.theme.colorFor("muted");font.family:vaultList.typeface;font.pixelSize:18
                elide:Text.ElideRight;textFormat:Text.PlainText;verticalAlignment:Text.AlignVCenter
            }
            Text {
                objectName:"vaultCode"
                x:entry.width-250;y:0;width:180;height:entry.height
                visible:!!entry.codeInfo
                text:entry.codeInfo?entry.codeInfo.code:""
                color:vaultList.theme.colorFor("primary");font.family:vaultList.typeface;font.pixelSize:28
                horizontalAlignment:Text.AlignHCenter;verticalAlignment:Text.AlignVCenter;textFormat:Text.PlainText
            }
            Canvas {
                id:ring
                objectName:"vaultCodeRing"
                x:entry.width-60;y:22;width:48;height:48;visible:!!entry.codeInfo
                readonly property real fraction:entry.codeInfo?entry.codeInfo.remaining/entry.codeInfo.period:0
                onFractionChanged:requestPaint()
                onVisibleChanged:requestPaint()
                onPaint:{
                    const ctx=getContext("2d");ctx.clearRect(0,0,width,height)
                    ctx.lineWidth=4;ctx.strokeStyle=vaultList.theme.colorFor("line")
                    ctx.beginPath();ctx.arc(24,24,20,0,Math.PI*2);ctx.stroke()
                    ctx.strokeStyle=vaultList.theme.colorFor("accent")
                    ctx.beginPath();ctx.arc(24,24,20,-Math.PI/2,-Math.PI/2+fraction*Math.PI*2);ctx.stroke()
                }
                Connections {target:vaultList.theme;function onBlendChanged(){ring.requestPaint()}}
            }
            TapHandler {
                gesturePolicy:TapHandler.DragThreshold;longPressThreshold:0.5
                property bool held:false
                onPressedChanged:if(pressed){held=false;vaultList.controller.touch()}
                onLongPressed:{
                    held=true
                    const p=entry.mapToItem(vaultList,entry.width/2,entry.height)
                    vaultList.openMenu(entry.modelData,p.x,p.y)
                }
                onTapped:if(!held){
                    if(vaultList.controller.tab==="trash"){
                        const p=entry.mapToItem(vaultList,entry.width/2,entry.height)
                        vaultList.openMenu(entry.modelData,p.x,p.y)
                    }else if(entry.modelData.kind==="totp"){
                        vaultList.controller.copy("totp",entry.modelData.id,"code")
                    }else{
                        vaultList.keyboardHideRequested()
                        vaultList.controller.editEntry(entry.modelData.kind,entry.modelData.id)
                    }
                }
            }
        }
    }
    SettingText {
        y:entries.y;width:parent.width;height:64
        visible:!vaultList.controller.rows.length&&!vaultList.controller.busy
        theme:vaultList.theme;typeface:vaultList.typeface;role:"muted"
        text:vaultList.controller.tab==="trash"?"Кошик порожній":"Записів не знайдено"
    }
    DockContextMenu {
        objectName:"vaultEntryMenu"
        anchors.fill:parent;z:20
        visible:!!vaultList.menuRow&&!vaultList.deleting
        title:vaultList.controller.tab==="trash"?"Нещодавно видалені":"Запис"
        theme:vaultList.theme;typeface:vaultList.typeface
        anchorX:vaultList.menuX;bottomLimit:Math.min(height-8,Math.max(280,vaultList.menuY+260))
        rows:{
            if(!vaultList.menuRow)return []
            const mk=(a,l)=>({action:a,label:l,enabled:true,conId:""})
            if(vaultList.controller.tab==="trash")return [mk("restore","Відновити"),mk("delete","Видалити назавжди")]
            const kind=vaultList.menuRow.kind
            const result=kind==="password"?[mk("login","Копіювати логін"),mk("secret","Копіювати пароль")]:
                kind==="key"?[mk("secret","Копіювати ключ")]:[mk("code","Копіювати код")]
            return result.concat([mk("edit","Редагувати"),mk("trash","Видалити")])
        }
        onDismissed:vaultList.menuRow=null
        onChosen:function(action,conId){vaultList.choose(action)}
    }
    Rectangle {
        anchors.fill:parent;z:21;visible:!!vaultList.deleting
        color:"#66000000"
        MouseArea {anchors.fill:parent;onClicked:vaultList.deleting=""}
        Rectangle {
            anchors.centerIn:parent;width:Math.min(parent.width-24,580);height:Math.min(parent.height,252)
            radius:16;color:vaultList.theme.colorFor("card")
            MouseArea {anchors.fill:parent}
            SettingText {
                x:16;y:10;width:parent.width-32;height:parent.height-80
                theme:vaultList.theme;typeface:vaultList.typeface
                text:"Видалити запис назавжди з поточної бази? Копії попередніх версій ще можуть його містити."
                wrapMode:Text.WordWrap
            }
            Row {
                x:12;y:parent.height-62;width:parent.width-24;spacing:8
                SettingButton {
                    width:(parent.width-8)/2;height:52;theme:vaultList.theme;typeface:vaultList.typeface;label:"Скасувати"
                    onClicked:vaultList.deleting=""
                }
                SettingButton {
                    objectName:"vaultDeleteForever"
                    width:(parent.width-8)/2;height:52;theme:vaultList.theme;typeface:vaultList.typeface
                    label:"Видалити";role:"criticalFill";filled:true
                    onClicked:{const id=vaultList.deleting;vaultList.deleting="";vaultList.controller.deleteForever(id)}
                }
            }
        }
    }
}
