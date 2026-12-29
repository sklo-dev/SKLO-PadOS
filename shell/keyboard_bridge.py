# SPDX-License-Identifier: GPL-2.0-or-later
"""Direct, synchronous GUI-thread input to a registered local QQuickItem."""
from PySide6.QtCore import QObject, QCoreApplication, QEvent, Qt, Slot, Property, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtQuick import QQuickItem
from shiboken6 import isValid
from keyboard_layout import load_layouts,rows,repeat_interval,PURPOSES,normalize_languages,active_language,next_language
from keyboard_preferences import KeyboardPrefs

class KeyboardBridge(QObject):
    languagesChanged=Signal()
    errorChanged=Signal()
    def __init__(self,parent=None,*,home=None):
        super().__init__(parent)
        self._data=load_layouts()
        self._languages=self._data["defaultLanguages"][:]
        self._error=""
        self._prefs=KeyboardPrefs(home,self._languages) if home is not None else None
        if self._prefs is not None:
            try:self._languages=self._prefs.load()
            except (OSError,ValueError,TypeError,RecursionError):self._error="Не вдалося прочитати мови клавіатури"
    @Property("QVariantList",notify=languagesChanged)
    def enabledLanguages(self):return self._languages[:]
    @Property(str,notify=errorChanged)
    def error(self):return self._error
    def _set_error(self,value):
        if value!=self._error:
            self._error=value
            self.errorChanged.emit()
    @Slot(str,bool,result=bool)
    def setLanguage(self,language,enabled):
        if language not in self._data["languages"]:return False
        proposed=[v for v in self._languages if v!=language]
        if enabled:proposed.append(language)
        try:
            proposed=normalize_languages(proposed)
            if proposed!=self._languages:
                if self._prefs is not None:self._prefs.save(proposed)
                self._languages=proposed
                self.languagesChanged.emit()
        except (OSError,ValueError,TypeError):
            self._set_error("Не вдалося зберегти мови; має лишитися хоча б одна")
            return False
        self._set_error("")
        return True
    @Slot(str,str,result=str)
    def activeLanguage(self,purpose,language):
        return active_language(self._data,purpose,language,self._languages)
    @Slot(str,str,result=str)
    def nextLanguage(self,purpose,language):
        return next_language(self._data,purpose,language,self._languages)
    @Property("QVariantMap",constant=True)
    def layouts(self):return self._data
    @Slot(str,str,str,result="QVariantList")
    def keys(self,purpose,language,layer):return rows(self._data,purpose,language,layer,self._languages)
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
        elif action=="cursor":
            code={"←":Qt.Key.Key_Left,"→":Qt.Key.Key_Right,"↑":Qt.Key.Key_Up,"↓":Qt.Key.Key_Down}.get(text)
            if code is None:return False
            text=""
        else:return False
        # Native editing path preserves selection, Unicode deletion, validators,
        # maxLength, textEdited/accepted and undo. No clipboard or global keys.
        event=QKeyEvent(QEvent.Type.KeyPress,int(code),Qt.KeyboardModifier.NoModifier,text)
        QCoreApplication.sendEvent(field,event)
        if (isValid(field) and field.isVisible()
                and field.isEnabled() and field.hasActiveFocus()):
            QCoreApplication.sendEvent(field,QKeyEvent(QEvent.Type.KeyRelease,int(code),Qt.KeyboardModifier.NoModifier,text))
        return event.isAccepted()


def attach_keyboard(view,*,home=None):
    """Used by direct-QML smoke tests and standalone views."""
    bridge=KeyboardBridge(view,home=home)
    view.rootContext().setContextProperty("shellKeyboardBridge",bridge)
    view._sklo_keyboard_bridge=bridge
    return bridge
