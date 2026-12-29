// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    objectName: "appsPanel"
    width: 768; height: 1024
    required property var settings
    property var iconSources: ({})
    property var programTiles: []
    required property var theme
    required property Item menuHost
    required property real renderScale
    property real availableHeight:1024
    property bool opened: false
    property bool animate: false
    readonly property alias searchOpacity: searchField.opacity
    readonly property Item searchInput: searchField.field
    signal launchRequested(string appId)
    signal settingsRequested()
    signal programRequested(string appId)
    signal menuRequested(string appId, real x, real y)
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    readonly property bool textMenuOpen: searchHold.opened
    function dismissTextMenu() { searchHold.dismiss() }
    function clearSearchFocus() { dismissTextMenu(); searchInput.focus = false }
    function finishSearch() {
        if (searchInput.activeFocus) {
            keyboardHideRequested()
            clearSearchFocus()
        }
    }
    onOpenedChanged: if (!opened) { clearSearchFocus(); searchInput.text = ""; if(appScroll)appScroll.contentY=0 }
    // Legacy fixture/config entry is replaced, not executed. The built-in
    // tile exists even when no external commands are installed.
    readonly property var appTiles: settings.apps.filter(a =>
        a.name.trim().toLowerCase() !== "налаштування" && a.app_id !== "sklo-settings" &&
        a.app_id !== "design-Налаштування" &&
        !panel.programTiles.some(tile => tile.app_id === a.app_id)).concat([
            {name: "Налаштування", color: "#56636D", icon: "gear", app_id: "sklo-settings"}
        ]).concat(panel.programTiles)
    readonly property var filteredTiles: appTiles.filter(a => a.name.toLowerCase().includes(searchInput.text.toLowerCase()))
    readonly property int columns: 4
    readonly property real columnGap: theme.spaceLg
    readonly property real cellWidth: (width-2*theme.screenMargin-(columns-1)*columnGap)/columns
    readonly property real cellHeight: 110
    readonly property real rowPitch: cellHeight+28
    readonly property real gridTop: 128
    UiSearchField {
        id: searchField
        objectName: "searchField"
        theme: panel.theme
        placeholder: panel.settings.search
        x: panel.theme.screenMargin; y: 52; width: panel.width-2*x; height: 48
        opacity: panel.opened ? 1 : 0
        visible: opacity > 0
        // Only the search field fades. The tile grid appears immediately.
        Behavior on opacity {
            enabled: panel.animate
            NumberAnimation { duration: 100; easing.type: Easing.OutQuad }
        }
        onAccepted: panel.finishSearch()
        Component.onCompleted: {
            field.objectName = "appsSearch"
            field.maximumLength = 120
            field.activeFocusOnTab = false
        }
        TextHold {
            id: searchHold
            field: searchField.field; host: panel.menuHost; theme: panel.theme; typeface: panel.theme.fontFamily
            onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.keyboardRequested(field,purpose,enterLabel,terminalTarget) }
        }
    }
    Text {
        objectName: "appsEmpty"
        x: panel.theme.screenMargin; y: panel.gridTop; width: panel.width-2*x; height: appScroll.height
        visible: panel.opened && panel.filteredTiles.length === 0
        text: "Програм за запитом «" + searchField.text + "» не знайдено"
        textFormat: Text.PlainText; wrapMode: Text.Wrap
        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        color: panel.theme.inkMuted
        font.family: panel.theme.fontFamily; font.pixelSize: panel.theme.fontBody
    }
    Flickable {
        id: appScroll
        objectName: "appsScroll"
        x: 0; y: panel.gridTop; width: panel.width
        height: Math.max(panel.cellHeight, Math.min(886-panel.gridTop, panel.availableHeight-panel.gridTop))
        contentWidth: width
        contentHeight: Math.max(height, Math.ceil(panel.filteredTiles.length/panel.columns)*panel.rowPitch)
        clip: true; boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight>height
        Repeater {
            model: panel.filteredTiles
            Item {
                id: entry
                required property int index
                required property var modelData
                x: panel.theme.screenMargin + (index%panel.columns)*(panel.cellWidth+panel.columnGap)
                y: Math.floor(index/panel.columns)*panel.rowPitch
                width: panel.cellWidth; height: panel.cellHeight
                visible: panel.opened
                Rectangle {
                    anchors.fill: parent
                    radius: panel.theme.radiusPanel
                    color: panel.theme.surfaceAlt
                    visible: appTile.pressed
                }
                AppTile {
                    id: appTile
                    objectName: "appTile"
                    x: (entry.width-tileSize)/2; y: 8; tileSize: 66; corner: tileSize*0.25
                    framed: true
                    tileKind: "app"; tileData: entry.modelData; renderScale: panel.renderScale
                    externalSource: panel.iconSources["app:" + entry.modelData.app_id] || ""
                    asyncAssets: panel.theme.asyncAssets
                    clickable: true
                    holdEnabled: true
                    onHeld: {
                        panel.finishSearch()
                        const point=entry.mapToItem(panel,entry.width/2,0)
                        panel.menuRequested(entry.modelData.app_id,point.x,point.y)
                    }
                    onActivated: {
                        panel.finishSearch()
                        if (entry.modelData.app_id === "sklo-settings") panel.settingsRequested()
                        else if (panel.programTiles.some(t => t.app_id === entry.modelData.app_id))
                            panel.programRequested(entry.modelData.app_id)
                        else panel.launchRequested(entry.modelData.app_id)
                    }
                }
                SvgLabel {
                    objectName: "appLabel"
                    anchorX: entry.width/2; baselineY: 97; centered: true
                    metric: ({size:14, line:18, tracking:0, weight:500})
                    maxWidth: entry.width - 4
                    color: panel.theme.ink; typeface: panel.theme.fontFamily; text: entry.modelData.name
                }
            }
        }
    }
}
