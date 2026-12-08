// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Column {
    id: picker
    required property var theme
    required property string typeface
    required property string caption
    property int value: 0
    property int maximum: 59
    width: 190; spacing: 4
    SettingButton {
        width: picker.width; height: 52; theme: picker.theme; typeface: picker.typeface
        label: "+"; filled: true; metric: theme.typeScale.title2
        onClicked: picker.value = (picker.value + 1) % (picker.maximum + 1)
    }
    SettingText {
        width: picker.width; height: 44; theme: picker.theme; typeface: picker.typeface
        text: String(picker.value).padStart(2, "0"); metric: theme.typeScale.largeTitle
        horizontalAlignment: Text.AlignHCenter
    }
    SettingButton {
        width: picker.width; height: 52; theme: picker.theme; typeface: picker.typeface
        label: "−"; filled: true; metric: theme.typeScale.title2
        onClicked: picker.value = (picker.value + picker.maximum) % (picker.maximum + 1)
    }
    SettingText {
        width: picker.width; height: 24; theme: picker.theme; typeface: picker.typeface
        text: picker.caption; role: "muted"; horizontalAlignment: Text.AlignHCenter
    }
}
