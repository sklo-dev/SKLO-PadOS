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
    Theme { id: shellTheme; day: root.live.tone === "day"; asyncAssets: root.asyncAssets; sceneRoot: scene }
    // Test/standalone QML callers may omit dockModel; production supplies
    // the Python model, not an independently computed running order.
    property var dockModel: ({items: settings.dock.apps, pinnedCount: settings.dock.apps.length, hasExtra: false})
    readonly property var dockReplacements: [
        {externalId: "pcmanfm-qt", builtinId: "sklo-files", enabled: settings.files_in_dock === true},
        {externalId: "qterminal", builtinId: "sklo-terminal", enabled: settings.terminal_in_dock === true}
    ]
    // Replace pinned tiles only in the displayed model. Keep the original stored pins.
    readonly property var displayDockModel: {
        const base = root.dockModel
        if (!base || !root.programModel || !root.dockReplacements.some(row => row.enabled)) return base
        const backups = []
        const items = base.items.map((app, index) => {
            if (index >= base.pinnedCount) return app
            const replacement = root.dockReplacements.find(row => row.enabled && row.externalId === app.app_id)
            if (!replacement || base.items.slice(0,base.pinnedCount).some(row => row.app_id === replacement.builtinId)) return app
            const tile = root.programTiles.find(t => t.app_id === replacement.builtinId)
            if (!tile) return app
            if (app.running === true || !!app.state) backups.push(Object.assign({}, app, {
                menu: (app.menu || []).filter(row => row.action !== "pin" && row.action !== "open")
            }))
            return Object.assign({}, tile, {running: false, state: "", pinTarget: app.app_id,
                menu: [{action: "open", label: "Відкрити", enabled: true, conId: ""},
                       {action: "pin", label: "Прибрати з Dock", enabled: true, conId: ""}]})
        })
        items.splice(base.pinnedCount, 0, ...backups)
        const limited = items.slice(0, 5)
        return {items: limited, pinnedCount: base.pinnedCount, hasExtra: limited.length > base.pinnedCount}
    }
    property string screenName: "home"
    property string returnScreen: "home"
    property string presentedScreen: ""
    property bool animateDesktop: false
    onScreenNameChanged: presentScreen()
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
        for (const item of root.displayDockModel.items.slice(0, root.displayDockModel.pinnedCount))
            if (item.pinTarget) result[item.app_id] = item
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
    readonly property bool oskBlocked: switcherOpen || shadeOpen || (!!settingsModel && settingsModel.menuOpen)
    onOskBlockedChanged: {
        if (oskBlocked && (screenName === "program" || screenName === "apps" || screenName === "settings")) {
            Qt.inputMethod.commit()
            Qt.inputMethod.hide()
            if (screenName === "apps") appsPanel.clearSearchFocus()
            if (!shadeOpen) hideKeyboardRequested(layered)
        }
    }
    readonly property bool bannerWanted: !!notificationModel && !!notificationModel.banner.id &&
                                          !shadeOpen && !switcherOpen && !(settingsModel && settingsModel.menuOpen)
    property bool layered: false
    property bool homeWorkspace: true
    onHomeWorkspaceChanged: {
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
    signal hideKeyboardRequested(bool anyWorkspace)
    signal showKeyboardRequested()
    signal backHomeRequested()
    property string requesting: ""
    property string requestKind: ""
    property alias dockMenuApp: dock.menuAppId
    property bool homeKeyPressed: false
    focus: true
    function restoreFocus() {
        if (layered && (shadeOpen || switcherOpen || (settingsModel && settingsModel.menuOpen))) return
        if (powerMenuLoader.item) powerMenuLoader.item.forceActiveFocus()
        else if (switcherLoader.item) switcherLoader.item.forceActiveFocus()
        else if (shadeLoader.item) shadeLoader.item.forceActiveFocus()
        else if (settingsLoader.item) settingsLoader.item.restoreFocus()
        else if (programLoader.item) programLoader.item.restoreFocus()
        else root.forceActiveFocus()
    }
    function back() {
        if (settingsModel && settingsModel.menuOpen) settingsModel.closeMenu()
        else if (switcherOpen) switcherModel.close()
        else if (shadeOpen) shadeOpen = false
        else if (dock.menuAppId !== "") dock.dismissMenu()
        else if (screenName === "apps" && appsPanel.textMenuOpen) appsPanel.dismissTextMenu()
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
        if (!homeWorkspace && !oskBlocked) return
        // Queue the workspace move before overlay dismissal can restore its previous workspace.
        if (oskBlocked) backHomeRequested()
        if (settingsModel && settingsModel.menuOpen) settingsModel.closeMenuForHome()
        if (screenName !== "home" || shadeOpen || switcherOpen || dock.menuAppId !== "") goHome()
    }
    function goHome() {
        homeArrived(false)
    }
    function homeArrived(returning) {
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
    function openProgram(appId, fromManagement) {
        const fromDock = screenName === "home" && displayDockModel.items.some(row => row.app_id === appId)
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
        if (programCloseTarget !== "") {
            if (target === "home") programCloseTarget = target
            return
        }
        Qt.inputMethod.commit()
        programCloseTarget = target
        if (programModel.prepareClose()) finishProgramClose(true)
    }
    function cancelProgramClose() {
        programCloseTarget = ""
        programModel.cancelClose()
    }
    function finishProgramClose(success) {
        if (programCloseTarget === "") return
        const target = programCloseTarget
        programCloseTarget = ""
        if (success) releaseProgram(target)
        programCloseFinished(success)
    }
    function releaseProgram(target) {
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
        scale: root.designScale
        transformOrigin: Item.TopLeft
        Background { settings: root.settings; renderScale: root.rasterScale; theme: shellTheme }
        Home {
            settings: root.settings
            theme: shellTheme
            live: root.live
            visible: root.screenName === "home"
        }
        Apps {
            id: appsPanel
            menuHost: scene
            settings: root.visibleAppsSettings
            iconSources: root.iconSources
            programTiles: root.programTiles
            theme: shellTheme
            renderScale: root.rasterScale
            opened: root.presentedScreen === "apps"
            animate: root.animateDesktop
            visible: !settingsLoader.active && !programLoader.active && (opened || searchOpacity > 0)
            enabled: opened && !root.shadeOpen && !root.switcherOpen && !(root.settingsModel && root.settingsModel.menuOpen)
            onLaunchRequested: function(appId) { root.launchRequested(appId) }
            onSettingsRequested: root.showSettings()
            onProgramRequested: function(appId) { root.showProgram(appId) }
            onMenuRequested: function(appId, x, y) { dock.openAppMenu(appId, x, y) }
            onKeyboardRequested: if (!root.oskBlocked) root.showKeyboardRequested()
            onKeyboardHideRequested: {
                Qt.inputMethod.commit()
                Qt.inputMethod.hide()
                root.hideKeyboardRequested(false)
            }
        }
        Loader {
            id: settingsLoader
            objectName: "settingsLoader"
            active: root.screenName === "settings"
            enabled: !root.shadeOpen && !root.switcherOpen && !(root.settingsModel && root.settingsModel.menuOpen)
            sourceComponent: Component {
                SettingsPanel {
                    settings: root.settings; theme: shellTheme
                    controller: root.settingsModel
                    initialPage: root.settingsPage
                    initialApp: root.managedAppId
                    manager: root.appManager
                    iconSources:root.iconSources
                    renderScale:root.rasterScale
                    onOpenApp: function(appId) {root.openManagedApp(appId)}
                    onKeyboardRequested: if (!root.oskBlocked) root.showKeyboardRequested()
                    onKeyboardHideRequested: root.hideKeyboardRequested(false)
                    onCloseRequested: {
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
            enabled: visible && !root.oskBlocked
            sourceComponent: Component {
                ProgramPanel {
                    settings: root.settings; theme: shellTheme
                    controller: root.programModel; appId: root.programId
                    availableHeight: Math.min(1024, root.height / Math.max(0.01, root.designScale))
                    onCloseRequested: Qt.callLater(root.closeProgram, root.returnScreen)
                    onKeyboardRequested: if (!root.oskBlocked) root.showKeyboardRequested()
                    onKeyboardHideRequested: root.hideKeyboardRequested(false)
                }
            }
        }
        StatusBar {
            id: statusBar
            settings: root.settings; renderScale: root.rasterScale; theme: shellTheme
            live: root.live
            timePrefs: root.timePrefs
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
        Dock {
            id: dock
            objectName: "shellDock"
            enabled: !appsPanel.textMenuOpen && !root.switcherOpen && !(root.settingsModel && root.settingsModel.menuOpen)
            settings: root.settings
            iconSources: root.iconSources
            model: root.displayDockModel
            appMenus: root.displayAppMenus
            requesting: root.requesting
            requestKind: root.requestKind
            theme: shellTheme
            renderScale: root.rasterScale
            visible: root.screenName !== "settings" && root.screenName !== "program"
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
            appManager: root.appManager
            onManageRequested: function(appId) {root.manageApp(appId)}
            onTileMenuOpening: appsPanel.finishSearch()
            onToggleRequested: root.screenName = root.screenName === "home" ? "apps" : "home"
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
                PowerMenu { theme: shellTheme; typeface: root.settings.font; controller: root.settingsModel }
            }
        }
        Loader {
            x: 48; y: shellTheme.statusHeight + 8; width: 672; height: 144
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
            active: !root.layered && !root.switcherOpen && !!root.settingsModel && root.settingsModel.popup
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
