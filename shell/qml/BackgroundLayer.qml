// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Shapes

Item {
    id: panel
    objectName: "backgroundLayer"
    width: 480; height: 640
    required property var palette
    readonly property color skyGlow: palette.skyGlow
    readonly property color skyWave: palette.skyWave
    // SVG objectBoundingBox gradient (0,0)->(.85,1), converted
    // into the same gradient projection in 480x640 logical coordinates.
    readonly property real gx: .85 / 480
    readonly property real gy: 1 / 640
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
            startX: 8; startY: 0
            PathLine { x: 472; y: 0 }
            PathArc { x: 480; y: 8; radiusX: 8; radiusY: 8 }
            PathLine { x: 480; y: 632 }
            PathArc { x: 472; y: 640; radiusX: 8; radiusY: 8 }
            PathLine { x: 8; y: 640 }
            PathArc { x: 0; y: 632; radiusX: 8; radiusY: 8 }
            PathLine { x: 0; y: 8 }
            PathArc { x: 8; y: 0; radiusX: 8; radiusY: 8 }
        }
    }
    // A circular normalized radial gradient scaled into the SVG ellipse.
    Shape {
        preferredRendererType: Shape.CurveRenderer
        width: 480; height: 480
        transform: Scale { xScale: 1; yScale: 640/480 }
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: 96; centerY: 96; focalX: 96; focalY: 96; centerRadius: 384
                GradientStop { position: 0; color: Qt.rgba(panel.skyGlow.r,
                    panel.skyGlow.g,panel.skyGlow.b,.25) }
                GradientStop { position: 1; color: Qt.rgba(panel.skyGlow.r,
                    panel.skyGlow.g,panel.skyGlow.b,0) }
            }
            startX: 0; startY: 0
            PathLine { x: 480; y: 0 }
            PathLine { x: 480; y: 480 }
            PathLine { x: 0; y: 480 }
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
            startX: 0; startY: 400
            PathQuad { x: 270; y: 420; controlX: 140; controlY: 340 }
            PathQuad { x: 480; y: 380; controlX: 400; controlY: 500 }
            PathLine { x: 480; y: 640 }
            PathLine { x: 0; y: 640 }
            PathLine { x: 0; y: 400 }
        }
    }
}
