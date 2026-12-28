// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Shapes

// Прості контурні значки 24×24 без шрифтових гліфів та растрових ресурсів.
Item {
    id: glyph
    required property string name
    property color ink
    property real stroke: 2
    width: 22; height: width
    readonly property var paths: ({
        "power": "M12 3 L12 12 M7 6.5 C2 10 3 21 12 21 C21 21 22 10 17 6.5",
        "restart": "M19 12 C19 21 5 21 5 12 C5 5 13 3 18 7.5 M19 3 L19 8.5 L13.500 8.5",
        "plane": "M12 3 L12 21 M3 14 L12 9 L21 14 M8 21 L12 18 L16 21",
        "sound": "M4 9 L8 9 L13 5 L13 19 L8 15 L4 15 Z M16.5 9 C18 10.5 18 13.5 16.5 15 M19 6.5 C22 9.5 22 14.5 19 17.5",
        "mute": "M4 9 L8 9 L13 5 L13 19 L8 15 L4 15 Z M16 9 L22 15 M22 9 L16 15",
        "camera": "M3 8 L7 8 L9 5 L15 5 L17 8 L21 8 L21 19 L3 19 Z M12 10 C16.5 10 16.5 16.5 12 16.5 C7.5 16.5 7.5 10 12 10",
        "layers": "M12 3 L22 8.5 L12 14 L2 8.5 Z M3 14 L12 19.500 L21 14",
        "gear": "M4 7 L12 7 M18 7 L20 7 M15 4 L15 10 M4 17 L6 17 M12 17 L20 17 M9 14 L9 20",
        "sun": "M12 7.500 C18 7.500 18 16.500 12 16.500 C6 16.500 6 7.500 12 7.500 M12 2 L12 4 M12 20 L12 22 M2 12 L4 12 M20 12 L22 12 M5 5 L6.500 6.500 M17.500 17.500 L19 19 M19 5 L17.500 6.500 M6.500 17.500 L5 19",
        "wifi": "M2 9 C8 3.500 16 3.500 22 9 M5.500 13 C9.500 9.500 14.500 9.500 18.500 13 M9 16.500 C11 15 13 15 15 16.500 M12 20 L12 20.200",
        "bluetooth": "M7 7 L17 17 L12 21 L12 3 L17 7 L7 17",
        "close": "M6 6 L18 18 M18 6 L6 18"
    })
    Shape {
        width: 24; height: 24
        scale: glyph.width / 24
        transformOrigin: Item.TopLeft
        ShapePath {
            strokeColor: glyph.ink
            strokeWidth: glyph.stroke
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg { path: glyph.paths[glyph.name] || "" }
        }
    }
}
