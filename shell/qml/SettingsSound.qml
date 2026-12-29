// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// «Звук»: гучність, «Без звуку» та вихід (два останні — лише з PipeWire).
Item {
    id: page
    required property var theme
    property var controller: null
    property bool busy: false
    Rectangle {
        id: levelCard
        width: parent.width; height: slider.height+28
        radius: page.theme.radiusLarge
        color: page.theme.surface
        border.width: 1; border.color: page.theme.border
        VolumeSlider {
            id: slider
            x: 16; y: 14; width: parent.width-32
            theme: page.theme; level: page.controller ? page.controller.volume : -1
            muted: !!page.controller && page.controller.audioEnabled && page.controller.muted
            enabled: !!page.controller && !page.busy
            onCommitted: function(value) { page.controller.setVolume(value) }
        }
    }
    Loader {
        active: !!page.controller && page.controller.audioEnabled
        y: levelCard.height+12; width: parent.width; height: parent.height-y
        sourceComponent: Item {
            Rectangle {
                objectName: "audioMute"
                width: parent.width; height: 60
                radius: page.theme.radiusLarge
                color: muteTap.pressed ? page.theme.accentSoft : page.theme.surface
                border.width: 1; border.color: activeFocus ? page.theme.accent : page.theme.border
                enabled: page.controller.volume >= 0
                opacity: enabled ? 1 : .45
                activeFocusOnTab: enabled
                function toggle() { page.controller.setMute(!page.controller.muted) }
                TnText {
                    x: 18; width: parent.width-120; height: parent.height
                    theme: page.theme; size: 17; weight: Font.DemiBold
                    text: page.controller.muted ? "Без звуку · увімкнено" : "Без звуку · вимкнено"
                }
                Rectangle {
                    x: parent.width-72; anchors.verticalCenter: parent.verticalCenter
                    width: 54; height: 32; radius: 16
                    color: page.controller.muted ? page.theme.accent : page.theme.surfaceAlt
                    border.width: 1; border.color: page.controller.muted ? page.theme.accent : page.theme.borderStrong
                    Rectangle {
                        x: page.controller.muted ? 26 : 4; y: 4; width: 24; height: 24; radius: 12
                        color: page.controller.muted ? page.theme.accentInk : page.theme.ink
                    }
                }
                TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; id: muteTap; onTapped: parent.toggle() }
                Keys.onPressed: function(event) {
                    if (event.key===Qt.Key_Return || event.key===Qt.Key_Enter || event.key===Qt.Key_Space) {
                        toggle(); event.accepted=true
                    }
                }
                Accessible.role: Accessible.CheckBox
                Accessible.name: "Без звуку"
                Accessible.checked: page.controller.muted
            }
            TnText {
                x: 8; y: 72; height: 28
                theme: page.theme; size: 14; weight: Font.DemiBold; color: page.theme.inkMuted
                text: "Вихід звуку"
            }
            ListView {
                objectName: "audioOutputList"
                y: 108; width: parent.width; height: Math.max(0,parent.height-108)
                clip: true; spacing: 8
                boundsBehavior: Flickable.StopAtBounds
                model: page.controller.audioOutputs
                delegate: TnButton {
                    required property var modelData
                    readonly property bool current: page.controller.audioActive === modelData.name
                    width: ListView.view ? ListView.view.width : 0; height: 60
                    theme: page.theme; kind: current ? "soft" : "surface"; size: 16
                    label: (current ? "✓  " : "") + modelData.label
                    elide: Text.ElideRight
                    onClicked: page.controller.setOutput(modelData.name)
                    Accessible.role: Accessible.RadioButton
                    Accessible.checked: current
                }
            }
        }
    }
}
