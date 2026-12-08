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
    readonly property bool bannerSurface: kind === "banner"
    readonly property int bannerTop: Math.round((surfaceTheme.statusHeight + 8) * unit)
    readonly property real unit: screen ? screen.width / 768 : 1
    readonly property int reservedHeight: statusSurface ? Math.round(surfaceTheme.statusHeight * unit) : -1
    readonly property bool powerOpen: !!host.settingsModel && host.settingsModel.menuOpen
    readonly property bool switcherOpen: host.switcherOpen && !powerOpen
    readonly property bool shadeOpen: host.shadeOpen && !powerOpen && !switcherOpen
    readonly property bool wanted: statusSurface ? !host.homeWorkspace :
                                    popupSurface ? !!host.settingsModel && host.settingsModel.popup && !powerOpen && !switcherOpen :
                                    bannerSurface ? host.bannerWanted : powerOpen || shadeOpen || switcherOpen
    width: bannerSurface ? Math.round(672 * unit) : popupSurface ? Math.round(94 * unit) : screen.width
    height: bannerSurface ? Math.round(144 * unit) : statusSurface ? reservedHeight : popupSurface ? Math.round((surfaceTheme.statusHeight + 236) * unit) : screen.height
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
        width: surface.bannerSurface ? 672 : surface.popupSurface ? 94 : 768
        height: surface.bannerSurface ? 144 : surface.statusSurface ? surfaceTheme.statusHeight : surface.popupSurface ? surfaceTheme.statusHeight + 236 : 1024
        scale: surface.unit
        transformOrigin: Item.TopLeft
        Loader {
            active: surface.statusSurface && surface.armed && surface.wanted
            sourceComponent: Component {
                Rectangle {
                    width: 768; height: surfaceTheme.statusHeight
                    color: surfaceTheme.colorFor("backdrop")
                    StatusBar {
                        settings: surface.host.settings; theme: surfaceTheme; live: surface.host.live
                        renderScale: surface.unit * surface.screen.devicePixelRatio
                        compactClock: true; animateClock: false
                        volume: surface.host.settingsModel.volume; icons: surface.host.settingsModel.icons
                        muted: surface.host.settingsModel.muted
                        onShadeRequested: {
                            if (!surface.switcherOpen && !surface.powerOpen && !surface.host.settingsModel.dialog.source)
                                surface.host.shadeOpen = true
                        }
                    }
                }
            }
        }
        Loader {
            active: surface.modalSurface && surface.armed && surface.wanted
            sourceComponent: surface.powerOpen ? powerComponent : surface.switcherOpen ? switcherComponent : shadeComponent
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
            id: switcherComponent
            AppSwitcher {
                theme: surfaceTheme; typeface: surface.host.settings.font
                controller: surface.host.switcherModel
                renderScale: surface.unit * surface.screen.devicePixelRatio
                iconSources: surface.host.iconSources
            }
        }
        Component {
            id: shadeComponent
            QuickShade {
                theme: surfaceTheme; typeface: surface.host.settings.font
                controller: surface.host.settingsModel
                notifications: surface.host.notificationModel
                onCloseRequested: surface.host.shadeOpen = false
            }
        }
        Loader {
            width: 672; height: 144
            active: surface.bannerSurface && surface.armed && surface.wanted
            sourceComponent: Component {
                NotificationCard {
                    banner: true; theme: surfaceTheme; typeface: surface.host.settings.font
                    controller: surface.host.notificationModel
                    record: surface.host.notificationModel ? surface.host.notificationModel.banner : ({})
                }
            }
        }
        Loader {
            x: 0; y: surfaceTheme.statusHeight + 8; width: 82; height: 228
            active: surface.popupSurface && surface.armed && surface.wanted
            onLoaded: item.level = Qt.binding(() => surface.host.settingsModel.volume)
            sourceComponent: Component {
                VolumePopup {
                    theme: surfaceTheme; typeface: surface.host.settings.font
                    renderScale: surface.unit * surface.screen.devicePixelRatio
                    level: surface.host.settingsModel.popupStartVolume
                    muted: surface.host.settingsModel.audioEnabled && surface.host.settingsModel.muted
                }
            }
        }
    }
}
