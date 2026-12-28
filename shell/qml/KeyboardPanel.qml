// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id:panel
    objectName:"shellKeyboard"
    required property var theme
    required property string typeface
    property var bridge:null
    property var externalController:null
    property Item field:null
    property Item terminalTarget:null
    property string purpose:"text"
    property string enterLabel:"Готово"
    property string textLanguage:externalController?externalController.textLanguage:"uk"
    property string terminalLanguage:externalController?externalController.terminalLanguage:"en"
    readonly property string effectivePurpose:purpose==="pin"&&pinAlpha?"pin-alpha":purpose
    readonly property bool numeric:bridge?!!(bridge.layouts.purposes[effectivePurpose]||{}).numeric:false
    readonly property var enabledLanguages:bridge?bridge.enabledLanguages:[]
    readonly property string language: {
        // Depend on the enabled list as well as purpose; preserve the saved
        // text/terminal preference across password and numeric fields.
        const count=enabledLanguages.length
        return bridge&&count?bridge.activeLanguage(effectivePurpose,purpose==="terminal"?terminalLanguage:textLanguage):"en"
    }
    readonly property string languageLabel:bridge?(bridge.layouts.languageLabels[language]||"EN"):"EN"
    property var alternateValues:[]
    property string layoutPage:"letters"
    property bool shift:false
    property bool caps:false
    property bool ctrl:false
    property bool alt:false
    property bool domainOpen:false
    property bool trackpadActive:false
    property real trackX:0
    property real trackY:0
    property int trackRevision:-1
    function trackpadAvailable(){
        return opened&&(externalController!==null||!!field&&field.activeFocus)
    }
    function startTrackpad(x,y){
        if(!trackpadAvailable())return false
        trackX=x;trackY=y;trackRevision=serial;trackpadActive=true
        ctrl=false;alt=false;shift=false;shiftWindow.stop();repeatTimer.stop();domainOpen=false;alternateValues=[]
        if(externalController)externalController.suppress_touch()
        return true
    }
    function finishTrackpad(){
        if(trackpadActive&&opened&&externalController)externalController.suppress_touch()
        trackpadActive=false;trackRevision=-1
    }
    function moveTrackpad(x,y){
        if(!trackpadActive||trackRevision!==serial||!trackpadAvailable())return
        // Fixed logical step; bounded work per event. No text or modifiers.
        const horizontal=18,vertical=28
        const verticalAllowed=purpose==="multiline"&&!terminalTarget||
            !!externalController&&(purpose==="text"||purpose==="terminal")
        let dx=Math.max(-32,Math.min(32,Math.trunc((x-trackX)/horizontal)))
        let dy=verticalAllowed?Math.max(-16,Math.min(16,Math.trunc((y-trackY)/vertical))):0
        // Consume this movement once. Do not retry commands refused or
        // invalidated by the helper, in particular in password/PIN/terminal.
        trackX+=dx*horizontal;trackY+=dy*vertical
        if(!verticalAllowed)trackY=y
        function arrows(name,count){
            for(let i=0;i<count;i++){
                if(!panel.trackpadActive||panel.trackRevision!==panel.serial||!panel.trackpadAvailable())return false
                if(panel.externalController)return panel.externalController.send("cursor",name,false,false,count)
                if(panel.terminalTarget)panel.terminalTarget.key(name,false,false)
                else if(!panel.bridge||!panel.bridge.send(panel.field,"cursor",name))return false
            }
            return true
        }
        if(arrows(dx<0?"←":"→",Math.abs(dx)))arrows(dy<0?"↑":"↓",Math.abs(dy))
        if(!externalController)queueEnsureVisible()
    }
    property bool pinAlpha:false
    property bool blocked:false
    property int serial:0
    readonly property bool opened:externalController?externalController.visible&&!blocked:!!field&&!blocked
    readonly property bool dark:purpose==="terminal"
    readonly property var keyRows: {
        const count=enabledLanguages.length
        if(!bridge||!count)return []
        const rows=bridge.keys(effectivePurpose,language,layoutPage)
        // The numeric PIN layout has no literal space. Give it a hold-only
        // cursor key without introducing a character into numeric input.
        if(effectivePurpose==="pin"&&rows.length){
            const result=rows.slice()
            const bottom=result[result.length-1].slice()
            bottom.splice(1,0,{action:"trackpad",value:"",weight:1.6,alternatives:[],inset:0})
            result[result.length-1]=bottom
            return result
        }
        return rows
    }
    readonly property real keyHeight:52
    readonly property real rowGap:5
    readonly property real panelHeight:keyRows.length*keyHeight+Math.max(0,keyRows.length-1)*rowGap
    readonly property real reservedHeight:opened?panelHeight:0
    height:panelHeight
    visible:opened||opacity>0
    opacity:opened?1:0
    enabled:opened
    clip:true
    Behavior on opacity {NumberAnimation{duration:120}}
    transform:Translate{y:panel.opened?0:24;Behavior on y{NumberAnimation{duration:120;easing.type:Easing.OutQuad}}}
    signal ensureVisible(var item)
    function resetModifiers(){trackpadActive=false;trackRevision=-1;shift=false;caps=false;ctrl=false;alt=false;if(shiftWindow)shiftWindow.stop();domainOpen=false;alternateValues=[];if(repeatTimer)repeatTimer.stop()}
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
        if(externalController){externalController.hide();resetModifiers();return}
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
    onOpenedChanged:if(!opened&&repeatTimer){repeatTimer.stop();finishTrackpad()}
    Connections {
        target:panel.externalController
        function onContextChanged(){panel.serial++;panel.layoutPage="letters";panel.pinAlpha=false;panel.resetModifiers()}
    }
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
        case "trackpad":return "↔"
        case "enter":return enterLabel
        case "language":return "🌐"
        case "layer":return purpose==="terminal"?"Fn":key.value==="letters"?(language==="uk"||language==="ru"?"АБВ":"ABC"):key.value
        case "special":return ({PageUp:"PgUp",PageDown:"PgDn",Insert:"Ins",Delete:"Del"})[key.value]||key.value
        case "text":return key.value===" "?(numeric?"Пробіл":""):layoutPage==="letters"&&(shift||caps)?key.value.toUpperCase():key.value
        default:return key.value
        }
    }
    // Кольори нової палітри; клавіатура Термінала завжди темна (нічні токени).
    function tone(name){
        if(!dark)return theme[name]
        const c=theme.rgbaOf(theme.nightTokens[name])
        return Qt.rgba(c[0],c[1],c[2],c[3])
    }
    function keyFace(key){
        if(key.action==="enter")return tone("accent")
        return key.action==="text"||key.action==="domain"||key.action==="trackpad"?tone("keyBg"):tone("keyAlt")
    }
    function lit(key){return (purpose==="terminal"&&key.action==="layer"&&layoutPage==="fn")||key.action==="shift"&&(shift||caps)||key.action==="modifier"&&(key.value==="Ctrl"?ctrl:alt)}
    function send(action,value){
        if(externalController){
            if(!opened)return
            if(!externalController.send(action,value,ctrl,alt))return
            ctrl=false;alt=false
            if(shift)shift=false
            shiftWindow.stop()
            return
        }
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
        if(!opened||trackpadActive||key.action==="trackpad")return
        if(key.action!=="domain"){domainOpen=false;alternateValues=[]}
        if(key.action==="hide"){hide();return}
        if(key.action==="pinAlpha"||key.action==="pinDigits"){pinAlpha=key.action==="pinAlpha";layoutPage="letters";resetModifiers();return}
        if(key.action==="language"){
            if(effectivePurpose==="password"||effectivePurpose==="pin-alpha"||enabledLanguages.length<2)return
            const next=bridge.nextLanguage(effectivePurpose,language)
            if(externalController)externalController.setLanguage(next,purpose==="terminal")
            else if(purpose==="terminal")terminalLanguage=next;else textLanguage=next
            layoutPage="letters";resetModifiers();return
        }
        if(key.action==="layer"){
            layoutPage=key.value
            if(purpose==="terminal"){shift=false;caps=false;shiftWindow.stop();repeatTimer.stop()}
            else resetModifiers()
            return
        }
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
    Rectangle{anchors.fill:parent;color:panel.tone("canvasDeep")}
    Rectangle{width:parent.width;height:1;color:panel.tone("borderStrong")}
    Rectangle {
        objectName:"externalInputBusy"
        visible:panel.opened&&!!panel.externalController&&panel.externalController.inputBusy
        z:5;enabled:false
        anchors.horizontalCenter:parent.horizontalCenter;y:6
        width:180;height:48;radius:9
        color:panel.tone("surfaceRaised")
        border.color:panel.tone("borderStrong")
        Text {
            anchors.centerIn:parent;text:"Зайнято"
            font.family:panel.theme.fontFamily;font.pixelSize:20
            color:panel.tone("ink")
        }
    }
    Item{
        id:keyArea
        objectName:"shellKeyArea"
        // Keep the initiating MouseArea alive and enabled while its
        // exclusive grab follows the finger across the whole panel.
        opacity:panel.trackpadActive?0:1
        anchors.fill:parent
        Repeater{
            model:panel.keyRows
            delegate:Item{
                id:row
                required property var modelData
                required property int index
                x:0;y:index*(panel.keyHeight+panel.rowGap)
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
                        readonly property bool trackKey:modelData.action==="trackpad"||
                            modelData.action==="text"&&modelData.value===" "
                        width:row.unitWidth*modelData.weight
                        height:panel.keyHeight;radius:panel.theme.radiusControl
                        readonly property bool down:hit.pressed||spaceHit.pressed
                        readonly property bool solid:filled||modelData.action==="enter"
                        readonly property color face:filled?panel.tone("accent"):panel.keyFace(modelData)
                        readonly property color ink:solid?panel.tone("accentInk"):panel.tone("ink")
                        color:down?(solid?panel.tone("accentHover"):Qt.tint(face,panel.tone("accentSoft"))):face
                        border.width:down?2:1
                        border.color:down?panel.tone("accent"):solid?face:panel.tone("keyBorder")
                        Text{
                            anchors.centerIn:parent;text:k.label;visible:k.actionKey!=="language"
                            color:k.ink
                            font.family:panel.theme.fontFamily;font.pixelSize:k.label.length>3?17:24
                            font.weight:Font.Medium
                        }
                        // Vector globe: no emoji font dependency on the tablet.
                        Loader {
                            anchors.centerIn:parent;width:28;height:28
                            active:k.actionKey==="language"
                            sourceComponent:Item {
                                readonly property color ink:k.ink
                                Rectangle{anchors.fill:parent;radius:14;color:"transparent";border.width:2;border.color:parent.ink}
                                Rectangle{anchors.centerIn:parent;width:12;height:28;radius:6;color:"transparent";border.width:1.5;border.color:parent.ink}
                                Rectangle{anchors.centerIn:parent;width:26;height:2;color:parent.ink}
                                Rectangle{anchors.horizontalCenter:parent.horizontalCenter;y:7;width:21;height:1.5;color:parent.ink}
                                Rectangle{anchors.horizontalCenter:parent.horizontalCenter;y:19.5;width:21;height:1.5;color:parent.ink}
                            }
                        }
                        Text {
                            objectName:"shellSpaceLanguage"
                            visible:!panel.numeric&&k.modelData.action==="text"&&k.modelData.value===" "
                            anchors.right:parent.right;anchors.bottom:parent.bottom;anchors.margins:6
                            text:panel.trackpadActive?"↔":panel.languageLabel;font.pixelSize:13;font.family:panel.theme.fontFamily
                            color:panel.tone("inkMuted")
                        }
                        Accessible.role:Accessible.Button
                        Accessible.name:k.actionKey==="language"?"Наступна мова":k.actionKey==="trackpad"?"Трекпад — утримуйте":k.modelData.value===" "&&!panel.numeric?"Пробіл · "+panel.languageLabel:label
                        MouseArea {
                            id:spaceHit;anchors.fill:parent;enabled:k.trackKey&&(!panel.trackpadActive||held)
                            preventStealing:true
                            property bool held:false
                            property bool moved:false
                            property point origin:Qt.point(0,0)
                            onPressed:function(mouse){held=false;moved=false;origin=mapToItem(panel,mouse.x,mouse.y)}
                            onPressAndHold:function(mouse){
                                const pos=mapToItem(panel,mouse.x,mouse.y)
                                if(!moved){held=true;panel.startTrackpad(pos.x,pos.y)}
                            }
                            pressAndHoldInterval:450
                            onPositionChanged:function(mouse){
                                if(!pressed)return
                                const pos=mapToItem(panel,mouse.x,mouse.y)
                                if(held)panel.moveTrackpad(pos.x,pos.y)
                                else if(Math.abs(pos.x-origin.x)>12||Math.abs(pos.y-origin.y)>12)moved=true
                            }
                            onReleased:{panel.finishTrackpad();if(!held&&!moved)panel.activate(k.modelData)}
                            onCanceled:{panel.finishTrackpad();held=false;moved=true}
                        }
                        TapHandler{
                            id:hit;enabled:!k.trackKey&&!panel.trackpadActive;gesturePolicy:TapHandler.DragThreshold;longPressThreshold:.45
                            property bool held:false
                            onPressedChanged:{
                                if(pressed){held=false;if(k.actionKey==="backspace"){panel.repeatCount=0;repeatTimer.interval=420;repeatTimer.start()}}
                                else if(k.actionKey==="backspace"){held=held||panel.repeatCount>0;repeatTimer.stop()}
                            }
                            onLongPressed:{
                                const alternatives=k.actionKey==="domain"?panel.bridge.layouts.domains:k.modelData.alternatives
                                if(alternatives&&alternatives.length){
                                    held=true
                                    const choices=[]
                                    for(let i=0;i<alternatives.length;i++){
                                        const v=alternatives[i]
                                        choices.push((panel.shift||panel.caps)&&panel.layoutPage==="letters"?(v==="ß"?"ẞ":v.toUpperCase()):v)
                                    }
                                    panel.alternateValues=choices
                                    panel.domainOpen=true
                                }
                            }
                            onTapped:if(!held)panel.activate(k.modelData)
                        }
                    }
                }
            }
        }
    }
    Rectangle {
        objectName:"shellTrackpad"
        anchors.fill:parent;anchors.margins:6;radius:12
        visible:panel.trackpadActive&&panel.opened
        enabled:false;z:4
        color:panel.tone("surface")
        border.color:panel.tone("borderStrong")
        Text {
            anchors.centerIn:parent
            text:"↔  Переміщення курсора"
            font.family:panel.theme.fontFamily;font.pixelSize:24
            color:panel.tone("inkMuted")
        }
    }
    Rectangle{
        visible:panel.domainOpen&&panel.opened
        z:3;anchors.horizontalCenter:parent.horizontalCenter;y:4
        width:parent.width-40;height:64;radius:panel.theme.radiusPanel;color:panel.tone("surfaceRaised")
        border.width:1;border.color:panel.tone("borderStrong")
        MouseArea{anchors.fill:parent}
        Item{
            id:domainArea
            anchors.fill:parent;anchors.margins:4
            Repeater{
                model:panel.alternateValues
                Rectangle{
                    required property string modelData
                    required property int index
                    objectName:"shellDomain"
                    x:index*(width+5);y:0;width:(domainArea.width-5*Math.max(0,panel.alternateValues.length-1))/Math.max(1,panel.alternateValues.length);height:56;radius:panel.theme.radiusSmall;color:panel.tone("accentSoft")
                    Text{anchors.centerIn:parent;text:parent.modelData;color:panel.tone("ink");font.family:panel.theme.fontFamily;font.pixelSize:20}
                    // MouseArea accepts the press, so the key under the popup never sees it.
                    MouseArea{anchors.fill:parent;onClicked:{const value=parent.modelData;panel.domainOpen=false;panel.send("text",value);panel.alternateValues=[]}}
                }
            }
        }
    }
}
