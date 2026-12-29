# SPDX-License-Identifier: GPL-2.0-or-later
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'usr/local/sbin'))
from sklo_audio_keys import VolumeEvents

class VolumeKeyTests(unittest.TestCase):
    def test_ring_permissions_order_and_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/'events';root.mkdir();root.chmod(0o755)
            clock = iter(range(1,70))
            events = VolumeEvents(root,lambda:next(clock),os.getuid())
            for i in range(69):
                events.publish('up' if i%2 else 'down')
            path = root/'events.json'
            rows = json.loads(path.read_text())
            self.assertEqual(len(rows),64)
            self.assertEqual([row['seq'] for row in rows],list(range(6,70)))
            self.assertEqual(rows[-1]['op'],'down')
            self.assertEqual(path.stat().st_mode & 0o777,0o644)
            self.assertEqual(list(root.iterdir()),[path])
            root.chmod(0o777)
            with self.assertRaises(OSError):events.publish('up')
            with self.assertRaises(ValueError):events.publish('mute')

    def test_symlink_directory_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp);target = root/'target';target.mkdir();target.chmod(0o755)
            path = root/'link';path.symlink_to(target,target_is_directory=True)
            with self.assertRaises(OSError):VolumeEvents(path,lambda:1,os.getuid()).publish('up')
            self.assertEqual(list(target.iterdir()),[])

    def test_failed_replace_does_not_queue_the_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            directory.chmod(0o755)
            seq = iter((1, 2, 3))
            events = VolumeEvents(directory, lambda: next(seq), os.getuid())
            events.publish('up')
            with patch('sklo_audio_keys.os.replace', side_effect=OSError):
                with self.assertRaises(OSError):
                    events.publish('down')
            journal = directory/'events.json'
            self.assertEqual(json.loads(journal.read_text()), [{'seq': 1, 'op': 'up'}])
            self.assertEqual(list(directory.iterdir()), [journal])
            events.publish('up')
            self.assertEqual(json.loads(journal.read_text()), [{'seq': 1, 'op': 'up'}, {'seq': 3, 'op': 'up'}])
