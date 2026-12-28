// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import "TerminalGrid.js" as GridMetrics

Item {
    id: terminal
    objectName: "terminalProgram"
    required property var theme
    required property string typeface
    required property var controller
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    property var keyboardController:null
    readonly property alias keyboardInputArea:display
    property bool menuOpen: false
    property bool showHint: false
    property point menuPoint: Qt.point(0,0)
    readonly property bool keyboardActive: !!keyboardController&&keyboardController.opened&&keyboardController.terminalTarget===terminal
    readonly property int sessionCount: controller ? controller.tabs.length : 0
    property bool keyboardWanted: false
    property int fontSize: 18
    property int firstRow: -1
    property int lastRow: -1
    readonly property color ink: theme.ink
    readonly property color paper: theme.day ? theme.surface : theme.canvasDeep
    property bool stickyCtrl: false
    readonly property int selectedTab: controller ? controller.selected : -1
    readonly property int rowCount: controller ? controller.rows.count : 0
    readonly property bool confirming: !!controller && controller.confirmation !== ""
    readonly property real cell: grid && grid.measuredCell > 0 ? grid.measuredCell : Math.max(1,Math.ceil(metrics ? metrics.advanceWidth("M") : fontSize))
    readonly property real line: Math.max(1, Math.ceil(metrics.height+2))
    function clearSelection() { firstRow = -1; lastRow = -1 }
    function clearModifiers() {if(keyboardController&&keyboardController.terminalTarget===terminal){keyboardController.ctrl=false;keyboardController.alt=false}}
    function focusInput() {
        if (confirming || !controller || controller.selected < 0) return
        clearSelection()
        showHint=false
        keyboardWanted = true
        input.forceActiveFocus()
        keyboardRequested(input,"terminal","↵",terminal)
    }
    function keyboardClosed() {
        clearModifiers()
        keyboardWanted=false
        if(input){input.text="";input.focus=false}
    }
    function hideInput() {
        keyboardClosed()
        keyboardHideRequested()
    }
    function back() {
        if (confirming) { controller.cancel(); return true }
        if (menuOpen) { menuOpen=false; return true }
        if (firstRow >= 0) { clearSelection(); return true }
        if (keyboardWanted) { hideInput(); return true }
        return false
    }
    function key(name, physicalCtrl, physicalAlt) {
        if (!controller || confirming || menuOpen) return
        clearSelection()
        controller.key(name, physicalCtrl || stickyCtrl || (keyboardActive&&keyboardController.ctrl), physicalAlt || (keyboardActive&&keyboardController.alt))
        stickyCtrl = false
        clearModifiers()
        if (keyboardWanted) input.forceActiveFocus()
    }
    function showMenu(point) {
        menuPoint=point
        showHint=false
        menuOpen=true
    }
    function newTab() {
        clearSelection(); clearModifiers(); stickyCtrl=false
        controller.add()
        if (keyboardWanted) input.forceActiveFocus()
    }
    function chooseTab(index) {
        clearSelection(); clearModifiers(); stickyCtrl=false
        controller.choose(index)
        if (keyboardWanted) input.forceActiveFocus()
    }
    function closeTab(index) {
        clearSelection(); clearModifiers(); stickyCtrl=false
        controller.requestCloseTab(index)
    }
    onSelectedTabChanged: stickyCtrl=false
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
    onKeyboardActiveChanged: dimensionsChanged()
    onVisibleChanged: if (!visible) { menuOpen=false; if (keyboardWanted) hideInput() }
    onEnabledChanged: if (!enabled) {
        menuOpen=false
        if(keyboardWanted)hideInput()
    }
    Timer {id:hintTimer;interval:4500;onTriggered:terminal.showHint=false}
    Timer {
        id: resizeTimer
        interval: 100
        onTriggered: if (terminal.controller && grid.measuredPixels===terminal.fontSize && grid.measuredCell>0) terminal.controller.resize(
            Math.floor((display.width-12)/terminal.cell), Math.floor((display.height-12)/terminal.line))
    }
    FontMetrics { id: metrics; font.family: terminal.theme.monoFamily; font.pixelSize: terminal.fontSize; font.kerning: false }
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
        // Висота вже зменшена на клавіатуру: панель клавіш стає одразу над нею.
        height: terminal.height
        enabled: !terminal.confirming
        Row {
            id:tabs;objectName:"terminalTabs"
            x:8;y:4;height:48;spacing:4
            readonly property real tabWidth: Math.min(184,(layout.width-16-96-spacing*terminal.sessionCount)/Math.max(1,terminal.sessionCount))
            Repeater {
                // Модель — кількість: назва чи позначка не перестворюють вкладку під пальцем.
                model:terminal.sessionCount
                delegate:Rectangle {
                    id: chip
                    required property int index
                    readonly property var modelData: (terminal.controller&&terminal.controller.tabs[index]) || ({label:"",name:"",alive:true,busy:false})
                    readonly property bool current: index===terminal.selectedTab
                    readonly property string title: modelData.label+(modelData.name?": "+modelData.name:"")
                    readonly property string mark: !modelData.alive?"завершено":modelData.busy?"активний":""
                    width:tabs.tabWidth;height:48;radius:terminal.theme.radiusControl
                    color:current?terminal.theme.accentSoft:terminal.theme.surface
                    border.width:1;border.color:current?terminal.theme.accent:terminal.theme.border
                    Item {
                        objectName:"terminalTab"
                        readonly property string label: chip.title
                        readonly property string state_: chip.mark
                        width:parent.width-44;height:48
                        TnText {
                            x:10;y:chip.mark?5:0;width:parent.width-12;height:chip.mark?22:48
                            theme:terminal.theme;mono:true;size:13;weight:chip.current?Font.Bold:Font.Normal
                            text:chip.title
                        }
                        TnText {
                            x:10;y:27;width:parent.width-12;height:16;visible:chip.mark!==""
                            theme:terminal.theme;size:11;color:chip.modelData.alive?terminal.theme.accent:terminal.theme.inkMuted
                            text:chip.mark
                        }
                        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: terminal.chooseTab(chip.index) }
                        Accessible.role:Accessible.Button; Accessible.name:"Вкладка "+chip.title
                    }
                    TnButton {
                        objectName:"terminalTabClose"
                        property int tabIndex:chip.index
                        x:parent.width-44;y:2;width:44;theme:terminal.theme;kind:"plain";icon:"close"
                        accessibleName:"Закрити вкладку "+chip.title
                        onClicked:terminal.closeTab(chip.index)
                    }
                }
            }
            TnButton {
                objectName:"terminalAdd"
                width:44;y:2;theme:terminal.theme;icon:"plus";accessibleName:"Нова вкладка"
                enabled:!!terminal.controller&&terminal.controller.canAdd
                onClicked:terminal.newTab()
            }
        }
        TnButton {
            id:menuButton;objectName:"terminalMenuButton"
            x:layout.width-width-8;y:6;width:44;theme:terminal.theme;accessibleName:"Меню"
            onClicked:terminal.showMenu(Qt.point(layout.width,56))
            Column {
                anchors.centerIn:parent;spacing:3
                Repeater { model:3; Rectangle { width:5;height:5;radius:2.5;color:terminal.theme.ink } }
            }
        }
        Rectangle {
            id: display
            objectName: "terminalDisplay"
            x:8; y:58; width:parent.width-16
            height:Math.max(80,keys.y-6-y-(status.visible?status.height+2:0))
            color: terminal.paper; radius: terminal.theme.radiusControl; border.width: 1; border.color: terminal.theme.border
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
                property string fontFamily: terminal.theme.monoFamily
                onFontFamilyChanged: { measuredPixels=0; repaintAll() }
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
                color: "transparent"; border.color: terminal.theme.accent; border.width: 1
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
            TnText {
                anchors.centerIn: parent; width: parent.width-20
                theme: terminal.theme; color: terminal.theme.inkMuted; wrapMode: Text.Wrap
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
                    terminal.showMenu(display.mapToItem(layout,point.position.x,point.position.y))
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
            TnButton {
                id: toEndButton
                objectName:"terminalToEnd"
                anchors.right:parent.right;anchors.bottom:parent.bottom;anchors.margins:12
                width:52;height:52;radius:26;kind:"primary"
                theme:terminal.theme;accessibleName:"До кінця"
                visible:!!terminal.controller&&terminal.controller.historyView
                onClicked:{terminal.clearSelection();terminal.controller.page(0)}
                TnIcon { anchors.centerIn:parent;name:"left";rotation:-90;ink:terminal.theme.accentInk }
            }
            // IME commits go directly to PTY; no local echo or command history.
            // Keep a visible input item with transparent ink for Wayland IME.
            TextInput {
                id: input; property string keyboardPurpose: "terminal"; property string keyboardEnter: "↵"
                objectName: "terminalInput"
                // Дотики по Терміналу (вкладки, клавіші) не ховають клавіатуру.
                property var keyboardCompanion: layout
                x: 6; y: Math.min(display.height-24,Math.max(6,6+(terminal.controller ? terminal.controller.cursorY : 0)*terminal.line))
                width: 12; height: 20; color: "transparent"; cursorVisible: false
                activeFocusOnTab: false; maximumLength: 64
                onActiveFocusChanged:if(activeFocus&&typeof shellKeyboardBridge!=="undefined"&&shellKeyboardBridge)shellKeyboardBridge.disableIme(input)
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
                        [Qt.Key_PageUp]:"PageUp",[Qt.Key_PageDown]:"PageDown",[Qt.Key_Insert]:"Insert",
                         [Qt.Key_F1]:"F1",[Qt.Key_F2]:"F2",[Qt.Key_F3]:"F3",[Qt.Key_F4]:"F4",[Qt.Key_F5]:"F5",[Qt.Key_F6]:"F6",
                         [Qt.Key_F7]:"F7",[Qt.Key_F8]:"F8",[Qt.Key_F9]:"F9",[Qt.Key_F10]:"F10",[Qt.Key_F11]:"F11",[Qt.Key_F12]:"F12" }
                    let name=keys[event.key]
                    if (!name && (ctrl || alt) && event.key>=32 && event.key<=126) {
                        name = String.fromCharCode(event.key)
                        if (!ctrl && !shift) name = name.toLowerCase()
                    }
                    if (name) { terminal.key(name,ctrl,alt); event.accepted=true }
                }
            }
        }
        TnText {
            id:status;objectName:"terminalMessage"
            x:16;y:display.y+display.height+2;width:parent.width-32;height:26
            theme:terminal.theme;size:13;color:terminal.theme.inkMuted
            visible:terminal.rowCount>0&&text.length>0
            text:terminal.controller?(terminal.controller.message||(terminal.showHint?"Утримуйте поле, щоб відкрити меню":"")):""
        }
        Row {
            id:keys;objectName:"terminalKeys"
            x:8;y:layout.height-height-6;height:52;spacing:4
            readonly property real keyWidth:(layout.width-16-spacing*11)/12
            enabled:terminal.selectedTab>=0
            Repeater {
                model:[
                    {name:"Esc",label:"Esc",key:"Esc"},{name:"Tab",label:"Tab",key:"Tab"},
                    {name:"Ctrl",label:"Ctrl"},{name:"^C",label:"^C"},
                    {name:"←",turn:0},{name:"↓",turn:-90},{name:"↑",turn:90},{name:"→",turn:180},
                    {name:"|",label:"|",key:"|"},{name:"/",label:"/",key:"/"},{name:"~",label:"~",key:"~"},
                    {name:"keyboard"}
                ]
                delegate:TnButton {
                    id:special
                    required property var modelData
                    objectName:"terminalKey"
                    readonly property string keyName:modelData.name
                    readonly property bool latched:modelData.name==="Ctrl"&&terminal.stickyCtrl||
                        modelData.name==="keyboard"&&terminal.keyboardWanted
                    width:keys.keyWidth;height:52;theme:terminal.theme
                    kind:latched?"primary":"surface"
                    accessibleName:modelData.name==="keyboard"?"Клавіатура":modelData.name==="^C"?"Перервати (Ctrl+C)":modelData.name
                    onClicked:{
                        if(modelData.name==="Ctrl")terminal.stickyCtrl=!terminal.stickyCtrl
                        else if(modelData.name==="^C"){terminal.stickyCtrl=false;terminal.key("c",true,false)}
                        else if(modelData.name==="keyboard"){
                            if(terminal.keyboardWanted)terminal.hideInput()
                            else terminal.focusInput()
                        } else terminal.key(modelData.key||modelData.name,false,false)
                    }
                    TnText {
                        anchors.centerIn:parent;visible:!!special.modelData.label
                        theme:terminal.theme;mono:true;size:15;weight:Font.DemiBold
                        color:special.ink;text:special.modelData.label||""
                    }
                    TnIcon {
                        anchors.centerIn:parent;visible:special.modelData.turn!==undefined
                        name:"left";rotation:special.modelData.turn||0;ink:special.ink
                    }
                    Item {
                        anchors.centerIn:parent;width:26;height:18;visible:special.modelData.name==="keyboard"
                        Rectangle { anchors.fill:parent;radius:3;color:"transparent";border.width:2;border.color:special.ink }
                        Row { x:5;y:5;spacing:3; Repeater { model:4; Rectangle { width:2;height:2;color:special.ink } } }
                        Rectangle { x:7;y:11;width:12;height:2;color:special.ink }
                    }
                }
            }
        }
        Loader {
            anchors.fill:parent;z:20
            active:terminal.menuOpen&&!terminal.confirming
            sourceComponent:Item {
                id:menu
                objectName:"terminalContextMenu"
                function choose(action) {
                    terminal.menuOpen=false
                    if(action==="all"){terminal.firstRow=0;terminal.lastRow=terminal.rowCount-1}
                    else if(action==="copy")terminal.copy()
                    else if(action==="paste"){terminal.clearSelection();terminal.controller.requestPaste()}
                    else if(action==="clear"){terminal.clearSelection();terminal.controller.clearScreen()}
                    else if(action==="smaller")terminal.fontSize=Math.max(12,terminal.fontSize-1)
                    else if(action==="larger")terminal.fontSize=Math.min(30,terminal.fontSize+1)
                    else if(action==="newTab")terminal.newTab()
                    else if(action==="closeTab")terminal.closeTab(terminal.selectedTab)
                }
                MouseArea { anchors.fill:parent; onClicked:terminal.menuOpen=false }
                Rectangle {
                    id:card
                    width:280;height:Math.min(menu.height-16,list.height+16)
                    x:Math.max(8,Math.min(terminal.menuPoint.x-width/2,menu.width-width-8))
                    y:Math.max(8,Math.min(terminal.menuPoint.y,menu.height-height-8))
                    radius:terminal.theme.radiusPanel;color:terminal.theme.surfaceRaised
                    border.width:1;border.color:terminal.theme.borderStrong
                    // Виняткове захоплення: дотик по меню не доходить до поля й клавіш під ним.
                    TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds }
                    Flickable {
                        anchors.fill:parent;anchors.margins:8;clip:true
                        contentHeight:list.height;boundsBehavior:Flickable.StopAtBounds
                        Column {
                            id:list;width:parent.width;spacing:2
                            Repeater {
                                model:[
                                    {action:"copy",label:"Копіювати",enabled:terminal.firstRow>=0},
                                    {action:"paste",label:"Вставити",enabled:terminal.selectedTab>=0},
                                    {action:"rows",label:"Вибрати рядки",enabled:terminal.firstRow>=0},
                                    {action:"all",label:"Виділити все",enabled:terminal.rowCount>0},
                                    {action:"clear",label:"Очистити екран",enabled:terminal.selectedTab>=0}
                                ]
                                delegate:TnButton {
                                    required property var modelData
                                    objectName:"terminalMenuRow"
                                    readonly property string actionKey:modelData.action
                                    readonly property bool actionEnabled:modelData.enabled
                                    width:list.width;theme:terminal.theme;kind:"plain";label:modelData.label
                                    enabled:actionEnabled;onClicked:menu.choose(actionKey)
                                }
                            }
                            Rectangle { width:list.width;height:1;color:terminal.theme.border }
                            Row {
                                width:list.width;height:44;spacing:8
                                TnButton {
                                    objectName:"terminalMenuRow";readonly property string actionKey:"smaller"
                                    readonly property bool actionEnabled:terminal.fontSize>12
                                    width:64;theme:terminal.theme;kind:"alt";label:"Аа−";accessibleName:"Менший шрифт"
                                    enabled:actionEnabled;onClicked:menu.choose(actionKey)
                                }
                                TnText {
                                    objectName:"terminalFontSize"
                                    width:list.width-144;height:44;horizontalAlignment:Text.AlignHCenter
                                    theme:terminal.theme;size:14;color:terminal.theme.inkMuted
                                    text:"Шрифт "+terminal.fontSize
                                }
                                TnButton {
                                    objectName:"terminalMenuRow";readonly property string actionKey:"larger"
                                    readonly property bool actionEnabled:terminal.fontSize<30
                                    width:64;theme:terminal.theme;kind:"alt";label:"Аа+";accessibleName:"Більший шрифт"
                                    enabled:actionEnabled;onClicked:menu.choose(actionKey)
                                }
                            }
                            Rectangle { width:list.width;height:1;color:terminal.theme.border }
                            TnButton {
                                objectName:"terminalMenuRow";readonly property string actionKey:"newTab"
                                readonly property bool actionEnabled:!!terminal.controller&&terminal.controller.canAdd
                                width:list.width;theme:terminal.theme;kind:"plain";label:"Нова вкладка"
                                enabled:actionEnabled;onClicked:menu.choose(actionKey)
                            }
                            TnButton {
                                objectName:"terminalMenuRow";readonly property string actionKey:"closeTab"
                                readonly property bool actionEnabled:terminal.selectedTab>=0
                                width:list.width;theme:terminal.theme;kind:"plain";label:"Закрити вкладку"
                                enabled:actionEnabled;onClicked:menu.choose(actionKey)
                            }
                        }
                    }
                }
            }
        }
    }
    Item {
        id: confirmLayer
        anchors.fill: parent; visible: terminal.confirming
        readonly property string kind: terminal.controller ? terminal.controller.confirmation : ""
        readonly property string names: terminal.controller && terminal.controller.runningLabel ? terminal.controller.runningLabel : ""
        Rectangle { anchors.fill: parent; color: terminal.theme.scrim }
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }
        Rectangle {
            objectName: "terminalConfirmCard"
            width: Math.min(520,parent.width-48); height: confirmColumn.height+40
            anchors.centerIn: parent; radius: terminal.theme.radiusDialog
            color: terminal.theme.surface; border.width: 1; border.color: terminal.theme.borderStrong
            Column {
                id: confirmColumn
                x: 20; y: 20; width: parent.width-40; spacing: 20
                TnText {
                    objectName: "terminalConfirmText"
                    width: parent.width; theme: terminal.theme; size: 18; weight: Font.Bold
                    horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap; maximumLineCount: 6
                    text: confirmLayer.kind==="paste" ?
                        "Вставити вміст буфера? Він може виконати команди, зокрема кілька рядків." :
                        confirmLayer.kind==="tab" ?
                        "Вкладка «" + (confirmLayer.names || terminal.controller.closeLabel) + "» ще виконує процес. Незавершені команди буде перервано." :
                        confirmLayer.kind==="exit" ?
                        "Ще виконуються: " + (confirmLayer.names || "сеанси") + ". Незавершені команди буде перервано." : ""
                }
                Row {
                    width: parent.width; spacing: 12
                    TnButton {
                        objectName: "terminalStay"
                        width: (confirmColumn.width-12)/2; height: 52; theme: terminal.theme; kind: "alt"
                        label: confirmLayer.kind==="paste" ? "Скасувати" : "Залишитися"
                        onClicked: terminal.controller.cancel()
                    }
                    TnButton {
                        objectName: "terminalConfirm"
                        width: (confirmColumn.width-12)/2; height: 52; theme: terminal.theme
                        kind: confirmLayer.kind==="paste" ? "primary" : "danger"
                        label: confirmLayer.kind==="paste" ? "Вставити" : "Завершити і закрити"
                        onClicked: terminal.controller.accept()
                    }
                }
            }
        }
    }
    Component.onCompleted: {
        if(typeof shellKeyboardBridge!=="undefined"&&shellKeyboardBridge)shellKeyboardBridge.disableIme(input)
        if(controller&&controller.takeHint()){showHint=true;hintTimer.start()}
        dimensionsChanged()
    }
}
