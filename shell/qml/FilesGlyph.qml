// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Shapes

// Контурні значки 24×24 програми «Файли».
Item {
    id: glyph
    required property string name
    property color ink
    width: 20; height: width
    readonly property var paths: ({
        "home": "M3 11 L12 4 L21 11 M5 10 L5 20 L10 20 L10 14 L14 14 L14 20 L19 20 L19 10",
        "trash": "M4 7 L20 7 M9 7 L9 4 L15 4 L15 7 M6 7 L7 20 L17 20 L18 7 M10 11 L10 16 M14 11 L14 16",
        "document": "M6 3 L14 3 L19 8 L19 21 L6 21 Z M14 3 L14 8 L19 8 M9 13 L16 13 M9 17 L16 17",
        "download": "M12 4 L12 15 M7 10 L12 15 L17 10 M5 20 L19 20",
        "image": "M4 5 L20 5 L20 19 L4 19 Z M4 17 L9 11 L14 16 L17 13 L20 16 M15 9 L16 9",
        "video": "M4 5 L20 5 L20 19 L4 19 Z M10 9 L15 12 L10 15 Z",
        "music": "M9 18 C9 21 4 21 4 18 C4 15 9 15 9 18 L9 6 L19 4 L19 16 C19 19 14 19 14 16 C14 13 19 13 19 16",
        "camera": "M3 8 L7 8 L9 5 L15 5 L17 8 L21 8 L21 19 L3 19 Z M12 10 C16.5 10 16.5 16.5 12 16.5 C7.5 16.5 7.5 10 12 10",
        "drive": "M4 6 L20 6 L20 18 L4 18 Z M4 13 L20 13 M16 15.500 L17 15.500",
        "folder": "M3 6 L9 6 L11 8 L21 8 L21 19 L3 19 Z"
    })
    Shape {
        width: 24; height: 24
        scale: glyph.width / 24
        transformOrigin: Item.TopLeft
        ShapePath {
            strokeColor: glyph.ink; strokeWidth: 2; fillColor: "transparent"
            capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin
            PathSvg { path: glyph.paths[glyph.name] || "" }
        }
    }
}
