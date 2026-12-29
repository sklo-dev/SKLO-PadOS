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
    readonly property bool keyboardSurface: kind === "keyboard"
    readonly property bool popupSurface: kind === "volume"
    readonly property bool modalSurface: kind === "modal"
    readonly property bool bannerSurface: kind === "banner"
    readonly property int bannerHeight: host.notificationModel && host.notificationModel.banner.localActions === true ? 204 : 144
    readonly property bool screenshotSurface: kind === "screenshot"
    readonly property bool flashSurface: kind === "flash"
    readonly property int bannerTop: Math.round((surfaceTheme.statusHeight + 8) * unit)
    readonly property real unit: screen ? screen.width / 768 : 1
    readonly property int reservedHeight: keyboardSurface ? (keyboardLoader.item ? Math.round(keyboardLoader.item.panelHeight * unit) : 0) : statusSurface ? Math.round(surfaceTheme.statusHeight * unit) : -1
    readonly property bool alarmOpen: host.alarmWanted === true
    readonly property bool powerOpen: !alarmOpen && !!host.settingsModel && host.settingsModel.menuOpen
    readonly property bool switcherOpen: !alarmOpen && host.switcherOpen && !powerOpen
    readonly property bool shadeOpen: !alarmOpen && host.shadeOpen && !powerOpen && !switcherOpen
    readonly property bool dockOpen: !alarmOpen && host.dockOverlayOpen && !powerOpen && !switcherOpen && !shadeOpen
    readonly property bool wanted: keyboardSurface ? !!host.externalKeyboard && host.externalKeyboard.visible && !host.homeWorkspace && !host.oskBlocked :
                                    statusSurface ? !host.homeWorkspace :
                                    popupSurface ? !alarmOpen && !!host.settingsModel && host.settingsModel.popup && !powerOpen && !switcherOpen :
                                    bannerSurface ? host.bannerWanted :
                                    screenshotSurface ? host.screenshotThumbWanted :
                                    flashSurface ? host.screenshotFlashWanted : alarmOpen || powerOpen || shadeOpen || switcherOpen || dockOpen
    width: screenshotSurface ? Math.round(184 * unit) : bannerSurface ? Math.round(672 * unit) : popupSurface ? Math.round(94 * unit) : screen.width
    height: keyboardSurface ? Math.max(1, reservedHeight) : screenshotSurface ? Math.round(248 * unit) : bannerSurface ? Math.round(bannerHeight * unit) : statusSurface ? reservedHeight : popupSurface ? Math.round((surfaceTheme.statusHeight + 236) * unit) : screen.height
    color: "transparent"
    flags: Qt.FramelessWindowHint | (modalSurface ? 0 : Qt.WindowDoesNotAcceptFocus) |
           ((popupSurface || flashSurface) ? Qt.WindowTransparentForInput : 0)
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
        width: surface.screenshotSurface ? 184 : surface.bannerSurface ? 672 : surface.popupSurface ? 94 : 768
        height: surface.keyboardSurface ? (keyboardLoader.item ? keyboardLoader.item.panelHeight : 1) : surface.screenshotSurface ? 248 : surface.bannerSurface ? surface.bannerHeight : surface.statusSurface ? surfaceTheme.statusHeight : surface.popupSurface ? surfaceTheme.statusHeight + 236 : 1024
        scale: surface.unit
        transformOrigin: Item.TopLeft
        Loader {
            id: keyboardLoader
            active: surface.keyboardSurface && !!surface.host.externalKeyboard
            sourceComponent: KeyboardPanel {
                width: 768
                theme: surfaceTheme
                typeface: surface.host.settings.font
                bridge: surface.host.keyboardBridge
                externalController: surface.host.externalKeyboard
                purpose: externalController ? externalController.purpose : "text"
                enterLabel: bridge ? (bridge.layouts.purposes[purpose] || bridge.layouts.purposes.text).enter : "Готово"
                blocked: !surface.wanted
            }
        }
        Rectangle { anchors.fill: parent; color: "white"; enabled: false; visible: surface.flashSurface }
        Loader {
            active: surface.screenshotSurface && surface.armed && surface.wanted
            sourceComponent: ScreenshotThumbnail {
                theme: surfaceTheme; typeface: surface.host.settings.font
                controller: surface.host.screenshotModel
                onOpenRequested: function(path) { surface.host.openScreenshot(path) }
            }
        }
        Loader {
            active: surface.statusSurface && surface.armed && surface.wanted
            sourceComponent: Component {
                Rectangle {
                    width: 768; height: surfaceTheme.statusHeight
                    color: surfaceTheme.canvas
                    StatusBar {
                        settings: surface.host.settings; theme: surfaceTheme; live: surface.host.live
                        timePrefs: surface.host.timePrefs
                        notificationCount: surface.host.notificationModel && surface.host.notificationModel.items ? surface.host.notificationModel.items.length : 0
                        timerSeconds: surface.host.programModel && surface.host.programModel.timerRunning === true ? surface.host.programModel.remaining : 0
                        hintVisible: !clipboardWarning.visible
                        renderScale: surface.unit * surface.screen.devicePixelRatio
                        volume: surface.host.settingsModel.volume; icons: surface.host.settingsModel.icons
                        muted: surface.host.settingsModel.muted
                        onShadeRequested: {
                            if (!surface.switcherOpen && !surface.powerOpen && !surface.host.settingsModel.dialog.source)
                                surface.host.shadeOpen = true
                        }
                    }
                    Rectangle {
                        id: clipboardWarning
                        objectName: "statusClipboardWarning"
                        readonly property var vaultModel: surface.host.programModel && surface.host.programModel.vault !== undefined ? surface.host.programModel.vault : null
                        readonly property string warningText: vaultModel ? vaultModel.clipboardWarning : ""
                        visible: warningText !== ""
                        enabled: false
                        x: 8; y: 1; width: 312; height: surfaceTheme.statusHeight - 2
                        color: surfaceTheme.colorFor("overlay"); radius: 5
                        border.color: surfaceTheme.colorFor("criticalFill")
                        Text {
                            anchors.fill: parent; anchors.margins: 4
                            font.family: surface.host.settings.font; font.pixelSize: 14; font.weight: Font.DemiBold
                            fontSizeMode: Text.HorizontalFit; minimumPixelSize: 10
                            verticalAlignment: Text.AlignVCenter; horizontalAlignment: Text.AlignHCenter
                            color: surfaceTheme.colorFor("criticalFill"); textFormat: Text.PlainText
                            text: "Пароль у буфері — вставте щось інше"
                            Accessible.name: parent.warningText
                        }
                    }
                }
            }
        }
        Loader {
            anchors.fill: parent
            active: surface.modalSurface && surface.armed && surface.wanted
            sourceComponent: surface.alarmOpen ? alarmComponent : surface.powerOpen ? powerComponent : surface.switcherOpen ? switcherComponent : surface.shadeOpen ? shadeComponent : dockComponent
            onLoaded: item.forceActiveFocus()
        }
        Component {
            id: alarmComponent
            AlarmRing {theme:surfaceTheme;typeface:surface.host.settings.font;controller:surface.host.programModel;format24:surface.host.timePrefs.format24}
        }
        Component {
            id: dockComponent
            DockOverlay { host: surface.host; theme: surfaceTheme; renderScale: surface.unit * surface.screen.devicePixelRatio }
        }
        Component {
            id: powerComponent
            PowerMenu {
                theme: surfaceTheme; typeface: surface.host.settings.font
                controller: surface.host.settingsModel
                concealed: surface.host.vaultSectionOpen
            }
        }
        Component {
            id: switcherComponent
            AppSwitcher {
                theme: surfaceTheme; typeface: surface.host.settings.font
                controller: surface.host.switcherModel
                concealed: surface.host.vaultSectionOpen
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
                screenshotAvailable: !!surface.host.screenshotModel && !surface.host.vaultSectionOpen
                screenshotBusy: !!surface.host.screenshotModel && surface.host.screenshotModel.busy
                onScreenshotRequested: surface.host.screenshotFromShade()
                switcherAvailable: !!surface.host.switcherModel
                onSwitcherRequested: surface.host.switcherModel.toggle()
                onSettingsRequested: surface.host.openSettingsFromShade()
                onCloseRequested: surface.host.shadeOpen = false
            }
        }
        Loader {
            width: 672; height: surface.bannerHeight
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
