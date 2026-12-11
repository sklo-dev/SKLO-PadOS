// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Rectangle {
    id: thumbnail
    objectName: "screenshotThumbnail"
    width: 184; height: 248; radius: 12
    required property var theme
    required property string typeface
    required property var controller
    signal openRequested(string path)
    color: theme.colorFor("card")
    border.width: 2; border.color: theme.colorFor("line")
    clip: true
    Image {
        anchors.fill: parent; anchors.margins: 5
        visible: thumbnail.controller && !!thumbnail.controller.filePath
        source: thumbnail.controller ? thumbnail.controller.thumbnail : ""
        fillMode: Image.PreserveAspectFit
        sourceSize.width: 184; sourceSize.height: 248
        asynchronous: true; cache: false
    }
    SettingText {
        anchors.fill: parent; anchors.margins: 10
        theme: thumbnail.theme; typeface: thumbnail.typeface
        visible: thumbnail.controller && !!thumbnail.controller.error
        text: thumbnail.controller ? thumbnail.controller.error : ""
        horizontalAlignment: Text.AlignHCenter
    }
    MouseArea {
        anchors.fill: parent
        preventStealing: true
        propagateComposedEvents: false
        property real startX
        property real startY
        onPressed: function(m) { startX=m.x; startY=m.y }
        onReleased: function(m) {
            if (!thumbnail.controller) return
            if (Math.abs(m.x-startX)>35) thumbnail.controller.dismiss()
            else if (Math.abs(m.y-startY)<25 && Math.abs(m.x-startX)<25 &&
                     m.x>=0 && m.x<width && m.y>=0 && m.y<height) {
                if (thumbnail.controller.filePath)
                    thumbnail.openRequested(thumbnail.controller.filePath)
                else thumbnail.controller.dismiss()
            }
        }
    }
}
