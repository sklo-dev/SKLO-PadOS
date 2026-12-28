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
    // Відкрита на цьому екрані програма (локальна) та сторінка Домівка/Програми.
    property string currentAppId: ""
    property string pageName: ""
    signal pageRequested(string name)
    // Геометрія прототипу: значки 56, проміжок 12, бічні поля 14, риска 1.
    // fitScale лише страхує від переповнення вузького екрана.
    readonly property real fitScale: Math.min(1, (width-32)/(28+56*(appCount+1)+12*appCount+
        (appCount>0?13:0)+(hasExtra?13:0)))
    readonly property real iconSize: 56*fitScale
    readonly property real iconRadius: iconSize * 0.25
    readonly property real gap: 12*fitScale
    readonly property real sidePad: 14*fitScale
    readonly property real pitch: iconSize + gap
    // Над панеллю перемикання є ряд кнопок закриття: вони не накривають значки.
    readonly property real topPad: overlay ? theme.touchTarget : 10*fitScale
    readonly property real panelHeight: topPad + iconSize + 20*fitScale
    readonly property real panelY: height - theme.gestureInset - panelHeight
    readonly property real iconY: panelY + topPad
    readonly property real dividerGap: 13*fitScale
    readonly property real dockWidth: 2*sidePad + iconSize*(appCount+1) + gap*appCount +
        (appCount>0?dividerGap:0) + (hasExtra?dividerGap:0)
    readonly property real dockX: (width-dockWidth)/2
    function tileX(index) {
        return dockX + sidePad + pitch*index + (index>0 ? dividerGap : 0) +
            (hasExtra && index > pinnedCount ? dividerGap : 0)
    }

    // Крапки Домівка/Програми. Оголошені перед плитками: значки Dock мають перевагу.
    Repeater {
        model: !panel.overlay && panel.pageName !== "" && panel.menuAppId === "" ?
            [{page:"home",label:"Домівка"},{page:"apps",label:"Усі програми"}] : []
        Item {
            required property int index
            required property var modelData
            readonly property bool current: panel.pageName === modelData.page
            objectName: "dockPage-" + modelData.page
            x: panel.width/2 - panel.theme.touchTarget + index*panel.theme.touchTarget
            y: panel.panelY - 32
            width: panel.theme.touchTarget; height: panel.theme.touchTarget
            activeFocusOnTab: true
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.horizontalCenterOffset: parent.index === 0 ? 14 : -14
                y: 16
                width: parent.current ? 20 : 7; height: 7; radius: 3.5
                color: parent.current ? panel.theme.accent : panel.theme.borderStrong
            }
            TapHandler {
                gesturePolicy: TapHandler.ReleaseWithinBounds
                onTapped: panel.pageRequested(parent.modelData.page)
            }
            Keys.onReturnPressed: panel.pageRequested(modelData.page)
            Accessible.role: Accessible.Button
            Accessible.name: modelData.label
        }
    }
    Rectangle {
        objectName: "compactDockPanel"
        x: panel.dockX; y: panel.panelY; width: panel.dockWidth; height: panel.panelHeight
        radius: 24; antialiasing: true
        color: panel.theme.dockBg
        border.color: panel.overlay ? panel.theme.borderStrong : panel.theme.border
        border.width: 1
        // The unused panel space must not dismiss the overlay or hit the window beneath it.
        MouseArea { anchors.fill: parent; enabled: panel.overlay }
    }
    Rectangle {
        objectName: "dockMenuOutline"
        visible: panel.pageName === "apps"
        x: panel.tileX(0)-3; y: panel.iconY-3; width: panel.iconSize+6; height: width
        radius: panel.iconRadius+3; color: "transparent"
        border.width: 2; border.color: panel.theme.accent
    }
    AppTile { objectName: "dockMenuTile"; x: panel.tileX(0); y: panel.iconY; tileSize: panel.iconSize; corner: panel.iconRadius; framed: true; tileKind: "dock"; tileData: panel.settings.dock.menu; renderScale: panel.renderScale }
    Rectangle {
        objectName: "dockMenuDivider"
        visible: panel.appCount > 0
        x: panel.tileX(0) + panel.iconSize + panel.gap; y: panel.iconY + 8*panel.fitScale
        width: 1; height: 40*panel.fitScale; color: panel.theme.border
    }
    Repeater {
        model: panel.model.items
        AppTile {
            id: appTile
            required property int index
            required property var modelData
            objectName: "dockAppTile"
            x: panel.tileX(index + 1); y: panel.iconY; tileSize: panel.iconSize; corner: panel.iconRadius
            framed: true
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
            readonly property bool current: panel.currentAppId === modelData.app_id
            readonly property bool closable: (modelData.menu || []).some(row => row.action === "close" && row.enabled)
            property bool delayedOpen: false
            onWaitingOpenChanged: if (!waitingOpen) delayedOpen = false
            Timer {
                interval: 1000
                running: waitingOpen
                onTriggered: delayedOpen = waitingOpen
            }
            Rectangle {
                objectName: "currentOutline"
                visible: appTile.current
                x: -3; y: -3; width: appTile.width+6; height: width
                radius: panel.iconRadius+3; color: "transparent"
                border.width: 2; border.color: panel.theme.accent
            }
            Loader {
                objectName: "tileWait"
                x: panel.iconSize-22*panel.fitScale; y: 0; width: 22*panel.fitScale; height: width
                active: waitState === "closing" || waitState === "forcing" ||
                    delayedOpen || (panel.requesting === modelData.app_id && panel.requestKind === "close")
                sourceComponent: WaitIndicator { theme: panel.theme }
            }
            Rectangle {
                objectName: "runningDot"
                x: (parent.width-width)/2; y: panel.iconSize+6*panel.fitScale
                width: (appTile.current ? 16 : 6)*panel.fitScale; height: 6*panel.fitScale; radius: height/2
                color: panel.theme.accent
                visible: modelData.running === true
            }
            // Кнопка закриття — та сама дія «Завершити», що й у меню утримання.
            Item {
                objectName: "dockCloseBadge"
                visible: panel.overlay && appTile.closable
                x: appTile.width - 32*panel.fitScale; y: -panel.theme.touchTarget
                width: panel.theme.touchTarget; height: panel.theme.touchTarget
                Rectangle {
                    x: 14; y: 14; width: 28; height: 28; radius: 14
                    color: closeTap.pressed ? panel.theme.dangerSoft : panel.theme.surfaceRaised
                    border.width: 1; border.color: panel.theme.borderStrong
                    UiGlyph { anchors.centerIn: parent; width: 16; name: "close"; stroke: 3; ink: panel.theme.danger }
                }
                TapHandler {
                    id: closeTap
                    gesturePolicy: TapHandler.ReleaseWithinBounds
                    onTapped: panel.quitRequested(appTile.modelData.app_id)
                }
                Accessible.role: Accessible.Button
                Accessible.name: "Закрити " + appTile.modelData.name
            }
        }
    }
    Rectangle {
        objectName: "dockDivider"
        visible: panel.hasExtra
        x: panel.tileX(panel.pinnedCount + 1) - panel.dividerGap; y: panel.iconY + 8*panel.fitScale
        width: 1; height: 40*panel.fitScale; color: panel.theme.borderStrong
    }
    Item {
        objectName: "dockToggle"
        x: panel.tileX(0) - 4*panel.fitScale; y: panel.iconY - 4*panel.fitScale
        width: 64*panel.fitScale; height: 72*panel.fitScale
        activeFocusOnTab: true
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: panel.toggleRequested() }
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
