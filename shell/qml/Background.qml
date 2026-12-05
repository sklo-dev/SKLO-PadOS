// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 480
    height: 640
    required property var settings
    required property var theme
    required property real renderScale
    SvgArt { x: 0; y: 0; width: 480; height: 640; artwork: "background"; renderScale: panel.renderScale; theme: panel.theme }
}
