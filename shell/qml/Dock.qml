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
    SvgArt { x: 63; y: 561; width: 354; height: 67; artwork: "dock-panel"; renderScale: panel.renderScale; theme: panel.theme }
    AppTile { x: 75; y: 570; tileSize: 46; corner: 12; tileKind: "dock"; tileData: panel.settings.dock.menu; renderScale: panel.renderScale }
    AppTile { x: 131; y: 570; tileSize: 46; corner: 12; tileKind: "dock"; tileData: panel.settings.dock.apps[0]; renderScale: panel.renderScale }
    AppTile { x: 187; y: 570; tileSize: 46; corner: 12; tileKind: "dock"; tileData: panel.settings.dock.apps[1]; renderScale: panel.renderScale }
    AppTile { x: 243; y: 570; tileSize: 46; corner: 12; tileKind: "dock"; tileData: panel.settings.dock.apps[2]; renderScale: panel.renderScale }
    AppTile { x: 299; y: 570; tileSize: 46; corner: 12; tileKind: "dock"; tileData: panel.settings.dock.apps[3]; renderScale: panel.renderScale }
    AppTile { x: 359; y: 570; tileSize: 46; corner: 12; tileKind: "dock"; tileData: panel.settings.dock.apps[4]; renderScale: panel.renderScale }
    SvgArt { x: 349; y: 575; width: 5; height: 36; artwork: "dock-divider"; renderScale: panel.renderScale; theme: panel.theme }
    Item {
        objectName: "dockToggle"
        x: 72; y: 565; width: 52; height: 58
        activeFocusOnTab: true
        TapHandler {
            onTapped: panel.toggleRequested()
        }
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
