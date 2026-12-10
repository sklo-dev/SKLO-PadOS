// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import "TerminalGrid.js" as GridMetrics

Item {
    id: terminal
    objectName: "terminalProgram"
    required property var theme
    required property string typeface
    required property var controller
    signal keyboardRequested()
    signal keyboardHideRequested()
    signal backRequested()
    property real keyboardHeightLimit: 580
    property bool menuOpen: false
    property bool showHint: false
    property bool symbolsOpen: false
    property point menuPoint: Qt.point(0,0)
    readonly property bool keyboardActive: visible && enabled && keyboardWanted && (Qt.inputMethod.visible || (!!input && input.activeFocus))
    readonly property int sessionCount: controller ? controller.tabs.length : 0
    property bool keyboardWanted: false
    property bool qtKeyboardSeen: false
    property bool ctrl: false
    property bool alt: false
    property int fontSize: 18
    property int firstRow: -1
    property int lastRow: -1
    readonly property color ink: theme.colorFor("primary")
    readonly property color paper: theme.colorFor("backdrop")
    readonly property int rowCount: controller ? controller.rows.count : 0
    readonly property bool confirming: !!controller && controller.confirmation !== ""
    readonly property real cell: grid && grid.measuredCell > 0 ? grid.measuredCell : Math.max(1,Math.ceil(metrics ? metrics.advanceWidth("M") : fontSize))
    readonly property real line: Math.max(1, Math.ceil(metrics.height+2))
    function clearSelection() { firstRow = -1; lastRow = -1 }
    function clearModifiers() { ctrl = false; alt = false }
    function focusInput() {
        if (confirming || !controller || controller.selected < 0) return
        clearSelection()
        showHint=false
        if (!keyboardWanted) qtKeyboardSeen=Qt.inputMethod.visible
        keyboardWanted = true
        input.forceActiveFocus()
        keyboardRequested()
    }
    function hideInput() {
        clearModifiers()
        symbolsOpen=false
        keyboardWanted = false
        qtKeyboardSeen=false
        input.text = ""
        input.focus = false
        keyboardHideRequested()
    }
    function back() {
        if (confirming) { controller.cancel(); return true }
        if (menuOpen) { menuOpen=false; return true }
        if (symbolsOpen) { symbolsOpen=false; return true }
        if (firstRow >= 0) { clearSelection(); return true }
        if (keyboardWanted) { hideInput(); return true }
        return false
    }
    function key(name, physicalCtrl, physicalAlt) {
        if (!controller || confirming || menuOpen) return
        clearSelection()
        controller.key(name, ctrl || physicalCtrl, alt || physicalAlt)
        clearModifiers()
        if (keyboardWanted) input.forceActiveFocus()
    }
    function copy() {
        if (controller && firstRow >= 0) controller.copyRows(firstRow,lastRow)
        clearSelection()
    }
    function dimensionsChanged() {
        if (controller && display && resizeTimer && display.width > 0 && display.height > 0)
            resizeTimer.restart()
    }
    onControllerChanged: dimensionsChanged()
    onCellChanged: dimensionsChanged()
    onLineChanged: dimensionsChanged()
    onConfirmingChanged: if (confirming) { menuOpen=false; if (keyboardWanted) hideInput() }
    onKeyboardActiveChanged: { if (!keyboardActive) { symbolsOpen=false; clearModifiers() }; dimensionsChanged() }
    onVisibleChanged: if (!visible) { menuOpen=false; if (keyboardWanted) hideInput() }
    onEnabledChanged: if (!enabled) {
        menuOpen=false
        symbolsOpen=false
        keyboardWanted = false
        qtKeyboardSeen=false
        if(input){input.text = "";input.focus = false}
        clearModifiers()
    }
    Timer {id:hintTimer;interval:4500;onTriggered:terminal.showHint=false}
    Timer {
        id: resizeTimer
        interval: 100
        onTriggered: if (terminal.controller && grid.measuredPixels===terminal.fontSize && grid.measuredCell>0) terminal.controller.resize(
            Math.floor((display.width-12)/terminal.cell), Math.floor((display.height-12)/terminal.line))
    }
    FontMetrics { id: metrics; font.family: "DejaVu Sans Mono"; font.pixelSize: terminal.fontSize; font.kerning: false }
    Connections {
        target:Qt.inputMethod
        function onVisibleChanged() {
            if(Qt.inputMethod.visible && terminal.keyboardWanted)terminal.qtKeyboardSeen=true
            else if(terminal.qtKeyboardSeen && terminal.keyboardWanted)terminal.hideInput()
        }
    }
    Connections {
        target: terminal.controller ? terminal.controller.rows : null
        function onDataChanged(first, last) {
            terminal.clearSelection()
            grid.queueRows(first.row, last.row)
        }
        function onModelReset() {
            terminal.clearSelection()
            grid.repaintAll()
        }
    }
    Item {
        id: layout
        width: terminal.width
        // The shell uses fixed 1024-point design coordinates. External OSK
        // may overlay rather than resize the layer surface. Reserve space
        // while requested; actual smaller viewport is also honored.
        height: terminal.keyboardActive ? Math.min(terminal.height,terminal.keyboardHeightLimit) : terminal.height
        enabled: !terminal.confirming
        Item {
            id:header; objectName:"terminalHeader"
            width:parent.width;height:56
            SettingButton {
                objectName:"terminalBack"
                anchors.left:parent.left;anchors.verticalCenter:parent.verticalCenter
                theme:terminal.theme;typeface:terminal.typeface;label:"‹ Назад"
                onClicked:terminal.backRequested()
            }
            SettingText {
                anchors.centerIn:parent;width:parent.width-240;height:52
                theme:terminal.theme;typeface:terminal.typeface;metric:theme.typeScale.title2
                horizontalAlignment:Text.AlignHCenter;text:"Термінал"
            }
            SettingButton {
                objectName:"terminalAdd"
                anchors.right:parent.right;anchors.verticalCenter:parent.verticalCenter
                theme:terminal.theme;typeface:terminal.typeface;label:"＋";width:56;height:52
                enabled:!!terminal.controller&&terminal.controller.canAdd
                onClicked:{
                    terminal.clearSelection();terminal.clearModifiers()
                    terminal.controller.add()
                    if(terminal.keyboardWanted)input.forceActiveFocus()
                }
            }
        }
        Row {
            id:tabs;objectName:"terminalTabs"
            y:header.height+4;width:parent.width;spacing:6
            visible:terminal.sessionCount>1;height:visible?48:0
            Repeater {
                model:terminal.controller?terminal.controller.tabs:[]
                delegate:Rectangle {
                    required property int index
                    required property var modelData
                    width:Math.min(176,(tabs.width-6*Math.max(0,terminal.sessionCount-1))/Math.max(1,terminal.sessionCount))
                    height:48;radius:12
                    color:terminal.theme.colorFor(index===terminal.controller.selected?"accentSoft":"card")
                    SettingButton {
                        objectName:"terminalTab"
                        width:parent.width-48;height:48
                        theme:terminal.theme;typeface:terminal.typeface
                        label:modelData.label+(modelData.alive?"":" · ×")
                        onClicked:{
                            terminal.clearSelection();terminal.clearModifiers()
                            terminal.controller.choose(index)
                            if(terminal.keyboardWanted)input.forceActiveFocus()
                        }
                    }
                    SettingButton {
                        objectName:"terminalTabClose"
                        property int tabIndex:index
                        x:parent.width-48;width:48;height:48
                        theme:terminal.theme;typeface:terminal.typeface;label:"×"
                        Accessible.name:"Закрити сеанс "+modelData.label
                        onClicked:{
                            terminal.clearSelection();terminal.clearModifiers()
                            terminal.controller.requestCloseTab(index)
                        }
                    }
                }
            }
        }
        Rectangle {
            id: display
            objectName: "terminalDisplay"
            x:0; y:tabs.visible?tabs.y+tabs.height+6:header.height+6; width:parent.width
            height:Math.max(80,parent.height-y-(special.visible?special.height+8:0)-(symbols.visible?symbols.height+4:0)-(status.visible?status.height+4:0))
            color: terminal.paper; radius: 12; border.width: 1; border.color: terminal.theme.colorFor("line")
            clip: true
            onWidthChanged: terminal.dimensionsChanged()
            onHeightChanged: terminal.dimensionsChanged()
            Canvas {
                id: grid
                objectName: "terminalGrid"
                x: 6; y: 6; width: display.width-12; height: display.height-12
                renderTarget: Canvas.Image
                property var rowsModel: terminal.controller ? terminal.controller.rows : null
                property bool day: terminal.theme.day
                property color ink: terminal.ink
                property color paper: terminal.paper
                property real step: terminal.cell
                property real measuredCell: 0
                property int measuredPixels: 0
                readonly property string fontFamily: "DejaVu Sans Mono"
                property real widestAdvance: 0
                function fontString(bold,italic) {
                    return GridMetrics.fontString(pixels,fontFamily,bold,italic)
                }
                function measureStep(ctx) {
                    const measured=GridMetrics.measureCell(ctx,pixels,fontFamily)
                    widestAdvance=measured.widest
                    measuredCell=measured.step
                    measuredPixels=pixels
                    terminal.dimensionsChanged()
                }
                // Independent probe of the same context, used by regression tests.
                function probeAdvance(text,bold,italic) {
                    if(!available)return 0
                    const ctx=getContext("2d")
                    ctx.save()
                    ctx.font=fontString(bold,italic)
                    const width=ctx.measureText(text).width
                    ctx.restore()
                    return width
                }
                property real line: terminal.line
                property int pixels: terminal.fontSize
                property bool fullPaint: true
                property var pendingRows: ({})
                readonly property var dayAnsi: ({
                    black:"#171b22", red:"#922336", green:"#24602d", brown:"#654600",
                    blue:"#244d98", magenta:"#79347d", cyan:"#126069", white:"#444e5c",
                    "bright-black":"#465361", "bright-red":"#aa2c3c", "bright-green":"#27692b",
                    "bright-brown":"#705000", "bright-blue":"#2756a4", "bright-magenta":"#8a388d",
                    "bright-cyan":"#1d646c", "bright-white":"#354053"
                })
                readonly property var nightAnsi: ({
                    black:"#858f9e", red:"#ed7580", green:"#7fcb86", brown:"#d4a961",
                    blue:"#86adfa", magenta:"#d68bdd", cyan:"#67c7d2", white:"#d4ddeb",
                    "bright-black":"#a1aabc", "bright-red":"#ffa0aa", "bright-green":"#a7e8a9",
                    "bright-brown":"#f2cd84", "bright-blue":"#a8c6ff", "bright-magenta":"#efacf4",
                    "bright-cyan":"#8ee2e9", "bright-white":"#f5f8ff"
                })
                readonly property var neutralAnsi: ({black:"#000000", white:"#ffffff"})
                function luminance(color) {
                    const rgb = parseInt(color.slice(1), 16)
                    function linear(channel) {
                        const v = channel / 255
                        return v <= 0.04045 ? v / 12.92 : Math.pow((v+0.055)/1.055, 2.4)
                    }
                    return 0.2126*linear(rgb >> 16) + 0.7152*linear((rgb >> 8) & 255) + 0.0722*linear(rgb & 255)
                }
                function runColors(fgName, bgName) {
                    const colors = day ? dayAnsi : nightAnsi
                    const backgrounds = day ? nightAnsi : dayAnsi
                    const bg = neutralAnsi[bgName] || backgrounds[bgName] || bgName || paper
                    let fg = colors[fgName] || fgName || ink
                    if (bgName && neutralAnsi[fgName]) {
                        const level = luminance(bg)
                        const blackContrast = (level+0.05)/0.05
                        const whiteContrast = 1.05/(level+0.05)
                        fg = neutralAnsi[fgName]
                        if (fgName !== bgName) {
                            if (fgName === "black" && blackContrast < 4.5) fg = neutralAnsi.white
                            if (fgName === "white" && whiteContrast < 4.5) fg = neutralAnsi.black
                        }
                    }
                    return [fg, bg]
                }
                function fitsGrid(ctx,text,fit) {
                    // A font fallback or proportional face must not move any
                    // subsequent glyph away from the PTY grid.
                    for(const glyph of text) {
                        if(!(glyph in fit))fit[glyph]=ctx.measureText(glyph).width
                        if(Math.abs(fit[glyph]-step)>=0.001)return false
                    }
                    return Math.abs(ctx.measureText(text).width-text.length*step)<0.01
                }
                function advance(ctx,glyph,fit) {
                    if(!(glyph in fit))fit[glyph]=ctx.measureText(glyph).width
                    return fit[glyph]
                }
                function queueRows(first, last) {
                    if (!fullPaint)
                        for (let y = first; y <= last; ++y) pendingRows[y] = true
                    if (visible && available) requestPaint()
                }
                function repaintAll() {
                    fullPaint = true
                    if (visible && available) requestPaint()
                }
                onRowsModelChanged: repaintAll()
                onDayChanged: repaintAll()
                onInkChanged: repaintAll()
                onPaperChanged: repaintAll()
                onStepChanged: repaintAll()
                onLineChanged: repaintAll()
                onPixelsChanged: repaintAll()
                onWidthChanged: repaintAll()
                onHeightChanged: repaintAll()
                onAvailableChanged: if (available) { measuredPixels=0; repaintAll() }
                onVisibleChanged: if (visible) repaintAll()
                onPaint: {
                    if (!visible || !available) return
                    const ctx = getContext("2d")
                    const needsMeasure=measuredPixels!==pixels || measuredCell<=0
                    if(needsMeasure)measureStep(ctx)
                    const dirty = pendingRows
                    const all = fullPaint || needsMeasure
                    pendingRows = ({})
                    fullPaint = false
                    if (all) ctx.clearRect(0, 0, width, height)
                    if (!rowsModel) return
                    const last = Math.min(rowsModel.count, Math.ceil(height / line))
                    const fits = ({})
                    const resolved = ({})
                    let currentFont = ""
                    ctx.textAlign = "left"
                    ctx.textBaseline = "middle"
                    for (let y = 0; y < last; ++y) {
                        if (!all && !dirty[y]) continue
                        const top = y * line
                        if (!all) ctx.clearRect(0, top, width, line)
                        const runs = rowsModel.runsAt(y)
                        const inks = []
                        for (const run of runs) {
                            const names = run[3] + "/" + run[4]
                            if (!(names in resolved)) resolved[names] = runColors(run[3], run[4])
                            const pair = resolved[names]
                            const bg = pair[run[9] ? 0 : 1]
                            inks.push(pair[run[9] ? 1 : 0])
                            if (bg === paper) continue
                            ctx.fillStyle = bg
                            ctx.fillRect(run[0]*step, top, run[1]*step, line)
                        }
                        for (let i = 0; i < runs.length; ++i) {
                            const run = runs[i]
                            const x = run[0]*step, w = run[1]*step
                            ctx.fillStyle = inks[i]
                            if (run[2].trim().length) {
                                const font = fontString(run[5],run[6])
                                if (currentFont !== font) {
                                    ctx.font = font
                                    currentFont = font
                                }
                                const baseline = top + line/2
                                if (!(font in fits)) fits[font] = ({})
                                const fit=fits[font]
                                if (run[10].length) {
                                    for (const glyph of run[10]) {
                                        const gx = x + glyph[0]*step
                                        const text = glyph[1]
                                        const complex = glyph[2] > 1 || text.length > (text.codePointAt(0) > 0xffff ? 2 : 1)
                                        if (complex || advance(ctx,text,fit)>glyph[2]*step || run[6]) {
                                            ctx.save()
                                            ctx.beginPath()
                                            ctx.rect(gx, top, Math.min(glyph[2]*step, x+w-gx), line)
                                            ctx.clip()
                                            ctx.fillText(text, gx, baseline)
                                            ctx.restore()
                                        } else {
                                            ctx.fillText(text, gx, baseline)
                                        }
                                    }
                                } else {
                                    if (!run[6] && fitsGrid(ctx, run[2], fit))
                                        ctx.fillText(run[2], x, baseline)
                                    else
                                        for (let column = 0; column < run[2].length; ++column) {
                                            const glyph=run[2][column]
                                            if(glyph===" ")continue
                                            const gx=x+column*step
                                            if(advance(ctx,glyph,fit)>step || run[6]) {
                                                ctx.save();ctx.beginPath();ctx.rect(gx,top,step,line);ctx.clip()
                                                ctx.fillText(glyph,gx,baseline);ctx.restore()
                                            } else ctx.fillText(glyph,gx,baseline)
                                        }
                                }
                            }
                            if (run[7]) ctx.fillRect(x, top+line-2, w, 1)
                            if (run[8]) ctx.fillRect(x, top+line/2, w, 1)
                        }
                    }
                }
            }
            Rectangle {
                x: 6; width: grid.width
                y: 6 + Math.min(terminal.firstRow, terminal.lastRow)*terminal.line
                height: (Math.abs(terminal.firstRow-terminal.lastRow)+1)*terminal.line
                color: "transparent"; border.color: terminal.theme.colorFor("accent"); border.width: 1
                visible: terminal.firstRow >= 0
            }
            Rectangle {
                objectName: "terminalCursor"
                x: 6+(terminal.controller ? terminal.controller.cursorX : -1)*terminal.cell
                y: 6+(terminal.controller ? terminal.controller.cursorY : -1)*terminal.line
                width: terminal.cell; height: terminal.line
                color: "transparent"; border.width: 1.5; border.color: terminal.ink
                visible: !!terminal.controller && !terminal.controller.cursorHidden &&
                    terminal.controller.cursorX >= 0 && terminal.controller.cursorY >= 0
            }
            SettingText {
                anchors.centerIn: parent; width: parent.width-20
                theme: terminal.theme; typeface: terminal.typeface; role: "muted"
                horizontalAlignment: Text.AlignHCenter; visible: terminal.rowCount === 0
                text: terminal.controller && terminal.controller.message ? terminal.controller.message : "Немає сеансу. Натисніть +"
            }
            TapHandler {
                id: touch
                gesturePolicy: TapHandler.DragThreshold
                longPressThreshold: 0.5
                property bool held: false
                onPressedChanged: if (pressed) held = false
                onLongPressed: {
                    held = true
                    const i=Math.floor((point.position.y-6)/terminal.line)
                    if (terminal.firstRow<0 && i>=0 && i<terminal.rowCount) {terminal.firstRow=i;terminal.lastRow=i}
                    terminal.menuPoint=display.mapToItem(layout,point.position.x,point.position.y)
                    terminal.showHint=false
                    terminal.menuOpen=true
                }
                onTapped: {
                    if (held || terminal.menuOpen) return
                    // The floating «⌄» sits above this area; its tap must not also focus input.
                    if (toEndButton.visible && toEndButton.contains(toEndButton.mapFromItem(display, point.position))) return
                    if (terminal.firstRow>=0) {
                        const i=Math.floor((point.position.y-6)/terminal.line)
                        if (i>=0 && i<terminal.rowCount) terminal.lastRow=i
                    } else terminal.focusInput()
                }
            }
            DragHandler {
                id: swipe; target: null; xAxis.enabled: false
                property real previous: 0
                onActiveChanged: if (active) previous=0
                onActiveTranslationChanged: {
                    if (!active || zoom.active || !terminal.controller) return
                    const delta=activeTranslation.y-previous
                    if (Math.abs(delta)>42) {
                        terminal.clearSelection()
                        terminal.controller.page(delta>0?-1:1)
                        previous=activeTranslation.y
                    }
                }
            }
            PinchHandler {
                id: zoom; target: null
                property int startSize: 18
                onActiveChanged: if (active) startSize=terminal.fontSize
                onActiveScaleChanged: if (active) terminal.fontSize=Math.max(12,Math.min(30,Math.round(startSize*activeScale)))
            }
            SettingButton {
                id: toEndButton
                objectName:"terminalToEnd"
                anchors.right:parent.right;anchors.bottom:parent.bottom;anchors.margins:12
                width:52;height:52;radius:26;filled:true
                theme:terminal.theme;typeface:terminal.typeface;label:"⌄"
                Accessible.name:"До кінця"
                visible:!!terminal.controller&&terminal.controller.historyView
                onClicked:{terminal.clearSelection();terminal.controller.page(0)}
            }
            // IME commits go directly to PTY; no local echo or command history.
            // Keep a visible input item with transparent ink for Wayland IME.
            TextInput {
                id: input
                objectName: "terminalInput"
                x: 6; y: Math.min(display.height-24,Math.max(6,6+(terminal.controller ? terminal.controller.cursorY : 0)*terminal.line))
                width: 12; height: 20; color: "transparent"; cursorVisible: false
                activeFocusOnTab: false; maximumLength: 64
                inputMethodHints: Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase | Qt.ImhSensitiveData
                onTextEdited: {
                    const value=text; text=""
                    if (value) terminal.key(value,false,false)
                }
                Keys.priority: Keys.BeforeItem
                Keys.onPressed: function(event) {
                    if(terminal.menuOpen){
                        if(event.key===Qt.Key_Escape || event.key===Qt.Key_Back)terminal.menuOpen=false
                        event.accepted=true
                        return
                    }
                    const ctrl=!!(event.modifiers & Qt.ControlModifier), alt=!!(event.modifiers & Qt.AltModifier)
                    const shift=!!(event.modifiers & Qt.ShiftModifier)
                    if (ctrl && shift && event.key===Qt.Key_V) { terminal.controller.requestPaste(); event.accepted=true; return }
                    if (ctrl && shift && event.key===Qt.Key_C) { terminal.copy(); event.accepted=true; return }
                    const keys={ [Qt.Key_Escape]:"Esc",[Qt.Key_Tab]:"Tab",[Qt.Key_Return]:"Enter",[Qt.Key_Enter]:"Enter",
                        [Qt.Key_Backspace]:"Backspace",[Qt.Key_Delete]:"Delete",[Qt.Key_Up]:"↑",[Qt.Key_Down]:"↓",
                        [Qt.Key_Left]:"←",[Qt.Key_Right]:"→",[Qt.Key_Home]:"Home",[Qt.Key_End]:"End",
                        [Qt.Key_PageUp]:"PageUp",[Qt.Key_PageDown]:"PageDown" }
                    let name=keys[event.key]
                    if (!name && (ctrl || alt) && event.key>=32 && event.key<=126) {
                        name = String.fromCharCode(event.key)
                        if (!ctrl && !shift) name = name.toLowerCase()
                    }
                    if (name) { terminal.key(name,ctrl,alt); event.accepted=true }
                }
            }
        }
        SettingText {
            id:status;objectName:"terminalMessage"
            y:display.y+display.height+4;width:parent.width;height:32
            theme:terminal.theme;typeface:terminal.typeface;role:"muted"
            elide:Text.ElideRight;wrapMode:Text.NoWrap
            visible:terminal.rowCount>0&&text.length>0
            text:terminal.controller?(terminal.controller.message||(terminal.showHint?"Утримуйте поле, щоб відкрити меню":"")):""
        }
        Row {
            id:symbols;objectName:"terminalSymbols"
            y:display.y+display.height+4+(status.visible?status.height+4:0);spacing:4;width:parent.width
            visible:terminal.keyboardActive&&terminal.symbolsOpen;height:visible?48:0
            Repeater {
                model:["|","~","/","-","_","\\","&",";","$","=","*"]
                SettingButton {
                    required property string modelData
                    objectName:"terminalSymbol"
                    theme:terminal.theme;typeface:terminal.typeface;label:modelData
                    width:(symbols.width-40)/11;height:48
                    onClicked:terminal.key(modelData,false,false)
                }
            }
        }
        Row {
            id:special;objectName:"terminalKeyboardBar"
            y:display.y+display.height+4+(status.visible?status.height+4:0)+(symbols.visible?symbols.height+4:0)
            spacing:4;width:parent.width
            visible:terminal.keyboardActive;height:visible?48:0
            Repeater {
                model:["Esc","Tab","Ctrl","Alt","←","↑","↓","→","…"]
                delegate:SettingButton {
                    required property string modelData
                    objectName:"terminalSpecialKey"
                    theme:terminal.theme;typeface:terminal.typeface;label:modelData
                    width:(special.width-32)/9;height:48
                    filled:modelData==="Ctrl"?terminal.ctrl:modelData==="Alt"?terminal.alt:modelData==="…"?terminal.symbolsOpen:false
                    onClicked:{
                        if(modelData==="Ctrl")terminal.ctrl=!terminal.ctrl
                        else if(modelData==="Alt")terminal.alt=!terminal.alt
                        else if(modelData==="…")terminal.symbolsOpen=!terminal.symbolsOpen
                        else terminal.key(modelData,false,false)
                        if(terminal.keyboardWanted)input.forceActiveFocus()
                    }
                }
            }
        }
        Loader {
            anchors.fill:parent;z:20
            active:terminal.menuOpen&&!terminal.confirming
            sourceComponent:DockContextMenu {
                objectName:"terminalContextMenu"
                title:"Термінал";theme:terminal.theme;typeface:terminal.typeface
                takeFocus:false;anchorX:terminal.menuPoint.x
                bottomLimit:Math.min(height-8,Math.max(440,terminal.menuPoint.y+220))
                rows:[
                    {action:"rows",label:"Вибрати рядки",enabled:terminal.firstRow>=0,conId:""},
                    {action:"all",label:"Виділити все",enabled:terminal.rowCount>0,conId:""},
                    {action:"copy",label:"Копіювати",enabled:terminal.firstRow>=0,conId:""},
                    {action:"paste",label:"Вставити",enabled:!!terminal.controller&&terminal.controller.selected>=0,conId:""},
                    {action:"smaller",label:"Аа: менше",enabled:terminal.fontSize>12,conId:""},
                    {action:"larger",label:"Аа: більше",enabled:terminal.fontSize<30,conId:""},
                    {action:"closeTab",label:"Закрити сеанс…",enabled:terminal.sessionCount===1,conId:""}
                ]
                onDismissed:terminal.menuOpen=false
                onChosen:function(action,conId){
                    terminal.menuOpen=false
                    if(action==="all"){terminal.firstRow=0;terminal.lastRow=terminal.rowCount-1}
                    else if(action==="copy")terminal.copy()
                    else if(action==="paste"){terminal.clearSelection();terminal.controller.requestPaste()}
                    else if(action==="smaller")terminal.fontSize=Math.max(12,terminal.fontSize-1)
                    else if(action==="larger")terminal.fontSize=Math.min(30,terminal.fontSize+1)
                    else if(action==="closeTab")terminal.controller.requestClose()
                }
            }
        }
    }
    Rectangle {
        anchors.fill: parent; color: "#99000000"; visible: terminal.confirming
        TapHandler { onTapped: {} }
        Rectangle {
            width: Math.min(560,parent.width-24); height: 194; anchors.horizontalCenter: parent.horizontalCenter
            y: Math.min(130, Math.max(0,parent.height-height)); radius: terminal.theme.cardRadius
            color: terminal.theme.colorFor("card")
            SettingText {
                x: 20; y: 12; width: parent.width-40; height: 110
                theme: terminal.theme; typeface: terminal.typeface; wrapMode: Text.Wrap
                text: !terminal.controller ? "" : terminal.controller.confirmation==="exit" ?
                    "Закрити всі сеанси? Незавершені команди можуть бути перервані." :
                    terminal.controller.confirmation==="tab" ? "Завершити сеанс "+terminal.controller.closeLabel+"? Незавершені команди можуть бути перервані." :
                    "Вставити вміст буфера? Він може виконати команди, зокрема кілька рядків."
            }
            Row {
                x: 20; y: 130; spacing: 12
                SettingButton { theme: terminal.theme; typeface: terminal.typeface; label: "Скасувати"; onClicked: terminal.controller.cancel() }
                SettingButton { theme: terminal.theme; typeface: terminal.typeface; filled: true
                    label: terminal.controller && terminal.controller.confirmation==="paste" ? "Вставити" : "Завершити"
                    onClicked: terminal.controller.accept() }
            }
        }
    }
    Component.onCompleted: {
        if(controller&&controller.takeHint()){showHint=true;hintTimer.start()}
        dimensionsChanged()
    }
}
