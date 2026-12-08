# SPDX-License-Identifier: GPL-2.0-or-later
"""Real Qt/QML smoke with a synthetic session; no network or Secret Service."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication, QImage, QColor
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from youtube_model import YoutubeModel
from builtin_programs import TILES
from programs_model import ProgramsModel
from main import load_config

app=QGuiApplication([])
class FakeSession:
    def __init__(self,store,quota):self.cleared=False
    def load(self):return True
    def identity(self,*args,**kwargs):return 'Тестовий канал'
    def browse(self,kind,ident,token,cancel):
        if kind=='subscriptions':return ([dict(id='UCfixture',kind='channel',title='Тест',channel='',thumbnail='',duration='')],'next')
        return ([dict(id='abcdefghijk',kind='video',title='Тестове відео',channel='Канал',thumbnail='',duration='1:00')],'')
    def clear(self):self.cleared=True
    def disconnect(self):self.clear();return ''
    def recent(self,*a):return []

def wait(pred):
    end=time.monotonic()+3
    while not pred():
        assert time.monotonic()<end,'deadline'
        QTest.qWait(20)

def children(item):
    yield item
    for child in item.childItems():yield from children(child)

with TemporaryDirectory() as tmp:
    home=Path(tmp)
    logo=home/'.local/share/sklo-youtube/youtube-logo.png';logo.parent.mkdir(parents=True)
    im=QImage(100,30,QImage.Format.Format_ARGB32);im.fill(QColor('white'));assert im.save(str(logo))
    view=QQuickView();view.resize(768,1024)
    opened=[]
    model=ProgramsModel(view,home=home,sound=False,youtube_factory=lambda parent:YoutubeModel(parent,home=home,store=object(),session_factory=FakeSession,open_browser=lambda url:False,open_url=lambda url:opened.append(url) or True))
    cfg=load_config(Path('config/shell.example.json'))
    live=dict(clock='12:34',date='Середа',tone='day',battery=dict(state='unknown',percent=-1,severity='normal'),wifi=dict(state='unknown',arcs=0),bluetooth='absent')
    view.setInitialProperties(dict(settings=cfg,live=live,screenName='apps',programModel=model,programTiles=list(TILES),asyncAssets=False))
    warnings=[]
    view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
    view.setSource(QUrl.fromLocalFile(str(Path('qml/Main.qml').resolve())))
    assert view.status()==QQuickView.Status.Ready,view.errors()
    root=view.rootObject();view.show()
    def visible(name):return any(i.objectName()==name and i.isVisible() for i in children(root))
    try:
        root.showProgram('sklo-youtube');wait(lambda:visible('youtubeSetup'))
        assert not model.youtube.account
        model.youtube.acceptPrivacy();wait(lambda:visible('youtubeBrowse') and not model.youtube.busy and model.youtube.rows)
        assert model.youtube.rows[0]['kind']=='channel'
        model.youtube.select('channel','UCfixture');wait(lambda:not model.youtube.busy and model.youtube.rows)
        model.youtube.select('video','abcdefghijk');assert opened==['https://www.youtube.com/watch?v=abcdefghijk']
        root.setProperty('live',dict(live,tone='night'));QTest.qWait(300)
        model.youtube.disconnectAccount();wait(lambda:visible('youtubeSetup') and not model.youtube.busy)
        root.closeProgram('apps');wait(lambda:not visible('youtubeProgram'))
        assert model.youtube.rows==[] and model.youtube.account==''
        assert not warnings,warnings
    finally:
        model.stop();view.close()
'''

@unittest.skipUnless(importlib.util.find_spec('PySide6'),'Потрібний PySide6')
class YoutubeQmlTests(unittest.TestCase):
    def test_setup_lists_navigation_cleanup(self):
        result=subprocess.run([sys.executable,'-B','-c',SCRIPT],cwd=SHELL,
            env={**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_QUICK_BACKEND':'software','QT_SCALE_FACTOR':'1','QML_DISABLE_DISK_CACHE':'1'},
            capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn('.qml:',result.stderr)
