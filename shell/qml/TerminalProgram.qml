// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: terminal
    objectName: "terminalProgram"
    required property var theme
    required property string typeface
    required property var controller
    signal keyboardRequested()
    signal keyboardHideRequested()
    property bool keyboardWanted: false
    property bool ctrl: false
    property bool alt: false
    property int fontSize: 18
    property int firstRow: -1
    property int lastRow: -1
    readonly property color ink: theme.colorFor("primary")
    readonly property color paper: theme.colorFor("backdrop")
    readonly property bool confirming: !!controller && controller.confirmation !== ""
    readonly property real cell: Math.max(1, Math.ceil(metrics.advanceWidth("M")))
    readonly property real line: Math.max(1, Math.ceil(metrics.height+2))
    function clearSelection() { firstRow = -1; lastRow = -1 }
    function clearModifiers() { ctrl = false; alt = false }
    function focusInput() {
        if (confirming || !controller || controller.selected < 0) return
        clearSelection()
        keyboardWanted = true
        input.forceActiveFocus()
        keyboardRequested()
    }
    function hideInput() {
        clearModifiers()
        keyboardWanted = false
        input.text = ""
        input.focus = false
        keyboardHideRequested()
    }
    function back() {
        if (confirming) { controller.cancel(); return true }
        if (firstRow >= 0) { clearSelection(); return true }
        if (keyboardWanted) { hideInput(); return true }
        return false
    }
    function key(name, physicalCtrl, physicalAlt) {
        if (!controller || confirming) return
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
        if (controller && display.width > 0 && display.height > 0)
            resizeTimer.restart()
    }
    onControllerChanged: dimensionsChanged()
    onCellChanged: dimensionsChanged()
    onLineChanged: dimensionsChanged()
    onConfirmingChanged: if (confirming && keyboardWanted) hideInput()
    onEnabledChanged: if (!enabled) {
        keyboardWanted = false
        input.text = ""
        input.focus = false
        clearModifiers()
    }
    Timer {
        id: resizeTimer
        interval: 100
        onTriggered: if (terminal.controller) terminal.controller.resize(
            Math.floor((display.width-12)/terminal.cell), Math.floor((display.height-12)/terminal.line))
    }
    FontMetrics { id: metrics; font.family: "monospace"; font.pixelSize: terminal.fontSize }
    Connections {
        target: terminal.controller ? terminal.controller.rows : null
        function onDataChanged() { terminal.clearSelection() }
        function onModelReset() { terminal.clearSelection() }
    }
    Item {
        id: layout
        width: terminal.width
        // The shell uses fixed 1024-point design coordinates. External OSK
        // may overlay rather than resize the layer surface. Reserve space
        // while requested; actual smaller viewport is also honored.
        height: terminal.keyboardWanted ? Math.min(terminal.height, 480) : terminal.height
        enabled: !terminal.confirming
        Row {
            id: tabs
            spacing: 6; height: 48; width: parent.width
            Repeater {
                model: terminal.controller ? terminal.controller.tabs : []
                delegate: SettingButton {
                    required property int index
                    required property var modelData
                    objectName: "terminalTab"
                    theme: terminal.theme; typeface: terminal.typeface
                    width: 100; label: modelData.label + (modelData.alive ? "" : " · ×")
                    filled: terminal.controller && index === terminal.controller.selected
                    onClicked: {
                        terminal.clearSelection(); terminal.clearModifiers()
                        terminal.controller.choose(index)
                        if (terminal.keyboardWanted) input.forceActiveFocus()
                    }
                }
            }
            SettingButton {
                objectName: "terminalAdd"
                theme: terminal.theme; typeface: terminal.typeface; label: "+"; width: 52
                enabled: !!terminal.controller && terminal.controller.canAdd
                onClicked: {
                    terminal.clearSelection(); terminal.clearModifiers()
                    terminal.controller.add()
                    if (terminal.keyboardWanted) input.forceActiveFocus()
                }
            }
            SettingButton {
                theme: terminal.theme; typeface: terminal.typeface; label: "Закрити"; width: 112
                enabled: !!terminal.controller && terminal.controller.selected >= 0
                onClicked: terminal.controller.requestClose()
            }
        }
        Row {
            id: actions
            y: 50; height: 44; spacing: 4
            SettingButton {
                theme: terminal.theme; typeface: terminal.typeface; label: "Копіювати"; width: 112
                enabled: terminal.firstRow >= 0
                onClicked: terminal.copy()
            }
            SettingButton {
                theme: terminal.theme; typeface: terminal.typeface; label: "Вставити"; width: 104
                enabled: !!terminal.controller && terminal.controller.selected >= 0
                onClicked: terminal.controller.requestPaste()
            }
            SettingButton { theme: terminal.theme; typeface: terminal.typeface; label: "↑ Історія"; width: 110
                onClicked: if (terminal.controller) terminal.controller.page(-1) }
            SettingButton { theme: terminal.theme; typeface: terminal.typeface; label: "↓"; width: 48
                onClicked: if (terminal.controller) terminal.controller.page(1) }
            SettingButton { theme: terminal.theme; typeface: terminal.typeface; label: "До кінця"; width: 108
                onClicked: if (terminal.controller) terminal.controller.page(0) }
            SettingButton { theme: terminal.theme; typeface: terminal.typeface; label: "A−"; width: 48
                onClicked: terminal.fontSize = Math.max(12,terminal.fontSize-1) }
            SettingButton { theme: terminal.theme; typeface: terminal.typeface; label: "A+"; width: 48
                onClicked: terminal.fontSize = Math.min(30,terminal.fontSize+1) }
            SettingButton { theme: terminal.theme; typeface: terminal.typeface; label: "⌨"; width: 48
                visible: terminal.keyboardWanted; onClicked: terminal.hideInput() }
        }
        Rectangle {
            id: display
            objectName: "terminalDisplay"
            x: 0; y: 100; width: parent.width; height: Math.max(80, parent.height-y-83)
            color: terminal.paper; radius: 12; border.width: 1; border.color: terminal.theme.colorFor("line")
            clip: true
            onWidthChanged: terminal.dimensionsChanged()
            onHeightChanged: terminal.dimensionsChanged()
            ListView {
                id: rows
                x: 6; y: 6; width: display.width-12; height: display.height-12
                clip: true; interactive: false; cacheBuffer: 0
                model: terminal.controller ? terminal.controller.rows : null
                delegate: Item {
                    id: row
                    required property int index
                    required property var runs
                    width: rows.width; height: terminal.line
                    Canvas {
                        id: canvas
                        anchors.fill: parent
                        property var currentRuns: row.runs
                        property color defaultInk: terminal.ink
                        property color defaultPaper: terminal.paper
                        property int pixels: terminal.fontSize
                        property real step: terminal.cell
                        onCurrentRunsChanged: requestPaint()
                        onDefaultInkChanged: requestPaint()
                        onDefaultPaperChanged: requestPaint()
                        onPixelsChanged: requestPaint()
                        onStepChanged: requestPaint()
                        onWidthChanged: requestPaint()
                        onHeightChanged: requestPaint()
                        onPaint: {
                            const ctx = getContext("2d")
                            ctx.clearRect(0,0,width,height)
                            if (!currentRuns) return
                            ctx.textAlign = "left"
                            ctx.textBaseline = "middle"
                            for (let i=0;i<currentRuns.length;++i) {
                                const run=currentRuns[i], x=run[0]*step, w=run[1]*step
                                let fg=run[3] || defaultInk, bg=run[4] || defaultPaper
                                if (run[9]) { const tmp=fg; fg=bg; bg=tmp }
                                ctx.fillStyle=bg; ctx.fillRect(x,0,w,height)
                                ctx.save(); ctx.beginPath(); ctx.rect(x,0,w,height); ctx.clip()
                                ctx.fillStyle=fg
                                ctx.font=(run[6]?"italic ":"")+(run[5]?"bold ":"")+pixels+"px monospace"
                                ctx.fillText(run[2],x,height/2)
                                if (run[7]) ctx.fillRect(x,height-2,w,1)
                                if (run[8]) ctx.fillRect(x,height/2,w,1)
                                ctx.restore()
                            }
                        }
                    }
                    Rectangle {
                        anchors.fill: parent; color: "transparent"
                        border.color: terminal.theme.colorFor("accent"); border.width: 1
                        visible: terminal.firstRow >= 0 && row.index >= Math.min(terminal.firstRow,terminal.lastRow)
                            && row.index <= Math.max(terminal.firstRow,terminal.lastRow)
                    }
                }
            }
            Rectangle {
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
                horizontalAlignment: Text.AlignHCenter; visible: rows.count === 0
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
                    if (i>=0 && i<rows.count) { terminal.firstRow=i; terminal.lastRow=i }
                }
                onTapped: {
                    if (held) return
                    if (terminal.firstRow>=0) {
                        const i=Math.floor((point.position.y-6)/terminal.line)
                        if (i>=0 && i<rows.count) terminal.lastRow=i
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
                    const ctrl=!!(event.modifiers & Qt.ControlModifier), alt=!!(event.modifiers & Qt.AltModifier)
                    const shift=!!(event.modifiers & Qt.ShiftModifier)
                    if (ctrl && shift && event.key===Qt.Key_V) { terminal.controller.requestPaste(); event.accepted=true; return }
                    if (ctrl && shift && event.key===Qt.Key_C) { terminal.copy(); event.accepted=true; return }
                    const keys={ [Qt.Key_Escape]:"Esc",[Qt.Key_Tab]:"Tab",[Qt.Key_Return]:"Enter",[Qt.Key_Enter]:"Enter",
                        [Qt.Key_Backspace]:"Backspace",[Qt.Key_Delete]:"Delete",[Qt.Key_Up]:"↑",[Qt.Key_Down]:"↓",
                        [Qt.Key_Left]:"←",[Qt.Key_Right]:"→",[Qt.Key_Home]:"Home",[Qt.Key_End]:"End",
                        [Qt.Key_PageUp]:"PageUp",[Qt.Key_PageDown]:"PageDown" }
                    let name=keys[event.key]
                    if (!name && (ctrl || alt) && event.key>=32 && event.key<=126)
                        name=String.fromCharCode(event.key)
                    if (name) { terminal.key(name,ctrl,alt); event.accepted=true }
                }
            }
        }
        Row {
            id: special
            y: display.y+display.height+4; spacing: 3; height: 48
            Repeater {
                model: ["Esc","Tab","Ctrl","Alt","↑","↓","←","→","|","~","/","-","↵","⌫"]
                delegate: SettingButton {
                    required property string modelData
                    objectName: "terminalSpecialKey"
                    theme: terminal.theme; typeface: terminal.typeface
                    label: modelData; width: 48; height: 48
                    filled: modelData==="Ctrl" ? terminal.ctrl : modelData==="Alt" ? terminal.alt : false
                    onClicked: {
                        if (modelData==="Ctrl") terminal.ctrl=!terminal.ctrl
                        else if (modelData==="Alt") terminal.alt=!terminal.alt
                        else terminal.key(modelData==="↵"?"Enter":modelData==="⌫"?"Backspace":modelData,false,false)
                        if (terminal.keyboardWanted) input.forceActiveFocus()
                    }
                }
            }
        }
        SettingText {
            x: 4; y: special.y+special.height+3; width: parent.width-8; height: 26
            theme: terminal.theme; typeface: terminal.typeface; role: "muted"
            metric: theme.typeScale.footnote; elide: Text.ElideRight
            text: terminal.controller ? (terminal.controller.message || (terminal.controller.historyView ?
                "Історія · новий вивід повертає до кінця" : "Довге натискання — вибір рядків")) : ""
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
                    terminal.controller.confirmation==="tab" ? "Завершити цей активний сеанс?" :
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
    Component.onCompleted: dimensionsChanged()
}
