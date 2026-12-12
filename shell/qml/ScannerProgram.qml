// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: page
    objectName: "scannerProgram"
    required property var theme
    required property string typeface
    required property var controller
    property int scannerIndex: 0
    property int dpi: 300
    property string mode: "Color"
    property string format: "PDF"
    readonly property bool ready: !controller.busy
    Flickable {
        anchors.fill: parent; clip: true; contentWidth: width; contentHeight: body.height
        boundsBehavior: Flickable.StopAtBounds
        Column {
            id: body
            width: parent.width; spacing: 12
            SettingText { width: parent.width; height: 54; theme: page.theme; typeface: page.typeface; text: "Сканування зі скла Canon · без автоподавача" }
            Repeater {
                model: page.controller.scanners
                delegate: SettingButton {
                    required property var modelData
                    required property int index
                    width: body.width; height: 52; theme: page.theme; typeface: page.typeface
                    label: modelData.name; filled: index===page.scannerIndex; enabled: page.ready
                    onClicked: page.scannerIndex=index
                }
            }
            SettingButton {
                width: parent.width; height: 48; theme: page.theme; typeface: page.typeface
                label: "Знайти сканер"; enabled: page.ready
                onClicked: {page.scannerIndex=0;page.controller.discover()}
            }
            Row {
                width: parent.width; height: 48; spacing: 8
                SettingText { width: 176; height: 48; theme: page.theme; typeface: page.typeface; text: "Роздільність" }
                Repeater {
                    model: [150,300,600]
                    delegate: SettingButton {
                        required property int modelData
                        width: 130; height: 48; theme: page.theme; typeface: page.typeface
                        label: String(modelData)+" dpi"; filled: page.dpi===modelData; enabled: page.ready
                        onClicked: page.dpi=modelData
                    }
                }
            }
            Row {
                width: parent.width; height: 48; spacing: 8
                SettingButton { width: 200; height: 48; theme: page.theme; typeface: page.typeface; label:"Кольоровий"; filled:page.mode==="Color"; enabled:page.ready; onClicked:page.mode="Color" }
                SettingButton { width: 200; height: 48; theme: page.theme; typeface: page.typeface; label:"Сірий"; filled:page.mode==="Gray"; enabled:page.ready; onClicked:page.mode="Gray" }
            }
            SettingText {
                width: parent.width; height: 54; theme: page.theme; typeface: page.typeface; role: "muted"
                visible: page.dpi===600; text: "600 dpi потребує більше пам’яті й часу. Скануйте по одній сторінці."
            }
            Row {
                width: parent.width; height: 52; spacing: 8
                SettingButton {
                    width: 300; height: 52; theme: page.theme; typeface: page.typeface; filled: true
                    label: page.controller.count ? "Сканувати ще сторінку" : "Сканувати"
                    enabled: page.ready && page.scannerIndex<page.controller.scanners.length
                    onClicked: page.controller.scan(page.scannerIndex,page.dpi,page.mode)
                }
                SettingButton {
                    width: 220; height: 52; theme: page.theme; typeface: page.typeface; label:"Скасувати"
                    enabled: page.controller.busy; onClicked:page.controller.abort()
                }
            }
            Rectangle {
                width: parent.width; height: 282; radius: 12
                color: page.theme.colorFor("overlay"); visible: page.controller.count>0
                Image {
                    anchors.fill: parent; anchors.margins: 8
                    source: page.controller.preview; sourceSize.width: 360; sourceSize.height: 520
                    fillMode: Image.PreserveAspectFit; asynchronous: true; cache: false
                }
            }
            Row {
                width: parent.width; height: 48; spacing: 8; visible: page.controller.count>0
                SettingText { width: 200; height: 48; theme: page.theme; typeface: page.typeface; text:"Сторінок: "+page.controller.count }
                SettingButton { width: 260; height: 48; theme: page.theme; typeface: page.typeface; label:"Видалити останню"; enabled:page.ready; onClicked:page.controller.removeLast() }
            }
            Row {
                width: parent.width; height: 48; spacing: 8; visible: page.controller.count>0
                SettingButton { width: 130; height: 48; theme: page.theme; typeface: page.typeface; label:"PDF"; filled:page.format==="PDF" || page.controller.count>1; enabled:page.ready; onClicked:page.format="PDF" }
                SettingButton { width: 130; height: 48; theme: page.theme; typeface: page.typeface; label:"JPEG"; filled:page.format==="JPEG" && page.controller.count===1; enabled:page.ready && page.controller.count===1; onClicked:page.format="JPEG" }
                SettingButton { width: 200; height: 48; theme: page.theme; typeface: page.typeface; label:"Зберегти"; filled:true; enabled:page.ready; onClicked:page.controller.save(page.controller.count>1?"PDF":page.format) }
            }
            SettingButton {
                width: parent.width; height: 48; theme: page.theme; typeface: page.typeface
                visible: !!page.controller.result; enabled:page.ready; label:"Відкрити у Файлах"; onClicked:page.controller.openResult()
            }
            SettingText {
                width: parent.width; height: 60; theme: page.theme; typeface: page.typeface; role:"muted"
                text: page.controller.busy ? "Виконується…" : page.controller.message
            }
        }
    }
}
