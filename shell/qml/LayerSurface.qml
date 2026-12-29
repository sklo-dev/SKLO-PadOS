// SPDX-License-Identifier: GPL-2.0-or-later
// Optional KDE layer-shell-qt 6 QML adapter. Never imported by Main.qml.
import QtQuick
import QtQuick.Window
import org.kde.layershell as LayerShell

Surface {
    LayerShell.Window.scope: "sklo-" + kind
    LayerShell.Window.layer: statusSurface ? LayerShell.Window.LayerTop : LayerShell.Window.LayerOverlay
    LayerShell.Window.anchors: statusSurface ?
        LayerShell.Window.AnchorTop | LayerShell.Window.AnchorLeft | LayerShell.Window.AnchorRight :
        keyboardSurface ? LayerShell.Window.AnchorBottom | LayerShell.Window.AnchorLeft | LayerShell.Window.AnchorRight :
        screenshotSurface ? LayerShell.Window.AnchorBottom | LayerShell.Window.AnchorLeft :
        bannerSurface ? LayerShell.Window.AnchorTop :
        popupSurface ? LayerShell.Window.AnchorTop | LayerShell.Window.AnchorRight :
        LayerShell.Window.AnchorTop | LayerShell.Window.AnchorBottom |
        LayerShell.Window.AnchorLeft | LayerShell.Window.AnchorRight
    LayerShell.Window.exclusionZone: reservedHeight
    LayerShell.Window.margins.top: bannerSurface ? bannerTop : 0
    LayerShell.Window.margins.left: screenshotSurface ? Math.round(16 * unit) : 0
    LayerShell.Window.margins.bottom: screenshotSurface ? Math.round(16 * unit) : 0
    LayerShell.Window.keyboardInteractivity: modalSurface ?
        LayerShell.Window.KeyboardInteractivityExclusive : LayerShell.Window.KeyboardInteractivityNone
}
