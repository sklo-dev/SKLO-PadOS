# SPDX-License-Identifier: GPL-2.0-or-later
"""Direct, synchronous GUI-thread input to a registered local QQuickItem."""
from PySide6.QtCore import QObject, QCoreApplication, QEvent, Qt, Slot, Property
from PySide6.QtGui import QKeyEvent
from PySide6.QtQuick import QQuickItem
from shiboken6 import isValid
from keyboard_layout import load_layouts,rows,repeat_interval,PURPOSES

class KeyboardBridge(QObject):
    def __init__(self,parent=None):
        super().__init__(parent)
        self._data=load_layouts()
    @Property("QVariantMap",constant=True)
    def layouts(self):return self._data
    @Slot(str,str,str,result="QVariantList")
    def keys(self,purpose,language,layer):return rows(self._data,purpose,language,layer)
    @Slot(int,result=int)
    def repeatInterval(self,count):return repeat_interval(count)
    @Slot(QObject)
    def disableIme(self,field):
        # The local editor still accepts physical key events; it no longer
        # advertises a Wayland text-input context to an external input method.
        if isinstance(field,QQuickItem) and isValid(field) and field.property("keyboardPurpose") in PURPOSES:
            field.setFlag(QQuickItem.Flag.ItemAcceptsInputMethod,False)
    @Slot(QObject,str,str,result=bool)
    def send(self,field,action,text):
        # No field.window() here: in PySide 6.8 it creates a second wrapper for the
        # Python-owned QQuickView and dropping it invalidates the view root's
        # wrapper (main.py keeps `root`). The bridge is a per-view context
        # property, so only items of this view can reach it.
        if (not isinstance(field,QQuickItem) or not isValid(field) or field.property("keyboardPurpose") not in PURPOSES
                or not field.isVisible() or not field.isEnabled()
                or not field.hasActiveFocus() or field.property("readOnly")):return False
        if action=="text":
            if not text or len(text)>16 or not all(c.isprintable() for c in text):return False
            code=Qt.Key.Key_unknown
        elif action=="backspace":code,text=Qt.Key.Key_Backspace,""
        elif action=="enter":code,text=Qt.Key.Key_Return,"\r"
        else:return False
        # Native editing path preserves selection, Unicode deletion, validators,
        # maxLength, textEdited/accepted and undo. No clipboard or global keys.
        event=QKeyEvent(QEvent.Type.KeyPress,int(code),Qt.KeyboardModifier.NoModifier,text)
        QCoreApplication.sendEvent(field,event)
        if (isValid(field) and field.isVisible()
                and field.isEnabled() and field.hasActiveFocus()):
            QCoreApplication.sendEvent(field,QKeyEvent(QEvent.Type.KeyRelease,int(code),Qt.KeyboardModifier.NoModifier,text))
        return event.isAccepted()


def attach_keyboard(view):
    """Used by direct-QML smoke tests and standalone views."""
    bridge=KeyboardBridge(view)
    view.rootContext().setContextProperty("shellKeyboardBridge",bridge)
    view._sklo_keyboard_bridge=bridge
    return bridge
