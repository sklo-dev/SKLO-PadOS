# SPDX-License-Identifier: GPL-2.0-or-later
"""019 local icon resolution; no installed desktop or Qt required."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app_icons import valid_icon, resolve_icon, icon_sources
from icon_fixtures import SVG, png


class IconTests(unittest.TestCase):
    def test_validate_system_icon_and_absolute_image(self):
        for value in ("google-chrome", "keepassxc", "pcmanfm-qt", "/opt/icon.svg", "/tmp/icon.png"):
            self.assertTrue(valid_icon(value))
        for value in ("../bad", "sub/file.png", "https://example.test/x.svg", "/tmp/../x.svg", "/tmp/x.jpg", "x\n", None):
            self.assertFalse(valid_icon(value))

    def test_resolution_preference_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for size,suffix in (("128x128","png"),("256x256","png"),("scalable","svg")):
                p=root/"icons/hicolor"/size/"apps"/("test."+suffix)
                p.parent.mkdir(parents=True)
                p.write_bytes(SVG if suffix=="svg" else png(int(size.split('x')[0]),int(size.split('x')[0])))
            self.assertTrue(resolve_icon("test",root).endswith("/scalable/apps/test.svg"))
            (root/"icons/hicolor/scalable/apps/test.svg").unlink()
            self.assertTrue(resolve_icon("test",root).endswith("/256x256/apps/test.png"))
            self.assertEqual(resolve_icon("prompt",root),"")
            self.assertEqual(resolve_icon("absent",root),"")
            pix=root/"pixmaps"/"other.svg"
            pix.parent.mkdir()
            pix.write_bytes(SVG)
            self.assertEqual(resolve_icon("other",root),pix.as_uri())
            self.assertEqual(resolve_icon(str(pix),root),pix.as_uri())
            pix.write_bytes(SVG.ljust(512*1024,b" "))
            self.assertEqual(resolve_icon("other",root),pix.as_uri())
            pix.write_bytes(SVG.ljust(512*1024+1,b" "))
            self.assertEqual(resolve_icon("other",root),"")
            self.assertEqual(resolve_icon(str(pix),root),"")

    def test_config_resolution_only_configured_icons(self):
        config = {"apps": [{"icon": "prompt"}], "dock": {"apps": [{"icon": "folder"}]}}
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            runtime = base / "runtime"
            runtime.mkdir(mode=0o700)
            with patch.dict("os.environ", {"XDG_RUNTIME_DIR": str(runtime)}):
                self.assertEqual(icon_sources(config, root=base / "share", home=base / "home"), {})

    def test_config_accepts_real_icon_names(self):
        from main import load_config, validate_config, HERE
        for value in ("google-chrome", "keepassxc", "pcmanfm-qt", "/opt/icon.svg"):
            cfg=load_config(HERE/"config/shell.example.json")
            cfg["apps"][0]["icon"]=value
            self.assertEqual(validate_config(cfg)["apps"][0]["icon"],value)
