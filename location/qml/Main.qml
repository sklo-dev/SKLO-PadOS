// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: root
    width: 768; height: 1024
    required property var controller
    readonly property var state: controller.state
    readonly property real unit: Math.min(width/768,height/1024)
    function resize() { controller.resizeMap(width,height) }
    onWidthChanged: resize()
    onHeightChanged: resize()
    Component.onCompleted: resize()
    Rectangle { anchors.fill: parent; color: "#DCE7E5" }
    Item {
        anchors.fill: parent
        clip: true
        Repeater {
            model: root.controller.tileModel
            Rectangle {
                required property real tileX
                required property real tileY
                required property string tileSource
                x: tileX; y: tileY
                width: 256; height: 256
                color: "#D9E3E1"; border.color: "#C9D6D4"; border.width: 1
                Image {
                    anchors.fill: parent
                    source: tileSource
                    asynchronous: false; cache: false
                    fillMode: Image.Stretch
                }
            }
        }
        DragHandler {
            id: panHandler
            target: null
            enabled: root.state.selected && !root.state.busy && !root.state.confirm
            property point previous: Qt.point(0,0)
            onActiveChanged: previous = Qt.point(0,0)
            onActiveTranslationChanged: {
                if (active) {
                    root.controller.pan(activeTranslation.x-previous.x,activeTranslation.y-previous.y)
                    previous=activeTranslation
                }
            }
        }
    }
    // Marker is anchored to the full map viewport, never to a tile.
    Item {
        anchors.centerIn: parent
        width: 56*root.unit; height: width
        Rectangle { anchors.centerIn: parent; width: parent.width; height: width; radius: width/2; color: "#30FFFFFF"; border.color: "#176353"; border.width: 3*root.unit }
        Rectangle { anchors.centerIn: parent; width: parent.width+16*root.unit; height: 3*root.unit; color: "#176353" }
        Rectangle { anchors.centerIn: parent; height: parent.height+16*root.unit; width: 3*root.unit; color: "#176353" }
        Rectangle { anchors.centerIn: parent; width: 8*root.unit; height: width; radius: width/2; color: "#176353" }
    }
    Rectangle {
        x: 20*root.unit; y: 20*root.unit
        width: 320*root.unit; height: 68*root.unit; radius: 20*root.unit
        color: "#F2FAFCFC"; border.color: "#CBD6DB"
        Text { anchors.centerIn: parent; text: "Місцезнаходження"; font.family: "Liberation Sans"; font.pixelSize: 26*root.unit; font.bold: true; color: "#14213A" }
    }
    Column {
        anchors.right: parent.right; anchors.top: parent.top
        anchors.margins: 20*root.unit; spacing: 10*root.unit
        ActionButton { width: 68*root.unit; height: width; label: "+"; size: 32*root.unit; enabled: root.state.selected && !root.state.busy && root.state.zoom<18; onClicked: root.controller.zoomBy(1) }
        ActionButton { width: 68*root.unit; height: width; label: "−"; size: 32*root.unit; enabled: root.state.selected && !root.state.busy && root.state.zoom>10; onClicked: root.controller.zoomBy(-1) }
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: "z "+root.state.zoom; font.pixelSize: 16*root.unit; color: "#14213A" }
    }
    Rectangle {
        id: panel
        MouseArea { anchors.fill: parent; preventStealing: true }
        x: 16*root.unit; width: root.width-32*root.unit
        anchors.bottom: parent.bottom; anchors.bottomMargin: 16*root.unit
        height: 248*root.unit; radius: 24*root.unit
        color: "#F5FAFCFC"; border.color: "#CBD6DB"
        Column {
            anchors.fill: parent; anchors.margins: 18*root.unit
            spacing: 10*root.unit
            Text { text: "Мітка  ·  "+root.state.lat+"°,  "+root.state.lon+"°"; font.family: "Liberation Sans"; font.pixelSize: 23*root.unit; font.bold: true; color: "#14213A" }
            Text {
                width: parent.width; height: 43*root.unit
                text: root.state.status + (root.state.tileError ? " · Не всі плитки доступні" : "")
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                maximumLineCount: 2; elide: Text.ElideRight; clip: true
                font.family: "Liberation Sans"; font.pixelSize: 17*root.unit; color: "#49596B"
            }
            Row {
                width: parent.width; spacing: 10*root.unit
                ActionButton { width: (parent.width-parent.spacing)/2; height: 53*root.unit; label: "Визначити"; size: 22*root.unit; enabled: !root.state.busy; onClicked: root.controller.determine() }
                ActionButton { width: (parent.width-parent.spacing)/2; height: 53*root.unit; label: "Зберегти"; size: 22*root.unit; accent: true; enabled: root.state.selected && !root.state.busy; onClicked: root.controller.save() }
            }
            Row {
                width: parent.width; spacing: 10*root.unit
                ActionButton { width: (parent.width-parent.spacing)/2; height: 53*root.unit; label: "Забути місце"; size: 20*root.unit; enabled: root.state.saved && !root.state.busy; onClicked: root.controller.askClear() }
                ActionButton { width: (parent.width-parent.spacing)/2; height: 53*root.unit; label: "Закрити"; size: 20*root.unit; onClicked: { root.controller.close(); Qt.quit() } }
            }
        }
    }
    Rectangle {
        anchors.bottom: panel.top; anchors.right: parent.right
        anchors.rightMargin: 18*root.unit; anchors.bottomMargin: 8*root.unit
        width: attribution.implicitWidth+20*root.unit; height: 30*root.unit
        radius: 8*root.unit; color: "#F5FAFCFC"
        Text { id: attribution; anchors.centerIn: parent; text: "© OpenStreetMap contributors"; font.pixelSize: 16*root.unit; color: "#14213A" }
    }
    Loader {
        active: root.state.busy || root.state.loading
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top; anchors.topMargin: 24*root.unit
        width: 40*root.unit; height: width
        sourceComponent: WaitIndicator {}
    }
    Rectangle {
        anchors.fill: parent; color: "#770A1723"; visible: root.state.confirm
        MouseArea { anchors.fill: parent }
        Rectangle {
            anchors.centerIn: parent; width: Math.min(parent.width-40*root.unit,550*root.unit); height: 200*root.unit
            radius: 24*root.unit; color: "#FAFCFC"; border.color: "#CBD6DB"
            Text { anchors.top: parent.top; anchors.topMargin: 24*root.unit; anchors.horizontalCenter: parent.horizontalCenter; text: "Забути збережене місце?"; font.pixelSize: 24*root.unit; color: "#14213A" }
            Row {
                anchors.bottom: parent.bottom; anchors.bottomMargin: 24*root.unit; anchors.horizontalCenter: parent.horizontalCenter; spacing: 12*root.unit
                ActionButton { width: 220*root.unit; height: 60*root.unit; label: "Скасувати"; size: 20*root.unit; onClicked: root.controller.clearChoice(false) }
                ActionButton { width: 220*root.unit; height: 60*root.unit; label: "Забути"; size: 20*root.unit; accent: true; onClicked: root.controller.clearChoice(true) }
            }
        }
    }
}
