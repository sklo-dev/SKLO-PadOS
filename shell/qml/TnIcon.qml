// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Shapes

// Контурні значки 24×24 для часу, календаря, нагадувань і нотаток.
Item {
    id: icon
    required property string name
    property color ink
    width: 20; height: width
    readonly property var paths: ({
        "plus": "M12 5 L12 19 M5 12 L19 12",
        "minus": "M5 12 L19 12",
        "trash": "M4 7 L20 7 M9 7 L9 4 L15 4 L15 7 M6 7 L7 20 L17 20 L18 7 M10 11 L10 16 M14 11 L14 16",
        "print": "M7 9 L7 3 L17 3 L17 9 M7 17 L4 17 L4 9 L20 9 L20 17 L17 17 M7 14 L17 14 L17 21 L7 21 Z",
        "check": "M5 12.5 L10 17 L19 7",
        "play": "M8 5 L19 12 L8 19 Z",
        "pause": "M8 5 L8 19 M16 5 L16 19",
        "flag": "M5 21 L5 4 L18 4 L15 8.5 L18 13 L5 13",
        "reset": "M5 9 C7 4 14 3 18 7 C22 11 20 19 13 20 C9 20.500 6 18 5 15 M5 3 L5 9 L11 9",
        "bell": "M6 17 L6 11 C6 3 18 3 18 11 L18 17 L20 17 L4 17 M10 20 L14 20",
        "left": "M15 5 L8 12 L15 19",
        "right": "M9 5 L16 12 L9 19",
        "search": "M10 4 C18 4 18 16 10 16 C2 16 2 4 10 4 M15 15 L21 21",
        "close": "M6 6 L18 18 M18 6 L6 18"
    })
    Shape {
        width: 24; height: 24
        scale: icon.width / 24
        transformOrigin: Item.TopLeft
        ShapePath {
            strokeColor: icon.ink
            strokeWidth: 2
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg { path: icon.paths[icon.name] || "" }
        }
    }
}
