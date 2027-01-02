#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Reproducible offline QML captures; all map tiles and services are fixtures."""
import os
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                  QT_SCALE_FACTOR="2", QML_DISABLE_DISK_CACHE="1")
import argparse
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QUrl, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QColor, QFont
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from backend import Cache
from main import Controller
from mercator import tiles


def fixture(cache,lat,lon,z):
    for tile in tiles(lat,lon,z,768,1024):
        key=tile["key"]
        image=QImage(256,256,QImage.Format_RGB32)
        image.fill(QColor("#dedede" if sum(key)%2 else "#d4d4d4"))
        painter=QPainter(image)
        painter.setPen(QColor("#aaaaaa"))
        painter.drawRect(0,0,255,255)
        painter.setPen(QColor("#666666"))
        painter.setFont(QFont("Liberation Sans",15))
        painter.drawText(image.rect(),Qt.AlignCenter,"ФІКСТУРА\n"+"/".join(map(str,key)))
        painter.end()
        data=QByteArray()
        buffer=QBuffer(data)
        buffer.open(QIODevice.WriteOnly)
        assert image.save(buffer,"PNG")
        cache.put(key,bytes(data))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    app=QGuiApplication([])
    app.setDesktopFileName("sklo-location")
    calls=[]
    def service(op,values):
        calls.append((op,values))
        return (False,"ERR location") if op=="show" else (True,"OK")
    def forbidden(*args,**kwargs):
        raise AssertionError("network forbidden in renders")
    def until(pred):
        end=time.monotonic()+5
        while not pred() and time.monotonic()<end:
            QTest.qWait(10)
        assert pred(),"render deadline"
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp, \
            patch("urllib.request.OpenerDirector.open",forbidden):
        cache=Cache(Path(tmp)/"sklo-location/tiles")
        fixture(cache,48,20,5)
        fixture(cache,50.4501,30.5234,13)
        controller=Controller(cache,offline=False,service=service,
                              locator=lambda:(50.4501,30.5234,25),fetcher=forbidden)
        view=QQuickView()
        view.setResizeMode(QQuickView.SizeRootObjectToView)
        view.resize(768,1024)
        view.engine().addImageProvider("tiles",controller.images)
        view.setInitialProperties({"controller":controller})
        warnings=[]
        view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
        view.setSource(QUrl.fromLocalFile(str(ROOT/"qml/Main.qml")))
        assert view.status()==QQuickView.Ready,view.errors()
        view.show()
        def capture(name):
            controller.debounce.stop()
            controller.reload()
            until(lambda:not controller.loading)
            QTest.qWait(100)
            image=view.grabWindow()
            assert (image.width(),image.height())==(1536,2048)
            assert image.save(str(args.output/name))
            assert not warnings,warnings
        try:
            until(lambda:not controller.busy and view.isExposed())
            capture("map-start.png")
            controller.determine()
            until(lambda:not controller.busy and controller.selected)
            capture("map-located.png")
            controller.save()
            until(lambda:not controller.busy and controller.saved)
            capture("map-saved.png")
            assert [op for op,_ in calls]==["show","set"]
        finally:
            controller.close()
            view.close()
    print("3 offline QML renders: 1536×2048")


if __name__=="__main__":
    main()
