// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 480
    height: 640
    required property var settings
    required property var theme
    required property real renderScale
    signal launchRequested(string appId)
    Rectangle { x: 0; y: 44; width: 480; height: 512; color: panel.theme.colorFor("overlay"); opacity: panel.theme.overlayOpacity }
    SvgArt { x: 118; y: 71; width: 244; height: 36; artwork: "search-field"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 155; baselineY: 94; logicalSize: 13; weight: 400; tracking: 0; centered: false; color: panel.theme.colorFor("search"); typeface: panel.settings.font; text: panel.settings.search }
    Repeater {
        model: panel.settings.apps
        Item {
            id: entry
            required property int index
            required property var modelData
            x: 26 + (index % 4) * 113
            y: 144 + Math.floor(index / 4) * 112
            width: 58; height: 83
            AppTile {
                objectName: "appTile"
                x: 0; y: 0; tileSize: 58; corner: 15
                tileKind: "app"; tileData: entry.modelData; renderScale: panel.renderScale
                clickable: true
                onActivated: panel.launchRequested(entry.modelData.app_id)
            }
            SvgLabel {
                objectName: "appLabel"
                anchorX: 29; baselineY: 77; logicalSize: 11.5; weight: 400; tracking: 0; centered: true
                color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: entry.modelData.name
            }
        }
    }
    SvgArt { x: 235; y: 525; width: 10; height: 10; artwork: "page-indicator"; renderScale: panel.renderScale; theme: panel.theme }
}
