// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 768
    height: 1024
    required property var settings
    property var iconSources: ({})
    required property var theme
    required property real renderScale
    required property var model
    signal toggleRequested()
    signal launchRequested(string appId)
    signal focusRequested(string appId)
    signal focusWindowRequested(string appId, string conId)
    signal quitRequested(string appId)
    signal forceRequested(string appId)
    signal pinRequested(string appId)
    signal forgetRecentRequested(string appId)
    property var appManager:null
    property bool overlay: false
    signal outsideOverlayTapped(real x, real y)
    signal manageRequested(string appId)
    function managementRows(item) {
        const rows=item && item.menu ? item.menu : []
        if (!item || !appManager || !appManager.contains(item.app_id)) return rows
        return rows.concat([{action:"manageDelete",label:"Видалити…",enabled:true,conId:""}])
    }
    signal tileMenuOpening()
    property string requesting: ""
    property string requestKind: ""
    property string menuAppId: ""
    property var appMenus: ({})
    property bool appMenuMode: false
    property real appAnchorX: 384
    property real appBottomLimit: 700
    function openAppMenu(appId, x, y) {
        if (!appMenus[appId]) return
        appMenuMode = true
        appAnchorX = x
        appBottomLimit = Math.min(panel.panelY - 10, Math.max(330, y + 310))
        menuAppId = appId
    }
    readonly property int menuIndex: model.items.findIndex(item => item.app_id === menuAppId)
    readonly property var menuItem: appMenuMode ? (appMenus[menuAppId] || null) : menuIndex >= 0 ? model.items[menuIndex] : null
    function dismissMenu() {
        menuAppId = ""
        appMenuMode = false
        panel.forceActiveFocus()
    }
    onMenuIndexChanged: if (!appMenuMode && menuIndex < 0 && menuAppId !== "") dismissMenu()
    onVisibleChanged: if (!visible && menuAppId !== "") dismissMenu()
    readonly property int appCount: model.items.length
    readonly property int pinnedCount: model.pinnedCount
    readonly property bool hasExtra: model.hasExtra
    // Keep the original geometry through five apps; fit nine tiles (including the catalog) at maximum occupancy.
    readonly property real fitScale: Math.min(1, (width-32)/(105.6+89.6*appCount+(hasExtra?6.4:0)))
    readonly property real iconSize: 73.6*fitScale
    readonly property real iconRadius: iconSize * theme.iconCornerFraction
    readonly property real field: 16*fitScale
    readonly property real pitch: iconSize + field
    readonly property real panelHeight: iconSize + 2*field
    readonly property real panelY: height - theme.gestureInset - panelHeight
    readonly property real dividerGap: hasExtra ? 6.4*fitScale : 0
    readonly property real dockWidth: panelHeight + pitch*appCount + dividerGap
    readonly property real dockX: (width-dockWidth)/2
    function tileX(index) { return dockX + field + pitch*index + (hasExtra && index > pinnedCount ? dividerGap : 0) }

    Rectangle {
        objectName: "compactDockPanel"
        x: panel.dockX; y: panel.panelY; width: panel.dockWidth; height: panel.panelHeight
        radius: panel.iconRadius + panel.field; antialiasing: true
        color: panel.theme.dockFill
        border.color: panel.theme.dockLine
        border.width: 1.6
        // The unused panel space must not dismiss the overlay or hit the window beneath it.
        MouseArea { anchors.fill: parent; enabled: panel.overlay }
    }
    AppTile { objectName: "dockMenuTile"; x: panel.tileX(0); y: panel.panelY+panel.field; tileSize: panel.iconSize; corner: panel.iconRadius; tileKind: "dock"; tileData: panel.settings.dock.menu; renderScale: panel.renderScale }
    Repeater {
        model: panel.model.items
        AppTile {
            required property int index
            required property var modelData
            objectName: "dockAppTile"
            x: panel.tileX(index + 1); y: panel.panelY+panel.field; tileSize: panel.iconSize; corner: panel.iconRadius
            tileKind: "dock"; tileData: modelData; renderScale: panel.renderScale
            externalSource: panel.iconSources["app:" + modelData.app_id] || ""
            asyncAssets: panel.theme.asyncAssets
            clickable: true
            holdEnabled: true
            onHeld: {
                panel.tileMenuOpening()
                panel.appMenuMode = false
                panel.menuAppId = modelData.app_id
            }
            onActivated: {
                if (index < panel.pinnedCount || modelData.running !== true)
                    panel.launchRequested(modelData.app_id)
                else panel.focusRequested(modelData.app_id)
            }
            readonly property string waitState: modelData.state || ""
            readonly property bool waitingOpen: waitState === "opening" ||
                (panel.requesting === modelData.app_id && panel.requestKind === "open")
            property bool delayedOpen: false
            onWaitingOpenChanged: if (!waitingOpen) delayedOpen = false
            Timer {
                interval: 1000
                running: waitingOpen
                onTriggered: delayedOpen = waitingOpen
            }
            Loader {
                objectName: "tileWait"
                x: 43.2*panel.fitScale; y: 1.6*panel.fitScale; width: 28.8*panel.fitScale; height: width
                active: waitState === "closing" || waitState === "forcing" ||
                    delayedOpen || (panel.requesting === modelData.app_id && panel.requestKind === "close")
                sourceComponent: WaitIndicator { theme: panel.theme }
            }
            Rectangle {
                objectName: "runningDot"
                x: (parent.width-width)/2; y: panel.iconSize+6.4*panel.fitScale; width: 6.4*panel.fitScale; height: width; radius: width/2
                color: panel.theme.colorFor("accent")
                visible: modelData.running === true
            }
        }
    }
    SvgArt { x: panel.tileX(panel.pinnedCount + 1) - 16*panel.fitScale; y: panel.panelY+panel.field+8*panel.fitScale; width: 8*panel.fitScale; height: 57.6*panel.fitScale; artwork: "dock-divider"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.hasExtra }
    Item {
        objectName: "dockToggle"
        x: panel.tileX(0) - 4.8*panel.fitScale; y: panel.panelY+8*panel.fitScale; width: 83.2*panel.fitScale; height: 89.6*panel.fitScale
        activeFocusOnTab: true
        TapHandler { onTapped: panel.toggleRequested() }
        Keys.onPressed: function(event) {
            if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
                panel.toggleRequested()
                event.accepted = true
            }
        }
        Accessible.role: Accessible.Button
        Accessible.name: panel.settings.dock.menu.name
    }
    DockContextMenu {
        objectName: "dockContextMenu"
        anchors.fill: parent
        visible: panel.menuAppId !== "" && panel.menuItem !== null
        rows: panel.managementRows(panel.menuItem)
        title: panel.menuItem ? panel.menuItem.name : ""
        anchorX: panel.appMenuMode ? panel.appAnchorX : panel.menuIndex >= 0 ? panel.tileX(panel.menuIndex + 1) + panel.iconSize/2 : 384
        bottomLimit: panel.appMenuMode ? panel.appBottomLimit : panel.panelY - 10
        theme: panel.theme
        typeface: panel.settings.font
        outsideAction: panel.overlay ? function(x,y) {
            panel.dismissMenu()
            if(x<panel.dockX || x>panel.dockX+panel.dockWidth || y<panel.panelY || y>panel.panelY+panel.panelHeight)
                panel.outsideOverlayTapped(x,y)
        } : null
        onDismissed: panel.dismissMenu()
        onChosen: function(action, conId) {
            const appId = panel.menuAppId
            const pinId = panel.menuItem && panel.menuItem.pinTarget ? panel.menuItem.pinTarget : appId
            panel.dismissMenu()
            if (action === "open") panel.launchRequested(appId)
            else if (action === "pin") panel.pinRequested(pinId)
            else if (action === "forgetRecent") panel.forgetRecentRequested(appId)
            else if (action === "focus") panel.focusWindowRequested(appId, conId)
            else if (action === "close") panel.quitRequested(appId)
            else if (action === "force") panel.forceRequested(appId)
            else if (action === "manageDelete") panel.manageRequested(appId)
        }
    }

}
