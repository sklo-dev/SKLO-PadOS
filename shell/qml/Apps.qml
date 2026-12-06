// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 768
    height: 1024
    required property var settings
    required property var theme
    required property real renderScale
    signal launchRequested(string appId)
    Rectangle { x: 0; y: 70.4; width: 768; height: 819.2; color: panel.theme.colorFor("overlay"); opacity: panel.theme.overlayOpacity }
    SvgArt { x: 188.8; y: 113.6; width: 390.4; height: 57.6; artwork: "search-field"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 248; baselineY: 150.4; logicalSize: 20.8; weight: 400; tracking: 0; centered: false; color: panel.theme.colorFor("search"); typeface: panel.settings.font; text: panel.settings.search }
    Repeater {
        model: panel.settings.apps
        Item {
            id: entry
            required property int index
            required property var modelData
            x: 41.6 + (index % 4) * 180.8
            y: 230.4 + Math.floor(index / 4) * 179.2
            width: 92.8; height: 132.8
            AppTile {
                objectName: "appTile"
                x: 0; y: 0; tileSize: 92.8; corner: 24
                tileKind: "app"; tileData: entry.modelData; renderScale: panel.renderScale
                clickable: true
                onActivated: panel.launchRequested(entry.modelData.app_id)
            }
            SvgLabel {
                objectName: "appLabel"
                anchorX: 46.4; baselineY: 123.2; logicalSize: 18.4; weight: 400; tracking: 0; centered: true
                color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: entry.modelData.name
            }
        }
    }
    SvgArt { x: 376; y: 840; width: 16; height: 16; artwork: "page-indicator"; renderScale: panel.renderScale; theme: panel.theme }
}
