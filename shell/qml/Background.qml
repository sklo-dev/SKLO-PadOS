// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Shapes

Item {
    id: panel
    objectName: "nativeBackground"
    width: 480
    height: 640
    required property var settings
    required property var theme
    required property real renderScale
    // SVG objectBoundingBox gradient (0,0)->(.85,1), converted
    // into the same gradient projection in 480x640 logical coordinates.
    readonly property real gx: .85 / 480
    readonly property real gy: 1 / 640
    readonly property real gnorm: (.85*.85+1)/(gx*gx+gy*gy)
    Shape {
        anchors.fill: parent
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: 0; y1: 0; x2: panel.gx*panel.gnorm; y2: panel.gy*panel.gnorm
                GradientStop { position: 0; color: panel.theme.colorFor("sky0") }
                GradientStop { position: .55; color: panel.theme.colorFor("skyMid") }
                GradientStop { position: 1; color: panel.theme.colorFor("skyEnd") }
            }
            startX: 8; startY: 0
            PathLine { x: 472; y: 0 }
            PathQuad { x: 480; y: 8; controlX: 480; controlY: 0 }
            PathLine { x: 480; y: 632 }
            PathQuad { x: 472; y: 640; controlX: 480; controlY: 640 }
            PathLine { x: 8; y: 640 }
            PathQuad { x: 0; y: 632; controlX: 0; controlY: 640 }
            PathLine { x: 0; y: 8 }
            PathQuad { x: 8; y: 0; controlX: 0; controlY: 0 }
        }
    }
    // A circular normalized radial gradient scaled into the SVG ellipse.
    Shape {
        width: 480; height: 480
        transform: Scale { xScale: 1; yScale: 640/480 }
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: 96; centerY: 96; focalX: 96; focalY: 96; centerRadius: 384
                GradientStop { position: 0; color: Qt.rgba(panel.theme.colorFor("skyGlow").r,
                    panel.theme.colorFor("skyGlow").g,panel.theme.colorFor("skyGlow").b,.25) }
                GradientStop { position: 1; color: Qt.rgba(panel.theme.colorFor("skyGlow").r,
                    panel.theme.colorFor("skyGlow").g,panel.theme.colorFor("skyGlow").b,0) }
            }
            startX: 0; startY: 0
            PathLine { x: 480; y: 0 }
            PathLine { x: 480; y: 480 }
            PathLine { x: 0; y: 480 }
            PathLine { x: 0; y: 0 }
        }
    }
    Shape {
        anchors.fill: parent
        ShapePath {
            strokeWidth: -1
            fillColor: Qt.rgba(panel.theme.colorFor("skyWave").r,panel.theme.colorFor("skyWave").g,
                              panel.theme.colorFor("skyWave").b,.35)
            startX: 0; startY: 400
            PathQuad { x: 270; y: 420; controlX: 140; controlY: 340 }
            PathQuad { x: 480; y: 380; controlX: 400; controlY: 500 }
            PathLine { x: 480; y: 640 }
            PathLine { x: 0; y: 640 }
            PathLine { x: 0; y: 400 }
        }
    }
}
