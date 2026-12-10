// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id:panel
    objectName:"shellKeyboard"
    required property var theme
    required property string typeface
    property var bridge:null
    property Item field:null
    property Item terminalTarget:null
    property string purpose:"text"
    property string enterLabel:"Готово"
    property string language:"uk"
    property string layoutPage:"letters"
    property bool shift:false
    property bool caps:false
    property bool ctrl:false
    property bool alt:false
    property bool domainOpen:false
    property bool pinAlpha:false
    property bool blocked:false
    property int serial:0
    readonly property bool opened:!!field&&!blocked
    readonly property bool dark:purpose==="terminal"
    readonly property var keyRows:bridge?bridge.keys(purpose==="pin"&&pinAlpha?"pin-alpha":purpose,language,layoutPage):[]
    readonly property real keyHeight:52
    readonly property real panelHeight:18+keyRows.length*(keyHeight+5)
    readonly property real reservedHeight:opened?panelHeight:0
    height:panelHeight
    visible:opened||opacity>0
    opacity:opened?1:0
    enabled:opened
    clip:true
    Behavior on opacity {NumberAnimation{duration:120}}
    transform:Translate{y:panel.opened?0:24;Behavior on y{NumberAnimation{duration:120;easing.type:Easing.OutQuad}}}
    signal ensureVisible(var item)
    function resetModifiers(){shift=false;caps=false;ctrl=false;alt=false;if(shiftWindow)shiftWindow.stop();domainOpen=false;if(repeatTimer)repeatTimer.stop()}
    function request(item,kind,label,target) {
        if(blocked||!bridge||!item||!item.visible||!item.enabled||item.readOnly)return
        serial++
        if(terminalTarget && terminalTarget!==target)terminalTarget.keyboardClosed()
        if(field!==item||purpose!==kind){layoutPage="letters";pinAlpha=false;resetModifiers()}
        purpose=kind||"text"
        enterLabel=label||((bridge.layouts.purposes[purpose]||bridge.layouts.purposes.text).enter)
        terminalTarget=target||null
        field=item
        if(bridge)bridge.disableIme(item)
        item.forceActiveFocus()
        queueEnsureVisible()
    }
    function queueEnsureVisible(){
        const revision=serial
        Qt.callLater(function(){if(panel.serial===revision&&panel.opened&&panel.field)panel.ensureVisible(panel.field)})
    }
    function hide(keepFocus=false){
        serial++
        const old=terminalTarget,oldField=field
        field=null;terminalTarget=null
        resetModifiers()
        if(old&&typeof old.keyboardClosed==="function")old.keyboardClosed()
        else if(!keepFocus&&oldField&&oldField.activeFocus)oldField.focus=false
    }
    function outsideTap(sceneItem,p){
        if(!opened||!field)return
        const local=mapFromItem(sceneItem,p.x,p.y)
        if(contains(local))return
        const companion=field.keyboardCompanion
        if(companion&&companion.visible&&companion.contains(companion.mapFromItem(sceneItem,p.x,p.y)))return
        const hit=terminalTarget?terminalTarget.keyboardInputArea:field
        const pos=hit.mapFromItem(sceneItem,p.x,p.y)
        if(hit.contains(pos))return
        const revision=serial
        Qt.callLater(function(){if(panel.serial===revision&&panel.opened)panel.hide(true)})
    }
    onBlockedChanged:if(blocked&&repeatTimer)hide()
    onOpenedChanged:if(!opened&&repeatTimer)repeatTimer.stop()
    onFieldChanged:if(!field){serial++;terminalTarget=null;resetModifiers()}
    Connections {
        target:panel.field
        function onActiveFocusChanged(){
            const revision=panel.serial
            if(panel.field&&!panel.field.activeFocus)Qt.callLater(function(){if(panel.serial===revision&&panel.field&&!panel.field.activeFocus)panel.hide(true)})
        }
        function onVisibleChanged(){if(panel.field&&!panel.field.visible)panel.hide()}
        function onEnabledChanged(){if(panel.field&&!panel.field.enabled)panel.hide()}
    }
    function label(key){
        switch(key.action){
        case "shift":return caps?"⇪":"⇧"
        case "backspace":return "⌫"
        case "hide":return "⌄"
        case "enter":return enterLabel
        case "language":return language==="uk"?"УКР":"ENG"
        case "layer":return key.value==="letters"?"АБВ":key.value
        case "text":return key.value===" "?"Пробіл":layoutPage==="letters"&&(shift||caps)?key.value.toUpperCase():key.value
        default:return key.value
        }
    }
    function lit(key){return key.action==="shift"&&(shift||caps)||key.action==="modifier"&&(key.value==="Ctrl"?ctrl:alt)}
    function send(action,value){
        if(!opened||!field||!field.activeFocus)return
        if(action==="enter"&&field.keyboardNext&&field.keyboardNext.visible&&field.keyboardNext.enabled){
            const next=field.keyboardNext
            request(next,next.keyboardPurpose,next.keyboardEnter,null)
            return
        }
        if(terminalTarget){
            const name=action==="backspace"?"Backspace":action==="enter"?"Enter":value
            terminalTarget.key(name,ctrl,alt)
            ctrl=false;alt=false
        }else if(bridge){
            const revision=serial
            bridge.send(field,action,value)
            if(action==="enter"&&purpose!=="multiline"&&serial===revision&&field)hide()
        }
        if(shift)shift=false
        shiftWindow.stop()
        if(opened&&field)queueEnsureVisible()
    }
    function activate(key){
        if(!opened)return
        if(key.action!=="domain")domainOpen=false
        if(key.action==="hide"){hide();return}
        if(key.action==="pinAlpha"||key.action==="pinDigits"){pinAlpha=key.action==="pinAlpha";layoutPage="letters";resetModifiers();return}
        if(key.action==="language"){language=language==="uk"?"en":"uk";layoutPage="letters";resetModifiers();return}
        if(key.action==="layer"){layoutPage=key.value;resetModifiers();return}
        if(key.action==="shift"){
            if(caps){caps=false;shift=false;shiftWindow.stop()}
            else if(shiftWindow.running){caps=true;shift=false;shiftWindow.stop()}
            else{shift=!shift;if(shift)shiftWindow.restart()}
            return
        }
        if(key.action==="modifier"){if(key.value==="Ctrl")ctrl=!ctrl;else alt=!alt;return}
        if(key.action==="domain"){domainOpen=false;send("text",key.value);return}
        send(key.action,key.action==="text"&&key.value!==" "&&layoutPage==="letters"&&(shift||caps)?key.value.toUpperCase():key.value)
    }
    Timer{id:shiftWindow;interval:350}
    property int repeatCount:0
    Timer{
        id:repeatTimer;repeat:true;interval:420
        onTriggered:{
            if(!panel.opened){stop();return}
            panel.send("backspace","")
            panel.repeatCount++
            interval=panel.bridge?panel.bridge.repeatInterval(panel.repeatCount):80
        }
    }
    Rectangle{anchors.fill:parent;color:panel.dark?"#161B24":panel.theme.colorFor("backdrop");border.color:panel.theme.colorFor("line");radius:14}
    Item{
        id:keyArea
        x:10;y:6;width:parent.width-20;height:panel.keyRows.length*(panel.keyHeight+5)
        Repeater{
            model:panel.keyRows
            delegate:Item{
                id:row
                required property var modelData
                required property int index
                x:0;y:index*(panel.keyHeight+5)
                width:keyArea.width;height:panel.keyHeight
                readonly property real spacing:5
                readonly property real units:{let n=0;for(let i=0;i<modelData.length;i++)n+=modelData[i].weight;return Math.max(1,n)}
                readonly property real unitWidth:(width-(modelData.length-1)*spacing)/units
                function keyX(index){let x=index*spacing;for(let i=0;i<index;i++)x+=modelData[i].weight*unitWidth;return x}
                Repeater{
                    model:row.modelData
                    delegate:Rectangle{
                        id:k
                        required property var modelData
                        required property int index
                        x:row.keyX(index);y:0
                        objectName:"shellKey"
                        property string label:panel.label(modelData)
                        property string actionKey:modelData.action
                        property bool filled:panel.lit(modelData)
                        width:row.unitWidth*modelData.weight
                        height:panel.keyHeight;radius:9
                        color:hit.pressed||filled?panel.theme.colorFor("accentSoft"):panel.dark?"#353D49":panel.theme.colorFor("card")
                        Text{
                            anchors.centerIn:parent;text:k.label
                            color:k.filled||hit.pressed?panel.theme.colorFor("primary"):panel.dark?"#F4F6FA":panel.theme.colorFor("primary")
                            font.family:panel.typeface;font.pixelSize:k.label.length>3?17:24
                        }
                        Accessible.role:Accessible.Button
                        Accessible.name:label
                        TapHandler{
                            id:hit;gesturePolicy:TapHandler.DragThreshold;longPressThreshold:.45
                            property bool held:false
                            onPressedChanged:{
                                if(pressed){held=false;if(k.actionKey==="backspace"){panel.repeatCount=0;repeatTimer.interval=420;repeatTimer.start()}}
                                else if(k.actionKey==="backspace"){held=held||panel.repeatCount>0;repeatTimer.stop()}
                            }
                            onLongPressed:if(k.actionKey==="domain"){held=true;panel.domainOpen=true}
                            onTapped:if(!held)panel.activate(k.modelData)
                        }
                    }
                }
            }
        }
    }
    Rectangle{
        visible:panel.domainOpen&&panel.opened
        z:3;anchors.horizontalCenter:parent.horizontalCenter;y:4
        width:parent.width-40;height:64;radius:12;color:panel.theme.colorFor("card")
        MouseArea{anchors.fill:parent}
        Item{
            id:domainArea
            anchors.fill:parent;anchors.margins:4
            Repeater{
                model:panel.bridge?panel.bridge.layouts.domains:[]
                Rectangle{
                    required property string modelData
                    required property int index
                    objectName:"shellDomain"
                    x:index*(width+5);y:0;width:(domainArea.width-15)/4;height:56;radius:8;color:panel.theme.colorFor("accentSoft")
                    Text{anchors.centerIn:parent;text:parent.modelData;color:panel.theme.colorFor("primary");font.pixelSize:20}
                    // MouseArea accepts the press, so the key under the popup never sees it.
                    MouseArea{anchors.fill:parent;onClicked:{panel.domainOpen=false;panel.send("text",parent.modelData)}}
                }
            }
        }
    }
}
