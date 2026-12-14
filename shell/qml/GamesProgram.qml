// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

FocusScope {
    id: page
    objectName: "gamesProgram"
    required property var theme
    required property string typeface
    required property var controller
    property bool presented: visible && enabled
    property bool initialized: false
    property bool zoom: false
    property bool confirming: false
    property bool discardPrompt: false
    signal closeRequested()
    property int confirmOption: 0
    readonly property bool gameVisible: presented && visible && !confirming
    readonly property string kind: controller ? controller.kind : ""
    readonly property var gameState: controller ? controller.board : ({})
    readonly property var records: controller ? controller.scores : ({})
    readonly property var titles: ({merge:"Злиття",mines:"Сапер",cards:"Пасьянс",snake:"Змійка"})
    readonly property var speeds: ["Спокійна","Звичайна","Швидка"]
    readonly property var levels: ["8×8","12×12","12×20"]
    focus: true

    function recordText(game) {
        if (game === "mines") {
            const times = records.mines || []
            return levels.map((label,i)=>label + ": " + (times[i] === null || times[i] === undefined ? "—" : times[i] + " с")).join("  ·  ")
        }
        if (game === "cards") return "Перемоги: " + (records.cards || 0)
        return "Рекорд: " + (records[game] || 0)
    }
    function choose(game) {
        zoom = false
        controller.select(game)
        page.forceActiveFocus()
    }
    function back() {
        if (confirming) { confirming = false; discardPrompt = false; return true }
        if (controller && controller.back()) { zoom = false; return true }
        return false
    }
    function requestNew(option) { discardPrompt = false; confirmOption = option; confirming = true }
    function requestDiscard() { discardPrompt = true; confirming = true }
    function restart() {
        if (discardPrompt) {
            controller.discardUnsaved()
            discardPrompt = false
            confirming = false
            closeRequested()
            return
        }
        confirming = false
        controller.restart(confirmOption)
        page.forceActiveFocus()
    }
    function syncPresented() {
        if (initialized && controller) controller.setPresented(gameVisible)
    }
    onGameVisibleChanged: syncPresented()
    onControllerChanged: syncPresented()
    Component.onCompleted: { initialized = true; syncPresented() }
    onKindChanged: { field.clearDrag(); field.requestPaint() }
    onGameStateChanged: field.requestPaint()
    Keys.onPressed: function(ev) {
        if (!gameVisible || (kind !== "merge" && kind !== "snake")) return
        const directions = ({[Qt.Key_Left]:"left",[Qt.Key_Right]:"right",[Qt.Key_Up]:"up",[Qt.Key_Down]:"down"})
        if (directions[ev.key]) {
            if (!ev.isAutoRepeat || kind === "merge") field.sendDirection(directions[ev.key])
            ev.accepted = true
        }
    }

    Item {
        anchors.fill: parent
        visible: page.kind === ""
        enabled: visible && page.gameVisible
        Grid {
            id: menu
            width: parent.width
            columns: 2; spacing: 12
            Repeater {
                model: ["merge","mines","cards","snake"]
                delegate: Rectangle {
                    required property string modelData
                    width: (menu.width-menu.spacing)/2
                    height: Math.max(104, Math.min(220, (page.height-60-menu.spacing)/2))
                    objectName:"gamesTile"
                    radius: page.theme.cardRadius
                    color: page.theme.colorFor("card")
                    border.width: 1; border.color: page.theme.colorFor("line")
                    SettingText {
                        x: 16; y: 8; width: parent.width-32; height: parent.height*.45
                        theme: page.theme; typeface: page.typeface; metric: theme.typeScale.title1
                        text: page.titles[parent.modelData]
                    }
                    SettingText {
                        x:16; y:parent.height*.45; width:parent.width-32; height:parent.height*.48
                        theme:page.theme; typeface:page.typeface; role:"muted"
                        text:page.recordText(parent.modelData)
                        metric:theme.typeScale.callout
                    }
                    MouseArea { anchors.fill:parent; onClicked:page.choose(parent.modelData) }
                    Accessible.role: Accessible.Button
                    Accessible.name: page.titles[modelData]
                }
            }
        }
        SettingText {
            anchors.bottom:parent.bottom; width:parent.width-(discardMenu.visible?discardMenu.width+8:0); height:52
            theme:page.theme; typeface:page.typeface; role:"criticalFill"
            text:page.controller ? page.controller.warning : ""
        }
        SettingButton {
            id:discardMenu
            anchors.right:parent.right;anchors.bottom:parent.bottom
            width:226;height:52;theme:page.theme;typeface:page.typeface
            label:"Вийти без запису";filled:true;role:"criticalFill"
            visible:!!page.controller && page.controller.saveFailed
            onClicked:page.requestDiscard()
        }
    }

    readonly property string status: {
        const d = gameState
        if (kind === "merge") return (d.ended ? "Ходів немає · " : d.goal ? "2048 досягнуто · " : "") + "Рахунок: " + d.score + " · " + recordText(kind)
        if (kind === "mines") return (d.status === "won" ? "Перемога · " : d.status === "lost" ? "Міна · " : "") + "Прапорці: " + d.flags + "/" + d.count + " · " + d.elapsed + " с"
        if (kind === "cards") return (d.won ? "Перемога · " : "") + recordText(kind) + " · Колода: " + d.stock
        if (kind === "snake") return (d.ended ? "Гру завершено · " : d.paused ? "Пауза · " : "") + "Рахунок: " + d.score + " · " + recordText(kind)
        return ""
    }
    readonly property string help: {
        if (kind === "merge") return "Змах або стрілка · рівні плитки об'єднуються"
        if (kind === "mines") return "Дотик: відкрити · утримання: прапорець · цифра: акорд"
        if (kind === "cards") return "Перетягніть карту або стос · дотик: хід на дім"
        if (kind === "snake") return "Змах або стрілка · початок і пауза кнопкою"
        return ""
    }
    readonly property var actions: {
        const d=gameState
        if (kind === "merge") return [{label:"Нова гра",op:"new",option:0},{label:"Скасувати",op:"undo",active:d.undo}]
        if (kind === "mines") return [
            {label:"Нова гра",op:"new",option:d.level},
            {label:levels[0],op:"new",option:0},{label:levels[1],op:"new",option:1},{label:levels[2],op:"new",option:2},
            {label:zoom?"До поля":"Збільшити",op:"zoom"}]
        if (kind === "cards") return [
            {label:"Нова гра",op:"new",option:d.draw},{label:"Скасувати",op:"undo",active:d.undo},
            {label:"Здача: "+d.draw,op:"new",option:d.draw===1?3:1},
            {label:"Завершити",op:"finish",active:d.allOpen&&!d.won}]
        if (kind === "snake") return [
            {label:"Нова гра",op:"new",option:d.speed},{label:d.paused?"Почати":"Пауза",op:"pause",active:!d.ended},
            {label:speeds[d.speed],op:"speed"}]
        return []
    }
    function act(action) {
        if (action.op === "new") requestNew(action.option)
        else if (action.op === "undo") controller.undo()
        else if (action.op === "zoom") { zoom=!zoom; boardScroll.contentX=0; boardScroll.contentY=0 }
        else if (action.op === "pause") controller.pauseSnake()
        else if (action.op === "speed") controller.setSnakeSpeed((gameState.speed+1)%3)
        else if (action.op === "finish") controller.finishCards()
        page.forceActiveFocus()
    }

    Item {
        anchors.fill:parent
        visible:page.kind !== ""
        enabled:visible && page.gameVisible
        SettingText {
            id: gameStatus
            x:0; y:0; width:parent.width; height:40
            theme:page.theme; typeface:page.typeface; metric:theme.typeScale.title2
            text:(page.titles[page.kind] || "") + " · " + page.status
            maximumLineCount:1; elide:Text.ElideRight
        }
        Row {
            id: toolbar
            x:0;y:44;width:parent.width;height:52;spacing:6
            Repeater {
                model:page.actions.length
                delegate: SettingButton {
                    required property int index
                    readonly property var action:page.actions[index] || ({})
                    objectName:"gamesAction"
                    width:(toolbar.width-(page.actions.length-1)*toolbar.spacing)/Math.max(1,page.actions.length)
                    height:52
                    theme:page.theme; typeface:page.typeface; filled:true
                    label:action.label || ""; enabled:!!action.op && action.active!==false
                    onClicked:page.act(action)
                }
            }
        }
        Flickable {
            id: boardScroll
            objectName:"gamesBoardScroll"
            x:0;y:104;width:parent.width;height:Math.max(100,parent.height-y-60)
            clip:true
            interactive: page.kind==="mines" && page.zoom
            boundsBehavior:Flickable.StopAtBounds
            contentWidth: field.width;contentHeight:field.height
            Canvas {
                id: field
                objectName:"gamesBoard"
                width:page.kind==="mines" && page.zoom ? Math.max(boardScroll.width, visualCols*48+4) : boardScroll.width
                height:page.kind==="mines" && page.zoom ? Math.max(boardScroll.height, visualRows*48+4) : boardScroll.height
                readonly property bool transposed: (page.kind==="mines" || page.kind==="snake") && boardScroll.width>boardScroll.height*1.6
                readonly property int cols: page.kind==="merge"?4:(page.gameState.cols||1)
                readonly property int rows: page.kind==="merge"?4:(page.gameState.rows||1)
                readonly property int visualCols: transposed?rows:cols
                readonly property int visualRows: transposed?cols:rows
                readonly property real cell: Math.max(1,Math.floor(Math.min((width-4)/visualCols,(height-4)/visualRows)))
                readonly property real gridLeft: (width-cell*visualCols)/2
                readonly property real gridTop: (height-cell*visualRows)/2
                readonly property int logicalCells:page.kind==="cards"?52:cols*rows
                readonly property real cardW:Math.min((width-36)/7, Math.max(48,height*.27))
                readonly property real cardH:cardW*1.3
                readonly property real cardGap:6
                readonly property real cardLeft:(width-7*cardW-6*cardGap)/2
                readonly property real tableauY:cardH+14
                property var dragSource:null
                property real pressX:0
                property real pressY:0
                property real dragX:0
                property real dragY:0
                property bool moved:false
                property bool held:false
                function clearDrag(){dragSource=null;moved=false;held=false;requestPaint()}
                onWidthChanged: requestPaint()
                onHeightChanged: requestPaint()
                onTransposedChanged: requestPaint()
                Connections {
                    target:page.theme
                    function onBlendChanged(){field.requestPaint()}
                }
                function ink(role){return String(page.theme.colorFor(role))}
                function box(ctx,x,y,w,h,fill,stroke,r) {
                    const radius=Math.max(0,Math.min(r,w/2,h/2))
                    ctx.beginPath();ctx.moveTo(x+radius,y);ctx.lineTo(x+w-radius,y)
                    ctx.quadraticCurveTo(x+w,y,x+w,y+radius);ctx.lineTo(x+w,y+h-radius)
                    ctx.quadraticCurveTo(x+w,y+h,x+w-radius,y+h);ctx.lineTo(x+radius,y+h)
                    ctx.quadraticCurveTo(x,y+h,x,y+h-radius);ctx.lineTo(x,y+radius)
                    ctx.quadraticCurveTo(x,y,x+radius,y);ctx.closePath()
                    ctx.fillStyle=fill;ctx.fill()
                    if(stroke){ctx.strokeStyle=stroke;ctx.lineWidth=1;ctx.stroke()}
                }
                function label(ctx,t,x,y,size,color,limit){
                    ctx.font=Math.floor(size)+'px "Liberation Sans"'
                    ctx.textAlign="center";ctx.textBaseline="middle";ctx.fillStyle=color
                    ctx.fillText(String(t),x,y,limit)
                }
                function disk(ctx,x,y,r,color) {
                    ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.fillStyle=color;ctx.fill()
                }
                function cellPoint(index) {
                    const x=index%cols,y=Math.floor(index/cols)
                    return {x:gridLeft+(transposed?y:x)*cell,y:gridTop+(transposed?x:y)*cell}
                }
                function cellAt(x,y){
                    const c=Math.floor((x-gridLeft)/cell),r=Math.floor((y-gridTop)/cell)
                    if(c<0||r<0||c>=visualCols||r>=visualRows)return -1
                    return transposed?c*cols+r:r*cols+c
                }
                function sendDirection(dir) {
                    if (transposed && page.kind==="snake")
                        dir=({left:"up",right:"down",up:"left",down:"right"})[dir]
                    page.controller.direction(dir)
                }
                function grid(ctx){
                    const d=page.gameState
                    const count=cols*rows
                    if(page.kind==="snake"){
                        ctx.fillStyle=ink("accentSoft")
                        ctx.fillRect(gridLeft,gridTop,visualCols*cell,visualRows*cell)
                        ctx.beginPath()
                        for(let c=0;c<=visualCols;c++){
                            const x=gridLeft+c*cell
                            ctx.moveTo(x,gridTop);ctx.lineTo(x,gridTop+visualRows*cell)
                        }
                        for(let r=0;r<=visualRows;r++){
                            const y=gridTop+r*cell
                            ctx.moveTo(gridLeft,y);ctx.lineTo(gridLeft+visualCols*cell,y)
                        }
                        ctx.strokeStyle=ink("line");ctx.lineWidth=.5;ctx.globalAlpha=.3
                        ctx.stroke();ctx.globalAlpha=1
                        if(d.food>=0){const p=cellPoint(d.food);disk(ctx,p.x+cell/2,p.y+cell/2,cell*.32,ink("lowFill"))}
                        for(let i=d.body.length-1;i>=0;i--){
                            const p=cellPoint(d.body[i])
                            box(ctx,p.x+1,p.y+1,cell-2,cell-2,ink(i?"card":"accent"),ink("line"),cell*.22)
                        }
                        return
                    }
                    for(let i=0;i<count;i++){
                        const p=cellPoint(i),x=p.x,y=p.y, pad=page.kind==="snake"?1:Math.max(1,Math.min(4,cell*.04))
                        if(page.kind==="merge"){
                            const v=d.cells[i]
                            box(ctx,x+pad,y+pad,cell-2*pad,cell-2*pad,ink(v?"card":"accentSoft"),v?ink("line"):null,Math.min(14,cell*.12))
                            if(v){
                                const ratio=Math.min(1,Math.log2(v)/11)
                                ctx.globalAlpha=.12+ratio*.28
                                box(ctx,x+pad,y+pad,cell-2*pad,cell-2*pad,ink("accent"),null,Math.min(14,cell*.12))
                                ctx.globalAlpha=1
                                label(ctx,v,x+cell/2,y+cell/2,Math.max(12,Math.min(42,cell*.32,cell*1.35/String(v).length)),ink("primary"),cell-8)
                            }
                        }else if(page.kind==="mines"){
                            const v=d.cells[i]
                            box(ctx,x+pad,y+pad,cell-2*pad,cell-2*pad,ink(v>=0?"accentSoft":"card"),ink(v===-3?"criticalFill":"line"),Math.min(5,cell*.10))
                            if(v>0)label(ctx,v,x+cell/2,y+cell/2,Math.max(11,cell*.54),ink("primary"),cell-4)
                            if(v===-3)disk(ctx,x+cell/2,y+cell/2,cell*.24,ink("criticalFill"))
                            if(v===-2){
                                ctx.fillStyle=ink("accent");ctx.fillRect(x+cell*.31,y+cell*.24,Math.max(2,cell*.08),cell*.57)
                                ctx.beginPath();ctx.moveTo(x+cell*.38,y+cell*.24);ctx.lineTo(x+cell*.78,y+cell*.39)
                                ctx.lineTo(x+cell*.38,y+cell*.54);ctx.closePath();ctx.fill()
                            }
                        }
                    }
                }
                function columnX(i){return cardLeft+i*(cardW+cardGap)}
                function pileStep(n){return Math.max(5,Math.min(34,(height-tableauY-cardH-4)/Math.max(1,n-1)))}
                function suitShape(ctx,s,x,y,r,color){
                    ctx.fillStyle=color
                    if(s===1){
                        ctx.beginPath();ctx.moveTo(x,y-r);ctx.lineTo(x+r*.75,y);ctx.lineTo(x,y+r);ctx.lineTo(x-r*.75,y);ctx.closePath();ctx.fill()
                    }else if(s===2||s===3){
                        ctx.save();ctx.translate(x,y);if(s===3)ctx.rotate(Math.PI)
                        ctx.beginPath();ctx.moveTo(0,r);ctx.bezierCurveTo(-r*.25,r*.65,-r*1.15,0,-r*.92,-r*.5)
                        ctx.bezierCurveTo(-r*.76,-r*1.02,-r*.23,-r*.99,0,-r*.49)
                        ctx.bezierCurveTo(r*.23,-r*.99,r*.76,-r*1.02,r*.92,-r*.5)
                        ctx.bezierCurveTo(r*1.15,0,r*.25,r*.65,0,r);ctx.closePath();ctx.fill();ctx.restore()
                        if(s===3){ctx.fillStyle=color;ctx.fillRect(x-r*.16,y+r*.25,r*.32,r*.72)}
                    }else{
                        disk(ctx,x,y-r*.44,r*.50,color);disk(ctx,x-r*.45,y+r*.12,r*.50,color);disk(ctx,x+r*.45,y+r*.12,r*.50,color)
                        ctx.fillStyle=color;ctx.fillRect(x-r*.14,y+r*.16,r*.28,r*.76)
                    }
                }
                function card(ctx,c,x,y,hidden){
                    box(ctx,x,y,cardW,cardH,ink(hidden?"accentSoft":"card"),ink("line"),8)
                    if(hidden){
                        box(ctx,x+cardW*.18,y+cardH*.15,cardW*.64,cardH*.70,ink("accentSoft"),ink("accent"),6)
                        return
                    }
                    const s=Math.floor(c/13),r=c%13+1, color=ink(s===1||s===2?"criticalFill":"primary")
                    const text=({1:"A",11:"J",12:"Q",13:"K"})[r]||String(r)
                    label(ctx,text,x+cardW*.24,y+Math.min(14,cardH*.19),Math.min(23,cardW*.28),color,cardW*.42)
                    suitShape(ctx,s,x+cardW*.73,y+Math.min(14,cardH*.19),Math.min(9,cardW*.12),color)
                    suitShape(ctx,s,x+cardW*.5,y+cardH*.59,Math.min(18,cardW*.23),color)
                }
                function slot(ctx,x,y,text){
                    box(ctx,x,y,cardW,cardH,ink("accentSoft"),ink("line"),8)
                    if(text)label(ctx,text,x+cardW/2,y+cardH/2,Math.min(16,cardW*.22),ink("muted"),cardW-4)
                }
                function cards(ctx){
                    const d=page.gameState
                    const stockX=columnX(0),wasteX=columnX(1)
                    if(d.stock){
                        card(ctx,0,stockX,2,true)
                        label(ctx,d.stock,stockX+cardW/2,2+cardH/2,Math.min(18,cardW*.24),ink("primary"),cardW-8)
                    }else slot(ctx,stockX,2,"Знову")
                    slot(ctx,wasteX,2,"Скид")
                    if(d.waste.length){
                        // Only the top card may be moved; the other two are a small fan.
                        const offset=Math.min(8,cardW*.11)
                        for(let i=0;i<d.waste.length;i++)card(ctx,d.waste[i],wasteX+i*offset,2,false)
                    }
                    for(let s=0;s<4;s++){
                        const x=columnX(s+3),p=d.homes[s]
                        if(p.length)card(ctx,p[p.length-1],x,2,false)
                        else {slot(ctx,x,2,"");suitShape(ctx,s,x+cardW/2,2+cardH/2,Math.min(16,cardW*.22),ink("muted"))}
                    }
                    for(let i=0;i<7;i++){
                        const p=d.tableau[i],x=columnX(i),step=pileStep(p.length)
                        if(!p.length)slot(ctx,x,tableauY,"K")
                        for(let j=0;j<p.length;j++){
                            if(moved&&dragSource&&dragSource.source===i&&j>=dragSource.start)ctx.globalAlpha=.35
                            card(ctx,p[j],x,tableauY+j*step,j<d.hidden[i])
                            ctx.globalAlpha=1
                        }
                    }
                    if(moved&&dragSource&&dragSource.source!==7){
                        const src=dragSource.source
                        const stack=src<7?d.tableau[src].slice(dragSource.start):src===8?d.waste.slice(-1):d.homes[src-9].slice(-1)
                        ctx.globalAlpha=.85
                        for(let j=0;j<stack.length;j++)card(ctx,stack[j],dragX-dragSource.offsetX,dragY-dragSource.offsetY+j*Math.min(26,pileStep(stack.length)),false)
                        ctx.globalAlpha=1
                    }
                }
                function hitCard(x,y){
                    const d=page.gameState
                    if(y>=2&&y<=2+cardH){
                        if(x>=columnX(0)&&x<=columnX(0)+cardW)return {source:7,start:0,offsetX:0,offsetY:0}
                        const wx=columnX(1)+Math.max(0,d.waste.length-1)*Math.min(8,cardW*.11)
                        if(d.wasteCount&&x>=wx&&x<=wx+cardW)return {source:8,start:d.wasteCount-1,offsetX:x-wx,offsetY:y-2}
                        for(let i=0;i<4;i++){
                            const cx=columnX(i+3),p=d.homes[i]
                            if(p.length&&x>=cx&&x<=cx+cardW)return {source:i+9,start:p.length-1,offsetX:x-cx,offsetY:y-2}
                        }
                    }else if(y>=tableauY){
                        for(let i=0;i<7;i++){
                            const cx=columnX(i),p=d.tableau[i],step=pileStep(p.length)
                            if(x<cx||x>cx+cardW||!p.length||y>tableauY+(p.length-1)*step+cardH)continue
                            const start=Math.min(p.length-1,Math.floor((y-tableauY)/step))
                            if(start>=d.hidden[i])return {source:i,start:start,offsetX:x-cx,offsetY:y-tableauY-start*step}
                        }
                    }
                    return null
                }
                function destCard(x,y){
                    if(y>=2&&y<=2+cardH){
                        for(let i=0;i<4;i++)if(x>=columnX(i+3)&&x<=columnX(i+3)+cardW)return i+9
                    }else if(y>=tableauY&&y<=height){
                        for(let i=0;i<7;i++)if(x>=columnX(i)&&x<=columnX(i)+cardW)return i
                    }
                    return -1
                }
                onPaint: {
                    const ctx=getContext("2d")
                    ctx.clearRect(0,0,width,height)
                    if(!page.kind||!page.controller)return
                    if(page.kind==="cards")cards(ctx)
                    else if(page.kind==="merge"||page.kind==="mines"||page.kind==="snake")grid(ctx)
                }
                MouseArea {
                    anchors.fill:parent
                    enabled:page.gameVisible && !!page.kind
                    pressAndHoldInterval:500
                    preventStealing:page.kind!=="mines"
                    onPressed:function(mouse){
                        field.pressX=mouse.x;field.pressY=mouse.y
                        field.dragX=mouse.x;field.dragY=mouse.y
                        field.moved=false;field.held=false
                        field.dragSource=page.kind==="cards"?field.hitCard(mouse.x,mouse.y):null
                    }
                    onPositionChanged:function(mouse){
                        if(!pressed)return
                        field.dragX=mouse.x;field.dragY=mouse.y
                        if(Math.hypot(mouse.x-field.pressX,mouse.y-field.pressY)>12)field.moved=true
                        if(page.kind==="cards"&&field.dragSource)field.requestPaint()
                    }
                    onPressAndHold:function(mouse){
                        if(page.kind==="mines"&&!field.moved){
                            field.held=true
                            const i=field.cellAt(mouse.x,mouse.y)
                            if(i>=0)page.controller.mine(i,true)
                        }
                    }
                    onReleased:function(mouse){
                        const dx=mouse.x-field.pressX,dy=mouse.y-field.pressY
                        const moved=field.moved||Math.hypot(dx,dy)>12
                        if(page.kind==="merge"||page.kind==="snake"){
                            if(moved)field.sendDirection(Math.abs(dx)>Math.abs(dy)?(dx>0?"right":"left"):(dy>0?"down":"up"))
                        }else if(page.kind==="mines"&&!field.held&&!moved){
                            const i=field.cellAt(mouse.x,mouse.y)
                            if(i>=0)page.controller.mine(i,false)
                        }else if(page.kind==="cards"&&field.dragSource){
                            const s=field.dragSource
                            if(s.source===7){if(!moved)page.controller.deal()}
                            else if(moved){
                                const target=field.destCard(mouse.x,mouse.y)
                                if(target>=0)page.controller.cardMove(s.source,s.start,target)
                            }else page.controller.cardHome(s.source,s.start)
                        }
                        field.clearDrag();page.forceActiveFocus()
                    }
                    onCanceled:field.clearDrag()
                }
            }
        }
        SettingText {
            anchors.bottom:parent.bottom;width:parent.width-(discardGame.visible?discardGame.width+8:0);height:56
            theme:page.theme;typeface:page.typeface;metric:theme.typeScale.callout
            role:page.controller&&page.controller.warning?"criticalFill":"muted"
            text:page.controller&&page.controller.warning?page.controller.warning:page.help
            maximumLineCount:2;elide:Text.ElideRight
        }
        SettingButton {
            id:discardGame
            anchors.right:parent.right;anchors.bottom:parent.bottom
            width:226;height:52;theme:page.theme;typeface:page.typeface
            label:"Вийти без запису";filled:true;role:"criticalFill"
            visible:!!page.controller && page.controller.saveFailed
            onClicked:page.requestDiscard()
        }
    }
    Item {
        anchors.fill:parent;z:20;visible:page.confirming
        Rectangle {anchors.fill:parent;color:page.theme.colorFor("backdrop");opacity:.94}
        MouseArea {anchors.fill:parent}
        Rectangle {
            anchors.centerIn:parent;width:Math.min(480,parent.width-24);height:204
            radius:page.theme.cardRadius;color:page.theme.colorFor("card")
            SettingText {
                x:16;y:14;width:parent.width-32;height:90
                theme:page.theme;typeface:page.typeface;metric:theme.typeScale.title2
                text:page.discardPrompt?"Вийти без збереження змін? Попередній файл не буде змінено.":"Почати нову партію? Поточну буде втрачено."
            }
            Row {
                x:16;y:126;width:parent.width-32;height:52;spacing:8
                SettingButton {
                    width:(parent.width-8)/2;height:52;theme:page.theme;typeface:page.typeface
                    label:"Скасувати";filled:true;onClicked:{page.confirming=false;page.discardPrompt=false}
                }
                SettingButton {
                    width:(parent.width-8)/2;height:52;theme:page.theme;typeface:page.typeface
                    label:page.discardPrompt?"Вийти":"Почати";filled:true;onClicked:page.restart()
                }
            }
        }
    }
}
