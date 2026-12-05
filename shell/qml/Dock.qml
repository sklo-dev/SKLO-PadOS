// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 480
    height: 640
    required property var settings
    required property var theme
    required property real renderScale
    signal toggleRequested()
    signal launchRequested(string appId)
    readonly property int appCount: settings.dock.apps.length
    readonly property real dockWidth: 70 + 56 * appCount + (appCount > 0 ? 4 : 0)
    readonly property real dockX: (480 - dockWidth) / 2
    function tileX(index) { return dockX + 12 + 56 * index + (index > 0 && index === appCount ? 4 : 0) }

    // Keep the original SVG at the full concept-04 size. For smaller
    // sets draw an equivalent rounded panel without stretching its corners.
    SvgArt { x: 63; y: 561; width: 354; height: 67; artwork: "dock-panel"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.appCount === 5 }
    Rectangle {
        objectName: "compactDockPanel"
        x: panel.dockX + .5; y: 561.5; width: panel.dockWidth - 1; height: 66
        radius: 21.5; antialiasing: true; visible: panel.appCount !== 5
        color: panel.theme.dockFill
        border.color: panel.theme.dockLine
        border.width: 1
    }
    AppTile { objectName: "dockMenuTile"; x: panel.tileX(0); y: 570; tileSize: 46; corner: 12; tileKind: "dock"; tileData: panel.settings.dock.menu; renderScale: panel.renderScale }
    Repeater {
        model: panel.settings.dock.apps
        AppTile {
            required property int index
            required property var modelData
            objectName: "dockAppTile"
            x: panel.tileX(index + 1); y: 570; tileSize: 46; corner: 12
            tileKind: "dock"; tileData: modelData; renderScale: panel.renderScale
            clickable: true
            onActivated: panel.launchRequested(modelData.app_id)
        }
    }
    SvgArt { x: panel.tileX(panel.appCount) - 10; y: 575; width: 5; height: 36; artwork: "dock-divider"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.appCount > 0 }
    Item {
        objectName: "dockToggle"
        x: panel.tileX(0) - 3; y: 565; width: 52; height: 58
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
}
