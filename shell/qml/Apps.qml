// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 480
    height: 640
    required property var settings
    required property var theme
    required property real renderScale
    Rectangle { x: 0; y: 44; width: 480; height: 512; color: panel.theme.colorFor("overlay"); opacity: panel.theme.overlayOpacity }
    SvgArt { x: 118; y: 71; width: 244; height: 36; artwork: "search-field"; renderScale: panel.renderScale; theme: panel.theme }
    SvgLabel { anchorX: 155; baselineY: 94; logicalSize: 13; weight: 400; tracking: 0; centered: false; color: panel.theme.colorFor("search"); typeface: panel.settings.font; text: panel.settings.search }
    AppTile { x: 26; y: 144; tileSize: 58; corner: 15; tileKind: "app"; tileData: panel.settings.apps[0]; renderScale: panel.renderScale }
    SvgLabel { anchorX: 55; baselineY: 221; logicalSize: 11.5; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.apps[0].name }
    AppTile { x: 139; y: 144; tileSize: 58; corner: 15; tileKind: "app"; tileData: panel.settings.apps[1]; renderScale: panel.renderScale }
    SvgLabel { anchorX: 168; baselineY: 221; logicalSize: 11.5; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.apps[1].name }
    AppTile { x: 252; y: 144; tileSize: 58; corner: 15; tileKind: "app"; tileData: panel.settings.apps[2]; renderScale: panel.renderScale }
    SvgLabel { anchorX: 281; baselineY: 221; logicalSize: 11.5; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.apps[2].name }
    AppTile { x: 365; y: 144; tileSize: 58; corner: 15; tileKind: "app"; tileData: panel.settings.apps[3]; renderScale: panel.renderScale }
    SvgLabel { anchorX: 394; baselineY: 221; logicalSize: 11.5; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.apps[3].name }
    AppTile { x: 26; y: 256; tileSize: 58; corner: 15; tileKind: "app"; tileData: panel.settings.apps[4]; renderScale: panel.renderScale }
    SvgLabel { anchorX: 55; baselineY: 333; logicalSize: 11.5; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.apps[4].name }
    AppTile { x: 139; y: 256; tileSize: 58; corner: 15; tileKind: "app"; tileData: panel.settings.apps[5]; renderScale: panel.renderScale }
    SvgLabel { anchorX: 168; baselineY: 333; logicalSize: 11.5; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.apps[5].name }
    AppTile { x: 252; y: 256; tileSize: 58; corner: 15; tileKind: "app"; tileData: panel.settings.apps[6]; renderScale: panel.renderScale }
    SvgLabel { anchorX: 281; baselineY: 333; logicalSize: 11.5; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.apps[6].name }
    AppTile { x: 365; y: 256; tileSize: 58; corner: 15; tileKind: "app"; tileData: panel.settings.apps[7]; renderScale: panel.renderScale }
    SvgLabel { anchorX: 394; baselineY: 333; logicalSize: 11.5; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.apps[7].name }
    AppTile { x: 26; y: 368; tileSize: 58; corner: 15; tileKind: "app"; tileData: panel.settings.apps[8]; renderScale: panel.renderScale }
    SvgLabel { anchorX: 55; baselineY: 445; logicalSize: 11.5; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.apps[8].name }
    AppTile { x: 139; y: 368; tileSize: 58; corner: 15; tileKind: "app"; tileData: panel.settings.apps[9]; renderScale: panel.renderScale }
    SvgLabel { anchorX: 168; baselineY: 445; logicalSize: 11.5; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.apps[9].name }
    AppTile { x: 252; y: 368; tileSize: 58; corner: 15; tileKind: "app"; tileData: panel.settings.apps[10]; renderScale: panel.renderScale }
    SvgLabel { anchorX: 281; baselineY: 445; logicalSize: 11.5; weight: 400; tracking: 0; centered: true; color: panel.theme.colorFor("primary"); typeface: panel.settings.font; text: panel.settings.apps[10].name }
    SvgArt { x: 235; y: 525; width: 10; height: 10; artwork: "page-indicator"; renderScale: panel.renderScale; theme: panel.theme }
}
