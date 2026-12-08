// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Window

// Content and lifetime are independent of the compositor role, so this
// component can also be exercised with ordinary offscreen test windows.
Window {
    id: surface
    required property var host
    required property string kind
    property bool armed: false
    readonly property bool statusSurface: kind === "status"
    readonly property bool popupSurface: kind === "volume"
    readonly property bool modalSurface: kind === "modal"
    readonly property real unit: screen ? screen.width / 768 : 1
    readonly property int reservedHeight: statusSurface ? Math.round(44 * unit) : -1
    readonly property bool powerOpen: !!host.settingsModel && host.settingsModel.menuOpen
    readonly property bool shadeOpen: host.shadeOpen && !powerOpen
    readonly property bool wanted: statusSurface ? !host.homeWorkspace :
                                    popupSurface ? !!host.settingsModel && host.settingsModel.popup && !powerOpen :
                                    powerOpen || shadeOpen
    width: popupSurface ? Math.round(94 * unit) : screen.width
    height: statusSurface ? reservedHeight : popupSurface ? Math.round(280 * unit) : screen.height
    color: "transparent"
    flags: Qt.FramelessWindowHint | (modalSurface ? 0 : Qt.WindowDoesNotAcceptFocus) |
           (popupSurface ? Qt.WindowTransparentForInput : 0)
    visible: armed && wanted
    title: "SKLO " + kind

    Theme {
        id: surfaceTheme
        day: surface.host.live.tone === "day"
        asyncAssets: surface.host.asyncAssets
        sceneRoot: scene
    }

    Item {
        id: scene
        width: surface.popupSurface ? 94 : 768
        height: surface.statusSurface ? 44 : surface.popupSurface ? 280 : 1024
        scale: surface.unit
        transformOrigin: Item.TopLeft
        Loader {
            active: surface.statusSurface && surface.armed && surface.wanted
            sourceComponent: Component {
                Rectangle {
                    width: 768; height: 44
                    color: surfaceTheme.colorFor("backdrop")
                    StatusBar {
                        settings: surface.host.settings; theme: surfaceTheme; live: surface.host.live
                        renderScale: surface.unit * surface.screen.devicePixelRatio
                        compactClock: true; animateClock: false
                        volume: surface.host.settingsModel.volume; icons: surface.host.settingsModel.icons
                        onShadeRequested: {
                            if (!surface.host.settingsModel.dialog.source)
                                surface.host.shadeOpen = true
                        }
                    }
                }
            }
        }
        Loader {
            active: surface.modalSurface && surface.armed && surface.wanted
            sourceComponent: surface.powerOpen ? powerComponent : shadeComponent
            onLoaded: item.forceActiveFocus()
        }
        Component {
            id: powerComponent
            PowerMenu {
                theme: surfaceTheme; typeface: surface.host.settings.font
                controller: surface.host.settingsModel
            }
        }
        Component {
            id: shadeComponent
            QuickShade {
                theme: surfaceTheme; typeface: surface.host.settings.font
                controller: surface.host.settingsModel
                onCloseRequested: surface.host.shadeOpen = false
            }
        }
        Loader {
            x: 0; y: 52; width: 82; height: 228
            active: surface.popupSurface && surface.armed && surface.wanted
            onLoaded: item.level = Qt.binding(() => surface.host.settingsModel.volume)
            sourceComponent: Component {
                VolumePopup {
                    theme: surfaceTheme; typeface: surface.host.settings.font
                    renderScale: surface.unit * surface.screen.devicePixelRatio
                    level: surface.host.settingsModel.popupStartVolume
                }
            }
        }
    }
}
