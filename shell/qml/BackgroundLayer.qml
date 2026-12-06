// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Shapes

Item {
    id: panel
    objectName: "backgroundLayer"
    width: 768; height: 1024
    required property var palette
    readonly property color skyGlow: palette.skyGlow
    readonly property color skyWave: palette.skyWave
    // SVG objectBoundingBox gradient (0,0)->(.85,1), converted
    // into the same gradient projection in 768x1024 logical coordinates.
    readonly property real gx: .85 / 768
    readonly property real gy: 1 / 1024
    readonly property real gnorm: (.85*.85+1)/(gx*gx+gy*gy)
    Shape {
        preferredRendererType: Shape.CurveRenderer
        anchors.fill: parent
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: 0; y1: 0; x2: panel.gx*panel.gnorm; y2: panel.gy*panel.gnorm
                GradientStop { position: 0; color: panel.palette.sky0 }
                GradientStop { position: .55; color: panel.palette.skyMid }
                GradientStop { position: 1; color: panel.palette.skyEnd }
            }
            startX: 12.8; startY: 0
            PathLine { x: 755.2; y: 0 }
            PathArc { x: 768; y: 12.8; radiusX: 12.8; radiusY: 12.8 }
            PathLine { x: 768; y: 1011.2 }
            PathArc { x: 755.2; y: 1024; radiusX: 12.8; radiusY: 12.8 }
            PathLine { x: 12.8; y: 1024 }
            PathArc { x: 0; y: 1011.2; radiusX: 12.8; radiusY: 12.8 }
            PathLine { x: 0; y: 12.8 }
            PathArc { x: 12.8; y: 0; radiusX: 12.8; radiusY: 12.8 }
        }
    }
    // A circular normalized radial gradient scaled into the SVG ellipse.
    Shape {
        preferredRendererType: Shape.CurveRenderer
        width: 768; height: 768
        transform: Scale { xScale: 1; yScale: 1024/768 }
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: 153.6; centerY: 153.6; focalX: 153.6; focalY: 153.6; centerRadius: 614.4
                GradientStop { position: 0; color: Qt.rgba(panel.skyGlow.r,
                    panel.skyGlow.g,panel.skyGlow.b,.25) }
                GradientStop { position: 1; color: Qt.rgba(panel.skyGlow.r,
                    panel.skyGlow.g,panel.skyGlow.b,0) }
            }
            startX: 0; startY: 0
            PathLine { x: 768; y: 0 }
            PathLine { x: 768; y: 768 }
            PathLine { x: 0; y: 768 }
            PathLine { x: 0; y: 0 }
        }
    }
    Shape {
        preferredRendererType: Shape.CurveRenderer
        anchors.fill: parent
        ShapePath {
            strokeWidth: -1
            fillColor: Qt.rgba(panel.skyWave.r,panel.skyWave.g,
                              panel.skyWave.b,.35)
            startX: 0; startY: 640
            PathQuad { x: 432; y: 672; controlX: 224; controlY: 544 }
            PathQuad { x: 768; y: 608; controlX: 640; controlY: 800 }
            PathLine { x: 768; y: 1024 }
            PathLine { x: 0; y: 1024 }
            PathLine { x: 0; y: 640 }
        }
    }
}
