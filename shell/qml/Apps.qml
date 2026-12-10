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
    readonly property real cellWidth: (width-2*theme.screenMargin)/5
    Rectangle {
        id: searchField
        objectName: "searchField"
        x: panel.theme.screenMargin; y: 56; width: panel.width-2*x; height: 36
        opacity: panel.opened ? 1 : 0
        visible: opacity > 0
        // Only the search field fades. The tile grid appears immediately.
        Behavior on opacity {
            enabled: panel.animate
            NumberAnimation { duration: 100; easing.type: Easing.OutQuad }
        }
        radius: 18; color: panel.theme.searchFill; border.width: 1; border.color: panel.theme.searchLine
        SvgArt { x: 12; y: 9; width: 18; height: 18; artwork: "search-glyph"; renderScale: panel.renderScale; theme: panel.theme }
        SvgLabel { anchorX: 40; baselineY: 24; maxWidth: searchField.width - anchorX - 16; metric: panel.theme.typeScale.body; centered: false; color: panel.theme.colorFor("search"); typeface: panel.settings.font; text: panel.settings.search; visible: !searchInput.text && !searchInput.activeFocus }
        TextInput {
            id: searchInput; property string keyboardPurpose: "search"; property string keyboardEnter: "Шукати"
            objectName: "appsSearch"
            anchors.fill: parent; leftPadding: 40; rightPadding: 16
            font.family: panel.settings.font; font.pixelSize: panel.theme.typeScale.body.size
            color: panel.theme.colorFor("primary"); verticalAlignment: TextInput.AlignVCenter
            maximumLength: 120; clip: true; activeFocusOnTab: false; selectByMouse: true
            onAccepted: panel.finishSearch()
            TextHold {
                id: searchHold
                field: searchInput; host: panel.menuHost; theme: panel.theme; typeface: panel.settings.font
                onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.keyboardRequested(field,purpose,enterLabel,terminalTarget) }
            }
        }
    }
    Flickable {
        id: appScroll
        x:0;y:120;width:panel.width;height:Math.max(112,Math.min(738,panel.availableHeight-120))
        contentWidth:width;contentHeight:Math.max(height,Math.ceil(panel.filteredTiles.length/5)*130)
        clip:true;boundsBehavior:Flickable.StopAtBounds
        interactive:contentHeight>height
        Repeater {
        model: panel.filteredTiles
        Item {
            id: entry
            required property int index
            required property var modelData
            x: panel.theme.screenMargin + (index%5)*panel.cellWidth
            y: Math.floor(index/5)*130
            width: panel.cellWidth; height: 112
            visible: panel.opened
            AppTile {
                objectName: "appTile"
                x: (entry.width-76)/2; y: 0; tileSize: 76; corner: tileSize*panel.theme.iconCornerFraction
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
                anchorX: entry.width/2; baselineY: 100; metric: panel.theme.typeScale.caption1; centered: true
                maxWidth: entry.width - 4
                color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: entry.modelData.name
            }
        }
    }
    }
    SvgArt { x: 379; y: Math.min(858,panel.availableHeight-24); width: 10; height: 10; visible: panel.opened; artwork: "page-indicator"; renderScale: panel.renderScale; theme: panel.theme }
}
