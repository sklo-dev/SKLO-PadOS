// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: toggle
    required property var theme
    required property bool checked
    signal toggled()
    implicitWidth:104;implicitHeight:60
    activeFocusOnTab: enabled
    Accessible.role:Accessible.CheckBox
    Accessible.name:"Будильник"
    Accessible.checkable:true
    Accessible.checked:checked
    Accessible.onPressAction:if(enabled)toggled()
    Rectangle {
        anchors.centerIn:parent;width:86;height:46;radius:height/2
        color:toggle.checked?toggle.theme.colorFor("accent"):toggle.theme.colorFor("line")
        border.color:toggle.theme.colorFor("muted");border.width:toggle.activeFocus?2:0
        Rectangle {
            x:toggle.checked?parent.width-width-4:4;y:4;width:38;height:38;radius:width/2
            color:"#FFFFFF"
        }
    }
    TapHandler {onTapped:toggle.toggled()}
    Keys.onPressed:function(e){
        if(e.key===Qt.Key_Space||e.key===Qt.Key_Return||e.key===Qt.Key_Enter){toggle.toggled();e.accepted=true}
    }
}
