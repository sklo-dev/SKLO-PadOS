// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// «Перегляд»: окремий екран на все вікно програми, відкривається з діалогу
// «Відкрити у програмі…». Лише читання; зображення декодує робочий потік.
Rectangle {
    id: viewer
    required property var theme
    required property var controller
    readonly property bool active: !!controller && controller.preview !== ""
    readonly property bool isImage: active && controller.preview === "image"
    readonly property bool ready: !!controller && !controller.busy
    function sizeText(value) {
        const n = Number(value)
        if (n < 1024) return n + " Б"
        if (n < 1048576) return (n / 1024).toFixed(1).replace(".", ",") + " КБ"
        return (n / 1048576).toFixed(1).replace(".", ",") + " МБ"
    }
    color: theme.canvas
    // Натиски не проходять до списку під переглядом.
    MouseArea { anchors.fill: parent }
    TnText {
        objectName: "filesTitle"
        x: 24; y: 16; width: parent.width - 48; height: 34
        theme: viewer.theme; size: 22; weight: Font.Bold
        text: viewer.active ? viewer.controller.previewName : ""
    }
    TnText {
        objectName: "filesDocumentDetails"
        x: 24; y: 52; width: parent.width - 48; height: 24
        theme: viewer.theme; size: 14; color: viewer.theme.inkMuted
        text: viewer.active ? (viewer.isImage ? "Зображення" : "Текст") + " · " +
                              viewer.sizeText(viewer.controller.previewSize) : ""
    }
    Rectangle {
        objectName: "filesDocumentSheet"
        x: 24; y: 88; width: parent.width - 48; height: actions.y - y - 40
        radius: viewer.theme.radiusLarge; color: viewer.theme.surface
        border.color: viewer.theme.border; border.width: 1
        Loader {
            anchors.fill: parent; anchors.margins: 20
            active: viewer.active
            sourceComponent: viewer.isImage ? photoComponent : textComponent
        }
    }
    TnText {
        x: 24; width: parent.width - 48; height: 28; y: actions.y - 34
        theme: viewer.theme; size: 13
        color: viewer.controller && viewer.controller.error ? viewer.theme.danger : viewer.theme.inkMuted
        text: !viewer.controller ? "" : viewer.controller.error || viewer.controller.status ||
              (viewer.controller.busy ? "Завантаження…" : viewer.isImage ? "Масштаб — двома пальцями" : "")
    }
    Row {
        id: actions
        x: 24; y: parent.height - height - 16; spacing: 8; height: 48
        TnButton { visible: viewer.isImage; width: 136; height: 48; theme: viewer.theme; icon: "left"; label: "Попереднє"; enabled: viewer.ready; onClicked: viewer.controller.stepImage(-1) }
        TnButton { visible: viewer.isImage; width: 136; height: 48; theme: viewer.theme; icon: "right"; label: "Наступне"; enabled: viewer.ready; onClicked: viewer.controller.stepImage(1) }
        TnButton { height: 48; theme: viewer.theme; label: "Копіювати шлях"; enabled: viewer.ready; onClicked: viewer.controller.share() }
        TnButton { objectName: "previewPrintButton"; visible: viewer.isImage; height: 48; theme: viewer.theme; icon: "print"; label: "Друк"; enabled: viewer.ready; onClicked: viewer.controller.requestPrint(viewer.controller.previewName) }
        TnButton { objectName: "filesViewerClose"; height: 48; theme: viewer.theme; kind: "alt"; label: "Закрити"; onClicked: viewer.controller.closePreview() }
    }
    Component {
        id: textComponent
        Flickable {
            id: textScroll
            clip: true; contentWidth: width; contentHeight: Math.max(height, document.implicitHeight)
            TextEdit {
                id: document; width: textScroll.width; height: textScroll.contentHeight
                color: viewer.theme.ink; font.family: viewer.theme.fontFamily; font.pixelSize: 18
                readOnly: true; textFormat: TextEdit.PlainText; wrapMode: TextEdit.Wrap
                text: viewer.controller ? viewer.controller.previewText : ""
            }
        }
    }
    Component {
        id: photoComponent
        Item {
            clip: true
            Image {
                id: photo; x: 0; y: 0; width: parent.width; height: parent.height
                source: viewer.controller ? viewer.controller.previewSource : ""
                fillMode: Image.PreserveAspectFit; cache: false; asynchronous: false; smooth: true
                // Розмір дорівнює рамці, тому вихідне положення — завжди нуль.
                onSourceChanged: { scale = 1; x = 0; y = 0 }
                PinchHandler { target: photo; scaleAxis.minimum: 1; scaleAxis.maximum: 4; rotationAxis.enabled: false }
                DragHandler {
                    target: photo.scale > 1.01 ? photo : null
                    property real dx: 0
                    onActiveChanged: {
                        if (active) dx = 0
                        else if (photo.scale <= 1.01 && Math.abs(dx)>100) viewer.controller.stepImage(dx<0 ? 1 : -1)
                    }
                    onActiveTranslationChanged: if (active) dx = activeTranslation.x
                }
            }
        }
    }
}
