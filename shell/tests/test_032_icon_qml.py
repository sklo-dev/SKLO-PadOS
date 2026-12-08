# SPDX-License-Identifier: GPL-2.0-or-later
"""Real Main.qml offscreen: shared app, Dock and switcher icons, day/night."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
from pathlib import Path
import tempfile
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication, QImage, QColor
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE, load_config
from builtin_programs import TILES
from switcher_policy import switcher_rows
app = QGuiApplication([])
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)/"local.png"
    img = QImage(256,128,QImage.Format.Format_ARGB32)
    img.fill(QColor("#00AA55")); assert img.save(str(path))
    cfg = load_config(HERE/"config/shell.example.json")
    item = cfg["apps"][0]
    source = QUrl.fromLocalFile(str(path)).toString()
    live = {"clock":"12:34","date":"Субота, 5 грудня","tone":"night",
            "today":{"day":"5","month":"Грудень","weekday":"Субота"},
            "battery":{"state":"battery","percent":84,"severity":"normal"},
            "wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":11}
    for tone in ("night","day"):
        view = QQuickView(); view.resize(1536,2048)
        view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        warnings = []
        view.engine().warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        view.setInitialProperties(dict(settings=cfg,live={**live,"tone":tone},screenName="apps",
            programTiles=list(TILES),asyncAssets=False,iconSources={"app:"+item["app_id"]:source}))
        view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
        assert view.status()==QQuickView.Status.Ready, view.errors()
        root=view.rootObject();view.show(); QTest.qWait(250)
        def items(parent):
            yield parent
            for child in parent.childItems(): yield from items(child)
        def named(name):return [i for i in items(root) if i.objectName()==name]
        def tile_id(tile):
            data = tile.property("tileData")
            if hasattr(data, "toVariant"): data = data.toVariant()
            return data["app_id"]
        tiles=[i for name in ("appTile","dockAppTile") for i in named(name)
               if tile_id(i)==item["app_id"]]
        assert len(tiles)==2, len(tiles)
        for tile in tiles:
            icon=next(i for i in items(tile) if i.objectName()=="systemAppIcon")
            assert icon.isVisible(), icon.property("status")
            assert tile.property("externalSource")==source
            assert tile.property("tileBackground").name().upper()=="#F6F7F9"
            assert icon.property("paintedWidth")>icon.property("paintedHeight")
        assert {i.property("builtinIcon") for i in named("appTile")} >= {"gear","sklo-notes","sklo-calculator","sklo-clock","folder","prompt"}
        root.setProperty("iconSources", {}); QTest.qWait(80)
        for tile in tiles:
            assert tile.property("externalSource")==""
            assert tile.property("builtinIcon")=="prompt"
            assert any(i.property("artwork")=="tile-prompt" and i.isVisible() for i in items(tile) if i.objectName()=="svgAsset")
        frame=view.grabWindow(); assert (frame.width(),frame.height())==(1536,2048)
        ident = item["app_id"]
        rows = switcher_rows({"type":"root","nodes":[{"type":"con","id":11,
            "app_id":ident,"pid":999999}]}, {ident:{**item,"fallback_icon":"sklo-video"}}, Path(tmp))
        assert len(rows)==1 and rows[0]["fallback_icon"]=="sklo-video", rows
        root.setProperty("iconSources", {"app:"+ident:source})
        root.setProperty("switcherModel", {"opened":True,"rows":rows,"busy":False,"error":""})
        QTest.qWait(80)
        switcher = named("appSwitcher")[0]
        icon = next(i for i in items(switcher) if i.objectName()=="systemAppIcon")
        tile = icon.parentItem()
        assert icon.isVisible() and tile.property("externalSource")==source
        root.setProperty("iconSources", {})
        QTest.qWait(80)
        assert tile.property("builtinIcon")=="sklo-video" and not icon.isVisible()
        assert any(i.property("artwork")=="tile-sklo-video" and i.isVisible()
                   for i in items(tile) if i.objectName()=="svgAsset")
        assert not warnings,warnings
        view.close();root=None;view.deleteLater();QTest.qWait(30)
'''

@unittest.skipUnless(importlib.util.find_spec('PySide6'),'Потрібний PySide6')
class IconsQmlTests(unittest.TestCase):
    def test_menu_dock_switcher_shared_local_source_and_fallback(self):
        result=subprocess.run([sys.executable,'-B','-c',SCRIPT],cwd=SHELL,
            env={**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_QUICK_BACKEND':'software',
                 'QT_SCALE_FACTOR':'1','QML_DISABLE_DISK_CACHE':'1'},
            capture_output=True,text=True,timeout=45)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn('.qml:',result.stderr)

if __name__ == '__main__':
    unittest.main()
