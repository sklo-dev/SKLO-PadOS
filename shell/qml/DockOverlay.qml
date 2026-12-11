// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

FocusScope {
    id: overlay
    objectName: "dockOverlay"
    width: 768; height: 1024
    required property var host
    required property var theme
    required property real renderScale
    Keys.onPressed: function(e) {
        if (e.key===Qt.Key_Back || e.key===Qt.Key_Escape) {
            overlay.host.closeDockOverlay()
            e.accepted=true
        }
    }
    Rectangle { anchors.fill: parent; color: "#33000000" }
    MouseArea {
        objectName: "dockOutside"
        anchors.fill: parent
        preventStealing: true
        propagateComposedEvents: false
        property real startX
        property real startY
        onPressed: function(m) { startX=m.x; startY=m.y }
        onReleased: function(m) {
            const dx=m.x-startX,dy=m.y-startY
            // The modal surface also covers the normal status gesture target.
            if (startY<=overlay.theme.statusHeight &&
                    ((Math.abs(dx)<20 && Math.abs(dy)<20) || (dy>=24 && dy>Math.abs(dx))))
                overlay.host.shadeOpen=true
            else overlay.host.closeDockOverlay()
        }
    }
    Dock {
        objectName: "overlayDock"
        overlay: true
        settings: overlay.host.settings
        iconSources: overlay.host.iconSources
        model: overlay.host.displayDockModel
        appMenus: overlay.host.displayAppMenus
        requesting: overlay.host.requesting
        requestKind: overlay.host.requestKind
        theme: overlay.theme
        renderScale: overlay.renderScale
        appManager: overlay.host.appManager
        onOutsideOverlayTapped: function(x,y) {
            if(y<=overlay.theme.statusHeight) overlay.host.shadeOpen=true
            else overlay.host.closeDockOverlay()
        }
        onToggleRequested: overlay.host.selectDock("apps","","")
        onLaunchRequested: function(id) { overlay.host.selectDock("launch",id,"") }
        onFocusRequested: function(id) { overlay.host.selectDock("focus",id,"") }
        onFocusWindowRequested: function(id,con) { overlay.host.selectDock("window",id,con) }
        onPinRequested: function(id) { overlay.host.pinRequested(id) }
        onForgetRecentRequested: function(id) { overlay.host.forgetRecentRequested(id) }
        onQuitRequested: function(id) { overlay.host.selectDock("close",id,"") }
        onForceRequested: function(id) { overlay.host.selectDock("force",id,"") }
        onManageRequested: function(id) { overlay.host.selectDock("manage",id,"") }
    }
}
