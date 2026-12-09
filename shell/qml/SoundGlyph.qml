// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: glyph
    required property var theme
    required property real renderScale
    property int level: -1
    property bool muted: false
    readonly property string currentArtwork: muted || level <= 0 ? "status-muted" :
        level <= 5 ? "status-sound-low" : level <= 10 ? "status-sound-medium" : "status-sound"
    width: 22; height: width * 23 / 25
    SvgArt { anchors.fill: parent; artwork: "status-muted"; visible: glyph.currentArtwork === artwork; theme: glyph.theme; renderScale: glyph.renderScale }
    SvgArt { anchors.fill: parent; artwork: "status-sound-low"; visible: glyph.currentArtwork === artwork; theme: glyph.theme; renderScale: glyph.renderScale }
    SvgArt { anchors.fill: parent; artwork: "status-sound-medium"; visible: glyph.currentArtwork === artwork; theme: glyph.theme; renderScale: glyph.renderScale }
    SvgArt { anchors.fill: parent; artwork: "status-sound"; visible: glyph.currentArtwork === artwork; theme: glyph.theme; renderScale: glyph.renderScale }
}
