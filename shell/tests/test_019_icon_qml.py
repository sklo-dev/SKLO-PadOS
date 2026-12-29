# SPDX-License-Identifier: GPL-2.0-or-later
"""Test the actual Qt raster size and local image fallback (offscreen)."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
from pathlib import Path
import tempfile
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication, QImage, QColor
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
app=QGuiApplication([])
with tempfile.TemporaryDirectory() as tmp:
    path=Path(tmp)/"icon.png"
    img=QImage(256,256,QImage.Format.Format_ARGB32)
    img.fill(QColor("#00aa55"))
    assert img.save(str(path))
    view=QQuickView()
    view.setInitialProperties({"tileSize":76,"corner":17.024,"tileKind":"app",
                               "tileData":{"name":"Local","icon":"local-icon","color":"#243546"},
                               "renderScale":2,"externalSource":QUrl.fromLocalFile(str(path)).toString()})
    view.setSource(QUrl.fromLocalFile(str(Path.cwd()/"qml/AppTile.qml")))
    assert view.status()==QQuickView.Status.Ready,view.errors()
    root=view.rootObject()
    view.show()
    def items(parent):
        yield parent
        for child in parent.childItems(): yield from items(child)
    icon=next(i for i in items(root) if i.objectName()=="systemAppIcon")
    assert icon.property("asynchronous")
    for _ in range(50):
        if icon.isVisible():break
        QTest.qWait(20)
    assert icon.isVisible()
    size=icon.property("sourceSize")
    assert size.width()==size.height()==119,size
    root.setProperty("asyncAssets",False)
    assert not icon.property("asynchronous")
    root.setProperty("externalSource","")
    QTest.qWait(40)
    assert not icon.isVisible()
    assert root.property("builtinIcon")=="prompt"
    view.close()
'''

@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class IconQmlTests(unittest.TestCase):
    def test_scaled_local_image_and_fallback(self):
        result=subprocess.run([sys.executable,"-B","-c",SCRIPT],cwd=SHELL,
          env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
               "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1"},
          capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
