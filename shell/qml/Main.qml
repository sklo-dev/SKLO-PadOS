// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Window

Item {
    id: root
    width: 768
    height: 1024
    required property var settings
    property var iconSources: ({})
    required property var live
    property bool asyncAssets: true
    property var keyboardBridge:typeof shellKeyboardBridge!=="undefined"?shellKeyboardBridge:null
    property var externalKeyboard: null
    readonly property real keyboardAvailableHeight: Math.max(240,Math.min(1024,root.height/Math.max(.01,root.designScale))-(keyboard?keyboard.reservedHeight:0))
    Theme { id: shellTheme; day: root.live.tone === "day"; asyncAssets: root.asyncAssets; sceneRoot: scene }
    // Test/standalone QML callers may omit dockModel; production supplies
    // the Python model, not an independently computed running order.
    property var dockModel: ({items: settings.dock.apps, pinnedCount: settings.dock.apps.length, hasExtra: false})
    // Actual migrated pins, with a separate MRU section.
    readonly property var displayDockModel: {
        const base=root.dockModel
        if(!base)return {items:[],pinnedCount:0,hasExtra:false}
        const activeId=root.screenName==="program"?root.programId:""
        const pins=base.items.slice(0,base.pinnedCount)
        const seen=new Set(pins.map(a=>a.app_id))
        let extra=(base.recentMode?base.recentItems||[]:base.items.slice(base.pinnedCount)).filter(a=>{
            if(seen.has(a.app_id))return false
            seen.add(a.app_id);return true
        })
        const recent = base.recentIds || base.items.map(a=>a.app_id)
        function rank(a) {
            const i=recent.indexOf(a.app_id)
            return i<0?recent.length:i
        }
        extra.sort((a,b)=>rank(a)-rank(b))
        const local = root.programTiles.find(a=>a.app_id===activeId)
        if (!base.recentMode && local && !seen.has(activeId)) {
            const item=Object.assign({},local,root.appMenus[activeId]||{}, {running:true,state:""})
            if (!item.menu) item.menu=[{action:"open",label:"Відкрити",enabled:true,conId:""},
                {action:"pin",label:pins.length<5?"Додати в Dock":"Dock заповнений (5)",enabled:pins.length<5,conId:""}]
            if(root.homeWorkspace) extra.unshift(item)
            else extra.push(item)
        }
        if (base.recentMode) {
            extra=extra.map(app=>{
                let rows=(app.menu||[]).filter(row=>row.action!=="forgetRecent")
                rows.push({action:"forgetRecent",label:"Прибрати з нещодавніх",enabled:true,conId:""})
                return Object.assign({},app,{menu:rows})
            })
        }
        function localState(app) {
            if(!root.programTiles.some(tile=>tile.app_id===app.app_id))return app
            const running=app.app_id===activeId
            let rows=(app.menu||[]).filter(row=>row.action!=="close")
            if(running)rows.push({action:"close",label:"Завершити",enabled:true,conId:""})
            return Object.assign({},app,{running:running,menu:rows})
        }
        extra=extra.slice(0,3)
        return {items:pins.concat(extra).map(localState),pinnedCount:pins.length,hasExtra:extra.length>0}
    }
    property string screenName: "home"
    property string returnScreen: "home"
    property string presentedScreen: ""
    property bool animateDesktop: false
    onScreenNameChanged: {
        // Сховище не переживає відхід з екрана програми.
        if (screenName !== "program" && vaultSectionOpen) programModel.close()
        closeDockOverlay(); presentScreen()
    }
    Component.onCompleted: {
        presentScreen()
        statusBar.setClockCompact(desiredClockCompact, false)
        clockReady = true
    }
    // Coalesce workspace + home_arrived + modal/screen changes in one turn.
    // The full-size StatusBar retains its compact endpoint while off-workspace.
    readonly property bool clockCompact: statusBar.compactClock
    property bool clockReady: false
    readonly property bool desiredClockCompact: !homeWorkspace || presentedScreen !== "home" ||
        shadeOpen || switcherOpen || (!!settingsModel && settingsModel.menuOpen)
    onDesiredClockCompactChanged: if (clockReady) clockUpdate.restart()
    Timer {
        id: clockUpdate
        interval: 0; repeat: false
        onTriggered: statusBar.setClockCompact(root.desiredClockCompact, root.homeWorkspace)
    }
    function presentScreen() {
        if (presentedScreen === screenName) return
        if (dock && dock.menuAppId !== "") dock.dismissMenu()
        animateDesktop = (presentedScreen === "home" && screenName === "apps") ||
                         (presentedScreen === "apps" && screenName === "home")
        if (presentedScreen !== "" && screenName === "home") hideKeyboardRequested(false)
        presentedScreen = screenName
    }
    property var settingsModel: null
    readonly property var timePrefs: settingsModel && settingsModel.data.timePrefs ?
                                     settingsModel.data.timePrefs : ({format24: true, style: "large"})
    property var notificationModel: null
    property var programModel: null
    readonly property bool vaultSectionOpen: !!programModel && programModel.vaultSectionActive === true
    readonly property bool alarmWanted: !!programModel && programModel.ringing === true
    onAlarmWantedChanged: {
        if (alarmWanted) {
            cancelDockSelection()
            closeDockOverlay()
            if (switcherOpen) switcherModel.close()
            shadeOpen=false
            if (settingsModel && settingsModel.menuOpen) settingsModel.closeMenu()
            if (dock.menuAppId !== "") dock.dismissMenu()
            hideKeyboardRequested(true)
            if (!layered && !homeWorkspace) backHomeRequested()
        } else Qt.callLater(root.restoreFocus)
    }
    property var screenshotModel: null
    property string pendingScreenshot: ""
    readonly property bool screenshotThumbWanted: !!screenshotModel && screenshotModel.thumbnailVisible &&
        !alarmWanted && !switcherOpen && !shadeOpen && !(settingsModel && settingsModel.menuOpen)
    readonly property bool screenshotFlashWanted: !alarmWanted && !!screenshotModel && screenshotModel.flash
    function screenshotFromShade() {
        if (!screenshotModel || screenshotModel.busy || vaultSectionOpen) return
        shadeOpen = false
        screenshotModel.request()
    }
    function openSettingsFromShade() {
        shadeOpen = false
        if (oskBlocked || pendingDockAction || pendingScreenshot || programCloseTarget !== "") return
        pendingDockAction = {kind:"launch", appId:"sklo-settings", conId:""}
        Qt.callLater(root.continueDockSelection)
    }
    function openScreenshot(path) {
        closeDockOverlay()
        cancelDockSelection()
        if (!path || !programModel || oskBlocked || programCloseTarget !== "") return
        pendingScreenshot = path
        if (screenshotModel) screenshotModel.dismiss()
        if (!homeWorkspace) {
            screenshotNavigationDeadline.restart()
            backHomeRequested()
            return
        }
        continueScreenshot()
    }
    function continueScreenshot() {
        if (!pendingScreenshot || !homeWorkspace || oskBlocked || programCloseTarget !== "") return
        screenshotNavigationDeadline.stop()
        if (screenName === "program" && programId !== "sklo-files" && programId !== "sklo-viewer") {
            closeProgram("apps")
            return
        }
        if (screenName !== "program") {
            const previous = screenName === "settings" ? returnScreen : screenName
            keyboard.hide()
            screenName = "apps"
            showProgram("sklo-viewer")
            if (programId === "sklo-viewer") returnScreen = previous === "home" ? "home" : "apps"
        }
        if (programLoader.item) programLoader.item.prepareScreenshot()
        const path = pendingScreenshot
        pendingScreenshot = ""
        if (!programModel.viewScreenshot(path)) {
            if (screenshotModel) screenshotModel.openFailed()
        }
    }
    Timer {
        id: screenshotNavigationDeadline
        interval: 5000; repeat: false
        onTriggered: {
            root.pendingScreenshot = ""
            if (root.screenshotModel) root.screenshotModel.openFailed()
        }
    }
    property var appManager: null
    property string managedAppId: ""
    readonly property var visibleAppsSettings: Object.assign({},settings,{apps:settings.apps.filter(a=>!appManager || !appManager.hidden.includes(a.app_id))})
    property var programTiles: []
    property var appMenus: ({})
    readonly property var displayAppMenus: {
        const result = Object.assign({}, root.appMenus)
        for (const app of root.settings.apps.concat(root.programTiles)) {
            if (!result[app.app_id]) {
                const shown = root.dockModel.items.find(row => row.app_id === app.app_id)
                result[app.app_id] = shown || Object.assign({}, app, {menu: [
                    {action:"open", label:"Відкрити", enabled:true, conId:""},
                    {action:"pin", label:root.dockModel.pinnedCount < 5 ? "Додати в Dock" : "Dock заповнений (5)",
                     enabled:root.dockModel.pinnedCount < 5, conId:""}
                ]})
            }
        }
        result["sklo-settings"] = {name:"Налаштування", app_id:"sklo-settings", menu:[
            {action:"open",label:"Відкрити",enabled:true,conId:""},
            {action:"pin",label:"Додати в Dock — недоступно",enabled:false,conId:""}
        ]}
        return result
    }
    property string programId: ""
    property string programCloseTarget: ""
    signal programCloseFinished(bool success)
    property var switcherModel: null
    readonly property bool switcherOpen: !!switcherModel && switcherModel.opened
    property bool dockOverlayOpen: false
    readonly property bool dockOverlayBlocked: alarmWanted || switcherOpen || shadeOpen ||
        (!!settingsModel && (settingsModel.menuOpen || !!settingsModel.dialog.source))
    onDockOverlayBlockedChanged: if (dockOverlayBlocked) {
        closeDockOverlay()
        if (pendingDockAction) cancelDockSelection()
    }
    property var pendingDockAction: null
    property int dockNavigationToken: 0
    property bool dockWaitingHome: false
    signal dockHomeRequested(int token)
    readonly property bool oskBlocked: alarmWanted || switcherOpen || shadeOpen || dockOverlayOpen || (!!settingsModel && settingsModel.menuOpen)
    function showDockOverlay() {
        if (dockOverlayOpen || dockOverlayBlocked || programCloseTarget !== "" || pendingDockAction || pendingScreenshot) return
        // Both Home and the catalog already display the Dock. Without a
        // layer surface a foreign workspace cannot display this overlay.
        if (homeWorkspace && (screenName === "home" || screenName === "apps")) return
        if (!homeWorkspace && !layered) return
        dockOverlayOpen = true
        if (!homeWorkspace) hideKeyboardRequested(true)
    }
    function closeDockOverlay() {
        if (dockOverlayOpen) {
            dockOverlayOpen = false
            Qt.callLater(root.restoreFocus)
        }
    }
    function cancelDockSelection() {
        if (pendingDockAction && pendingDockAction.folderPath) filesOpenFailed()
        pendingDockAction = null
        dockWaitingHome = false
        dockNavigationDeadline.stop()
        dockNavigationToken++
    }
    function selectDock(kind, appId, conId) {
        if (!dockOverlayOpen || dockOverlayBlocked || pendingDockAction) return
        closeDockOverlay()
        if (kind==="close") {
            if (screenName==="program" && programId===appId) closeProgram("home")
            else quitRequested(appId)
            return
        }
        if (kind==="force") { forceRequested(appId); return }
        pendingDockAction = {kind:kind, appId:appId, conId:conId||""}
        // Let the exclusive layer unmap before asking sway to focus a window.
        Qt.callLater(root.continueDockSelection)
    }
    signal filesOpenFailed()
    function openExternalFolder(path) {
        if (!path || !programModel || oskBlocked || vaultSectionOpen || dockOverlayBlocked ||
                pendingDockAction || pendingScreenshot || programCloseTarget!=="" ||
                (appManager && appManager.destructiveBusy) ||
                (programId==="sklo-files" && programModel.files && programModel.files.busy)) return false
        pendingDockAction={kind:"launch",appId:"sklo-files",conId:"",folderPath:path}
        Qt.callLater(root.continueDockSelection)
        return true
    }
    function presentExternalFolder(action) {
        if (!action.folderPath) return
        if (programLoader.item) programLoader.item.prepareScreenshot()
        if (!programModel.files || !programModel.files.openDirectory(action.folderPath))
            filesOpenFailed()
    }
    function continueDockSelection() {
        if (!pendingDockAction || dockWaitingHome || programCloseTarget !== "") return
        const action = pendingDockAction
        if (dockOverlayBlocked) { cancelDockSelection(); return }
        const builtin = programTiles.some(row=>row.app_id===action.appId)
        const local = builtin || action.kind==="apps" || action.kind==="manage" || action.appId==="sklo-settings"
        if (local && !homeWorkspace) {
            dockWaitingHome = true
            dockNavigationDeadline.restart()
            dockHomeRequested(++dockNavigationToken)
            return
        }
        if (screenName==="program" && (local || homeWorkspace) && programId!==action.appId &&
                (local || programId!=="sklo-terminal")) {
            closeProgram("home")
            return
        }
        pendingDockAction = null
        if (local) {
            if (builtin && screenName==="program" && programId===action.appId) {
                if(action.eventId && programLoader.item)programLoader.item.openCalendarEvent(action.eventId,action.eventDay)
                presentExternalFolder(action)
                return
            }
            if (action.kind==="manage") { manageApp(action.appId); return }
            if (action.appId==="sklo-settings") { showSettings(); return }
            const previous = screenName
            screenName = "apps"
            if (builtin) {
                showProgram(action.appId)
                if(programId===action.appId) {
                    returnScreen=previous==="home"?"home":"apps"
                    if(action.eventId && programLoader.item)programLoader.item.openCalendarEvent(action.eventId,action.eventDay)
                    presentExternalFolder(action)
                } else if (action.folderPath) filesOpenFailed()
            }
        } else if (action.kind==="window") focusWindowRequested(action.appId,action.conId)
        else if (action.kind==="focus") focusRequested(action.appId)
        else launchRequested(action.appId)
    }
    function dockHomeReady(token, ok) {
        if (token!==dockNavigationToken || !dockWaitingHome) return
        dockWaitingHome = false
        dockNavigationDeadline.stop()
        if (!ok) { cancelDockSelection(); return }
        homeWorkspace = true
        continueDockSelection()
    }
    Timer {
        id: dockNavigationDeadline
        interval: 5000; repeat: false
        onTriggered: root.cancelDockSelection()
    }
    onOskBlockedChanged: {
        if(oskBlocked&&keyboard)keyboard.hide()
        if (oskBlocked && (screenName === "program" || screenName === "apps" || screenName === "settings")) {
            Qt.inputMethod.commit()
            Qt.inputMethod.hide()
            if (screenName === "apps") appsPanel.clearSearchFocus()
            if (!shadeOpen) hideKeyboardRequested(layered)
        }
    }
    readonly property bool bannerWanted: !!notificationModel && !!notificationModel.banner.id &&
                                          !alarmWanted && !shadeOpen && !switcherOpen && !(settingsModel && settingsModel.menuOpen)
    property bool layered: false
    onLayeredChanged: if (!layered && alarmWanted && !homeWorkspace) backHomeRequested()
    property bool homeWorkspace: true
    onHomeWorkspaceChanged: {
        closeDockOverlay()
        if(!homeWorkspace&&keyboard)keyboard.hide()
        if(homeWorkspace&&pendingScreenshot) Qt.callLater(root.continueScreenshot)
        if (clockReady && !homeWorkspace) {
            clockUpdate.stop()
            statusBar.setClockCompact(true, false)
        }
    }
    property bool shadeOpen: false
    onShadeOpenChanged: {
        if (settingsModel) settingsModel.quickOpen(shadeOpen)
        if (shadeOpen) hideKeyboardRequested(layered)
    }
    property string settingsPage: "root"
    signal launchRequested(string appId)
    signal focusRequested(string appId)
    signal focusWindowRequested(string appId, string conId)
    signal quitRequested(string appId)
    signal forceRequested(string appId)
    signal pinRequested(string appId)
    signal forgetRecentRequested(string appId)
    signal hideKeyboardRequested(bool anyWorkspace)
    // Legacy signal retained for diagnostics only; never connected to Squeekboard.
    signal showKeyboardRequested()
    signal backHomeRequested()
    property string requesting: ""
    property string requestKind: ""
    property alias dockMenuApp: dock.menuAppId
    property bool homeKeyPressed: false
    focus: true
    function restoreFocus() {
        if(keyboard&&keyboard.opened)return
        if (alarmWanted) {
            if (alarmLoader.item) alarmLoader.item.forceActiveFocus()
            return
        }
        if (layered && (dockOverlayOpen || shadeOpen || switcherOpen || (settingsModel && settingsModel.menuOpen))) return
        if (powerMenuLoader.item) powerMenuLoader.item.forceActiveFocus()
        else if (switcherLoader.item) switcherLoader.item.forceActiveFocus()
        else if (shadeLoader.item) shadeLoader.item.forceActiveFocus()
        else if (dockOverlayLoader.item) dockOverlayLoader.item.forceActiveFocus()
        else if (settingsLoader.item) settingsLoader.item.restoreFocus()
        else if (programLoader.item) programLoader.item.restoreFocus()
        else root.forceActiveFocus()
    }
    function back() {
        if (alarmWanted) return
        if (settingsModel && settingsModel.menuOpen) settingsModel.closeMenu()
        else if (switcherOpen) switcherModel.close()
        else if (shadeOpen) shadeOpen = false
        else if (dockOverlayOpen) closeDockOverlay()
        else if (dock.menuAppId !== "") dock.dismissMenu()
        else if (screenName === "apps" && appsPanel.textMenuOpen) appsPanel.dismissTextMenu()
        else if (keyboard.opened) {keyboard.hide();root.restoreFocus()}
        else if (screenName === "settings") {
            if (settingsLoader.item) settingsLoader.item.back()
            else screenName = returnScreen
        }
        else if (screenName === "program") {
            if (programLoader.item) programLoader.item.back()
            else closeProgram(returnScreen)
        }
        else if (screenName === "apps") screenName = "home"
    }
    function longBack() {
        if (alarmWanted) return
        keyboard.hide()
        cancelDockSelection()
        const hadDock = dockOverlayOpen
        if (hadDock) closeDockOverlay()
        if (!homeWorkspace && !oskBlocked && !hadDock) return
        // Queue the workspace move before overlay dismissal can restore its previous workspace.
        if (oskBlocked || hadDock) backHomeRequested()
        if (settingsModel && settingsModel.menuOpen) settingsModel.closeMenuForHome()
        if (screenName !== "home" || shadeOpen || switcherOpen || dock.menuAppId !== "") goHome()
    }
    function goHome() {
        cancelDockSelection()
        keyboard.hide()
        homeArrived(false)
    }
    function homeArrived(returning) {
        closeDockOverlay()
        if (settingsModel && settingsModel.menuOpen) return
        if (switcherOpen) switcherModel.close()
        shadeOpen = false
        if (dock.menuAppId !== "") dock.dismissMenu()
        if (screenName === "program") {
            if (returning && programId === "sklo-terminal") restoreFocus()
            else closeProgram("home")
            return
        }
        returnScreen = "home"
        screenName = "home"
        root.forceActiveFocus()
    }
    function isHomeKey(key) {
        return key === Qt.Key_Super_L || key === Qt.Key_Meta || key === Qt.Key_HomePage
    }
    Keys.onPressed: function(event) {
        if (!event.isAutoRepeat) homeKeyPressed = isHomeKey(event.key)
        if (event.key === Qt.Key_Back) {
            root.back()
            event.accepted = true
        }
    }
    Keys.onReleased: function(event) {
        if (!event.isAutoRepeat && isHomeKey(event.key) && homeKeyPressed) {
            homeKeyPressed = false
            root.goHome()
            event.accepted = true
        }
    }
    function showProgram(appId) { openProgram(appId, false) }
    // Home hub widgets open their program and return to Home.
    function openFromHome(appId) {
        if (screenName !== "home") return false
        openProgram(appId, false, true)
        return programId === appId
    }
    function openProgram(appId, fromManagement, fromHub) {
        const fromDock = screenName === "home" && (fromHub === true || displayDockModel.items.some(row => row.app_id === appId))
        if ((screenName !== "apps" && !fromDock && !(fromManagement && screenName==="settings")) || !programModel || oskBlocked ||
                !programTiles.some(tile => tile.app_id === appId)) return
        if (!programModel.open(appId)) return
        // Opening from management returns to its former Home/Apps page, not a stale Settings loader.
        if (!fromManagement) returnScreen = screenName
        programId = appId
        screenName = "program"
    }
    function closeProgram(target) {
        if (screenName !== "program") return
        keyboard.hide()
        if (programCloseTarget !== "") {
            if (target === "home") programCloseTarget = target
            return
        }
        Qt.inputMethod.commit()
        programCloseTarget = target
        if (programModel.prepareClose()) finishProgramClose(true)
    }
    function cancelProgramClose() {
        cancelDockSelection()
        pendingScreenshot = ""
        programCloseTarget = ""
        programModel.cancelClose()
    }
    function finishProgramClose(success) {
        if (programCloseTarget === "") return
        const target = programCloseTarget
        programCloseTarget = ""
        if (success) releaseProgram(target)
        programCloseFinished(success)
        if (pendingDockAction) {
            if (success) Qt.callLater(root.continueDockSelection)
            else cancelDockSelection()
        }
        if (pendingScreenshot) {
            if (success) Qt.callLater(root.continueScreenshot)
            else pendingScreenshot = ""
        }
    }
    function releaseProgram(target) {
        // Detach local input before either Loader loses its item.
        keyboard.hide()
        Qt.inputMethod.hide()
        if (target !== "home") hideKeyboardRequested(false)
        // Unload the inner page before detaching its containing panel.
        programId = ""
        screenName = target === "home" ? "home" : "apps"
        programModel.close()
        if (target === "home") returnScreen = "home"
        restoreFocus()
    }
    Connections {
        target: root.programModel || null
        function onCloseReady(success) { root.finishProgramClose(success) }
        function onFileNoteRequested(ident) { Qt.callLater(root.openNoteFromFiles, ident) }
        function onScanFolderRequested(path) { Qt.callLater(root.openExternalFolder, path) }
        function onProgramSwitched(appId) {
            if (root.screenName !== "program") return
            keyboard.hide()
            root.programId = appId
            root.restoreFocus()
        }
    }
    Connections {
        target:root.programModel?root.programModel.calendar:null
        function onOpenRequested(ident,day){Qt.callLater(root.openCalendarNotice,ident,day)}
    }
    function openCalendarNotice(ident,day) {
        if(!programModel || alarmWanted || pendingScreenshot || pendingDockAction || programCloseTarget!=="" ||
            (appManager && appManager.destructiveBusy) ||
            (settingsModel && (settingsModel.menuOpen || !!settingsModel.dialog.source)))return
        if(switcherOpen)switcherModel.close()
        shadeOpen=false
        closeDockOverlay()
        pendingDockAction={kind:"launch",appId:"sklo-calendar",conId:"",eventId:ident,eventDay:day}
        Qt.callLater(root.continueDockSelection)
    }
    function openNoteFromFiles(ident) {
        if (root.programId !== "sklo-files" || root.programCloseTarget !== "" || root.oskBlocked) return
        const previous = root.returnScreen
        root.releaseProgram("apps")
        root.showProgram("sklo-notes")
        if (root.programId === "sklo-notes") {
            root.returnScreen = previous
            root.programModel.selectNote(ident)
        }
    }
    function showSettings() {
        if (screenName !== "settings") {
            managedAppId = ""
            settingsPage = "root"
            returnScreen = screenName
            screenName = "settings"
        }
    }
    function manageApp(appId) {
        if (!appManager || !appManager.contains(appId) || oskBlocked || screenName==="program") return
        if (screenName !== "settings") {
            returnScreen=screenName
            managedAppId=appId
            settingsPage="programs"
            screenName="settings"
        } else if (settingsLoader.item) settingsLoader.item.manage(appId)
    }
    function openManagedApp(appId) {
        if (!appManager || appManager.busy || !appManager.contains(appId) || screenName!=="settings" || oskBlocked) return
        if (programTiles.some(t=>t.app_id===appId)) openProgram(appId,true)
        else {
            screenName=returnScreen
            launchRequested(appId)
        }
    }
    readonly property real designScale: width / 768
    // QQuickView's logical dimensions already account for compositor scaling.
    // SVG sourceSize uses the physical scale, while the QML tree uses logical scale.
    readonly property real rasterScale: designScale * Screen.devicePixelRatio

    Rectangle {
        anchors.fill: parent
        color: !root.layered && settingsModel && settingsModel.menuOpen ? "#000000" : shellTheme.colorFor("backdrop")
    }
    Item {
        id: scene
        width: 768
        height: 1024
        Loader {
            id:alarmLoader;anchors.fill:parent;z:30
            active:!root.layered&&root.alarmWanted
            onLoaded:item.forceActiveFocus()
            sourceComponent:AlarmRing {theme:shellTheme;typeface:root.settings.font;controller:root.programModel;format24:root.timePrefs.format24}
        }
        Loader {
            x: 16; y: scene.height-264; width: 184; height: 248; z: 20
            active: !root.layered && root.homeWorkspace && root.screenshotThumbWanted
            sourceComponent: ScreenshotThumbnail {
                theme: shellTheme; typeface: root.settings.font
                controller: root.screenshotModel
                onOpenRequested: function(path) { root.openScreenshot(path) }
            }
        }
        Rectangle {
            objectName: "screenshotFlash"
            anchors.fill: parent; z: 21; color: "white"; enabled: false
            visible: !root.layered && root.homeWorkspace && root.screenshotFlashWanted
        }
        scale: root.designScale
        transformOrigin: Item.TopLeft
        Background { settings: root.settings; renderScale: root.rasterScale; theme: shellTheme }
        KeyboardPanel {
            id:keyboard
            theme:shellTheme;typeface:root.settings.font;bridge:root.keyboardBridge
            width:scene.width;y:Math.min(scene.height,root.height/Math.max(.01,root.designScale))-height;z:10
            blocked:root.oskBlocked||!root.homeWorkspace||!["program","settings","apps"].includes(root.screenName)
            onEnsureVisible:function(item){
                // Scroll only enclosing Flickables. For TextEdit use the caret,
                // not the potentially document-sized item.
                let current=item.parent
                while(current && current!==scene){
                    if(current.contentItem!==undefined && current.contentY!==undefined && current.contentHeight!==undefined){
                        const caret=item.cursorRectangle
                        const pt=item.mapToItem(current,0,caret?caret.y:0)
                        const bottom=pt.y+(caret?caret.height:item.height)
                        if(bottom>current.height-12)current.contentY=Math.min(Math.max(0,current.contentHeight-current.height),current.contentY+bottom-current.height+12)
                        else if(pt.y<8)current.contentY=Math.max(0,current.contentY+pt.y-8)
                    }
                    current=current.parent
                }
            }
        }
        TapHandler {
            gesturePolicy:TapHandler.DragThreshold;longPressThreshold:.5
            property int revision:0
            property bool held:false
            onPressedChanged:if(pressed){revision=keyboard.serial;held=false}
            onLongPressed:held=true
            onTapped:function(eventPoint,button){
                if(!held&&revision===keyboard.serial)keyboard.outsideTap(scene,eventPoint.position)
            }
        }
        Connections{target:root;function onScreenNameChanged(){keyboard.hide()}}
        Wallpaper {
            theme: shellTheme
            catalog: root.screenName === "apps"
            visible: root.screenName === "home" || root.screenName === "apps"
        }
        Home {
            settings: root.settings
            theme: shellTheme
            live: root.live
            controller: root.programModel
            clockLarge: root.timePrefs.style !== "compact"
            visible: root.screenName === "home"
            enabled: !root.shadeOpen && !root.switcherOpen && !root.dockOverlayOpen && dock.menuAppId === "" &&
                     !(root.settingsModel && root.settingsModel.menuOpen)
            onOpenRequested: function(appId) { root.openFromHome(appId) }
            onNewNoteRequested: if (root.openFromHome("sklo-notes")) root.programModel.newNote()
            onNoteRequested: function(ident) { if (root.openFromHome("sklo-notes")) root.programModel.selectNote(ident) }
        }
        Apps {
            id: appsPanel
            menuHost: scene
            settings: root.visibleAppsSettings
            iconSources: root.iconSources
            programTiles: root.programTiles
            theme: shellTheme
            renderScale: root.rasterScale
            availableHeight:root.keyboardAvailableHeight-(keyboard.opened?dock.panelHeight+shellTheme.gestureInset:0)
            opened: root.presentedScreen === "apps"
            animate: root.animateDesktop
            visible: !settingsLoader.active && !programLoader.active && (opened || searchOpacity > 0)
            enabled: opened && !root.shadeOpen && !root.switcherOpen && !(root.settingsModel && root.settingsModel.menuOpen)
            onLaunchRequested: function(appId) { root.launchRequested(appId) }
            onSettingsRequested: root.showSettings()
            onProgramRequested: function(appId) { root.showProgram(appId) }
            onMenuRequested: function(appId, x, y) { dock.openAppMenu(appId, x, y) }
            onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { if(!root.oskBlocked)keyboard.request(field,purpose,enterLabel,terminalTarget) }
            onKeyboardHideRequested: keyboard.hide()
        }
        Loader {
            id: settingsLoader
            objectName: "settingsLoader"
            active: root.screenName === "settings"
            enabled: !root.shadeOpen && !root.switcherOpen && !(root.settingsModel && root.settingsModel.menuOpen)
            sourceComponent: Component {
                SettingsPanel {
                    settings: root.settings; theme: shellTheme
                    live: root.live
                    availableHeight:root.keyboardAvailableHeight
                    keyboardController:keyboard
                    controller: root.settingsModel
                    programController: root.programModel
                    initialPage: root.settingsPage
                    initialApp: root.managedAppId
                    manager: root.appManager
                    iconSources:root.iconSources
                    renderScale:root.rasterScale
                    onOpenApp: function(appId) {root.openManagedApp(appId)}
                    onOpenVaultRequested: {
                        keyboard.hide()
                        root.openProgram("sklo-vault", true)
                    }
                    onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { if(!root.oskBlocked)keyboard.request(field,purpose,enterLabel,terminalTarget) }
                    onKeyboardHideRequested: keyboard.hide()
                    onCloseRequested: {
                        keyboard.hide()
                        Qt.inputMethod.hide()
                        root.hideKeyboardRequested(false)
                        root.screenName = root.returnScreen
                        root.forceActiveFocus()
                    }
                }
            }
        }
        Loader {
            id: programLoader
            objectName: "programLoader"
            active: root.screenName === "program" && !!root.programModel
            visible: !root.layered || root.homeWorkspace
            // Сховище блокується й тоді, коли оболонку перекрито чужим робочим простором.
            enabled: visible && !root.oskBlocked && (!root.vaultSectionOpen || root.homeWorkspace)
            sourceComponent: Component {
                ProgramPanel {
                    settings: root.settings; theme: shellTheme
                    controller: root.programModel; appId: root.programId
                    presented: root.homeWorkspace && !root.oskBlocked && root.screenName === "program"
                    format24:root.timePrefs.format24
                    availableHeight:root.keyboardAvailableHeight
                    keyboardController:keyboard
                    onCloseRequested: Qt.callLater(root.closeProgram, root.returnScreen)
                    onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { if(!root.oskBlocked)keyboard.request(field,purpose,enterLabel,terminalTarget) }
                    onKeyboardHideRequested: keyboard.hide()
                }
            }
        }
        StatusBar {
            id: statusBar
            settings: root.settings; renderScale: root.rasterScale; theme: shellTheme
            live: root.live
            timePrefs: root.timePrefs
            notificationCount: root.notificationModel && root.notificationModel.items ? root.notificationModel.items.length : 0
            timerSeconds: root.programModel && root.programModel.timerRunning === true ? root.programModel.remaining : 0
            hintVisible: !clipboardWarning.visible
            visible: !root.layered || root.homeWorkspace
            enabled: !root.switcherOpen && !(root.settingsModel && root.settingsModel.menuOpen)
            volume: root.settingsModel ? root.settingsModel.volume : (root.live.volume === undefined ? -1 : root.live.volume)
            muted: root.settingsModel ? root.settingsModel.muted : false
            icons: root.settingsModel ? root.settingsModel.icons : ({volume:true,bluetooth:true,wifi:true,percent:true})
            onShadeRequested: {
                if (root.settingsModel && root.settingsModel.dialog.source) return
                dock.dismissMenu()
                root.shadeOpen=true
            }
        }
        // A non-interactive warning within the status strip, not navigation.
        Rectangle {
            id: clipboardWarning
            objectName: "shellClipboardWarning"
            readonly property var vaultModel: root.programModel && root.programModel.vault !== undefined ? root.programModel.vault : null
            readonly property string warningText: vaultModel ? vaultModel.clipboardWarning : ""
            visible: root.homeWorkspace && !root.vaultSectionOpen && warningText !== ""
            enabled: false
            x: 8; y: 1; width: 312; height: shellTheme.statusHeight - 2
            z: 12; radius: 5
            color: shellTheme.colorFor("overlay")
            border.color: shellTheme.colorFor("criticalFill")
            Text {
                anchors.fill: parent; anchors.margins: 4
                font.family: root.settings.font; font.pixelSize: 14; font.weight: Font.DemiBold
                fontSizeMode: Text.HorizontalFit; minimumPixelSize: 10
                verticalAlignment: Text.AlignVCenter; horizontalAlignment: Text.AlignHCenter
                color: shellTheme.colorFor("criticalFill"); textFormat: Text.PlainText
                text: "Пароль у буфері — вставте щось інше"
                Accessible.name: parent.warningText
            }
        }
        Dock {
            id: dock
            objectName: "shellDock"
            enabled: !appsPanel.textMenuOpen && !root.dockOverlayOpen && !root.switcherOpen && !(root.settingsModel && root.settingsModel.menuOpen)
            settings: root.settings
            iconSources: root.iconSources
            model: root.displayDockModel
            appMenus: root.displayAppMenus
            requesting: root.requesting
            requestKind: root.requestKind
            theme: shellTheme
            renderScale: root.rasterScale
            height: root.screenName==="apps" && keyboard.opened ? root.keyboardAvailableHeight : 1024
            visible: root.screenName !== "settings" && root.screenName !== "program"
            pageName: root.screenName === "home" || root.screenName === "apps" ? root.screenName : ""
            onPageRequested: function(name) { appsPanel.finishSearch(); root.screenName = name }
            onLaunchRequested: function(appId) {
                appsPanel.finishSearch()
                if (appId === "sklo-settings") root.showSettings()
                else if (root.programTiles.some(row => row.app_id === appId)) root.showProgram(appId)
                else root.launchRequested(appId)
            }
            onFocusRequested: function(appId) {
                appsPanel.finishSearch()
                root.focusRequested(appId)
            }
            onFocusWindowRequested: function(appId, conId) { root.focusWindowRequested(appId, conId) }
            onQuitRequested: function(appId) { root.quitRequested(appId) }
            onForceRequested: function(appId) { root.forceRequested(appId) }
            onPinRequested: function(appId) { root.pinRequested(appId) }
            onForgetRecentRequested: function(appId) { root.forgetRecentRequested(appId) }
            appManager: root.appManager
            onManageRequested: function(appId) {root.manageApp(appId)}
            onTileMenuOpening: appsPanel.finishSearch()
            onToggleRequested: root.screenName = root.screenName === "home" ? "apps" : "home"
        }
        Loader {
            id: dockOverlayLoader
            z: 11
            active: !root.layered && root.homeWorkspace && root.dockOverlayOpen
            onLoaded: item.forceActiveFocus()
            sourceComponent: DockOverlay { host: root; theme: shellTheme; renderScale: root.rasterScale }
        }
        Loader {
            id: shadeLoader
            active: !root.layered && root.shadeOpen && !root.switcherOpen
            enabled: !powerMenuLoader.active
            onLoaded: root.restoreFocus()
            onActiveChanged: if (!active) Qt.callLater(root.restoreFocus)
            sourceComponent: Component {
                QuickShade {
                    theme: shellTheme; typeface: root.settings.font; controller: root.settingsModel
                    notifications: root.notificationModel
                    screenshotAvailable: !!root.screenshotModel && !root.vaultSectionOpen
                    screenshotBusy: !!root.screenshotModel && root.screenshotModel.busy
                    onScreenshotRequested: root.screenshotFromShade()
                    switcherAvailable: !!root.switcherModel
                    onSwitcherRequested: root.switcherModel.toggle()
                    onSettingsRequested: root.openSettingsFromShade()
                    onCloseRequested: root.shadeOpen = false
                }
            }
        }
        Loader {
            id: switcherLoader
            z: 1
            active: !root.layered && root.switcherOpen && !(root.settingsModel && root.settingsModel.menuOpen)
            onLoaded: root.restoreFocus()
            onActiveChanged: if (!active) Qt.callLater(root.restoreFocus)
            sourceComponent: Component {
                AppSwitcher {
                    theme: shellTheme; typeface: root.settings.font
                    controller: root.switcherModel; renderScale: root.rasterScale
                    concealed: root.vaultSectionOpen
                    iconSources: root.iconSources
                }
            }
        }
        Loader {
            id: powerMenuLoader
            z: 1
            active: !root.layered && !!root.settingsModel && root.settingsModel.menuOpen
            onLoaded: root.restoreFocus()
            onActiveChanged: if (!active) Qt.callLater(root.restoreFocus)
            sourceComponent: Component {
                PowerMenu { theme: shellTheme; typeface: root.settings.font; controller: root.settingsModel; concealed: root.vaultSectionOpen }
            }
        }
        Loader {
            x: 48; y: shellTheme.statusHeight + 8; width: 672
            height: root.notificationModel && root.notificationModel.banner.localActions === true ? 204 : 144
            z: 2
            active: !root.layered && root.bannerWanted
            sourceComponent: Component {
                NotificationCard {
                    banner: true; theme: shellTheme; typeface: root.settings.font
                    controller: root.notificationModel
                    record: root.notificationModel ? root.notificationModel.banner : ({})
                }
            }
        }
        Loader {
            objectName: "volumePopup"
            enabled: false
            anchors.right: parent.right
            anchors.rightMargin: 12
            y: shellTheme.statusHeight + 8
            width: 82; height: 228
            active: !root.layered && !root.alarmWanted && !root.switcherOpen && !!root.settingsModel && root.settingsModel.popup
            visible: active
            onLoaded: item.level = Qt.binding(() => root.settingsModel ? root.settingsModel.volume : -1)
            sourceComponent: Component {
                VolumePopup {
                    theme: shellTheme; typeface: root.settings.font
                    renderScale: root.rasterScale
                    level: root.settingsModel ? root.settingsModel.popupStartVolume : -1
                    muted: !!root.settingsModel && root.settingsModel.audioEnabled && root.settingsModel.muted
                }
            }
        }
    }
}
