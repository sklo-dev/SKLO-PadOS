// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Empty desktop: Background, shared StatusBar clock and Dock live in Main.
Item {
    width: 768; height: 1024
    required property var settings
    required property var theme
    required property real renderScale
    required property var live
}
