# SPDX-License-Identifier: GPL-2.0-or-later
import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
from audio_backend import (AudioController, AudioError, SPEAKER, CONTROL, command,
                           decode_request, graph, parse_volume, read_keys, read_state,
                           send, unavailable, write_state)

USB = 'alsa_output.usb-Apple_adapter.analog-stereo'
BT = 'bluez_output.AA_BB_CC_DD_EE_FF.1'
HDMI = 'alsa_output.platform-hdmi-lpe-audio.stereo'


def make_graph(names, active):
    return [dict(id=20, type='PipeWire:Interface:Metadata', props={'metadata.name':'default'},
                 metadata=[dict(subject=0,key='default.audio.sink',value={'name':active})])] + [
        dict(id=i+30, type='PipeWire:Interface:Node', info={'props':{'media.class':'Audio/Sink',
            'node.name':name,'node.description':name}}) for i,name in enumerate(names)]


class Fake:
    def __init__(self):
        self.names = [SPEAKER, HDMI]
        self.active = SPEAKER
        self.volumes = {SPEAKER:[.5,False], USB:[.25,False], BT:[.75,True]}
        self.calls = []

    def __call__(self,*args):
        self.calls.append(args)
        if args == ('pw-dump',):
            return json.dumps(make_graph(self.names, self.active))
        name = self.names[int(args[2])-30]
        if args[1] == 'set-default':
            self.active = name
        elif args[1] == 'get-volume':
            level, muted = self.volumes[name]
            return f'Volume: {level:.2f}' + (' [MUTED]' if muted else '') + '\n'
        elif args[1] == 'set-volume':
            assert args[4:] == ('--limit','1.0')
            self.volumes[name][0] = float(args[3])
        elif args[1] == 'set-mute':
            self.volumes[name][1] = args[3] == '1'
        else:
            raise AssertionError(args)
        return ''


class AudioTests(unittest.TestCase):
    def setUp(self):
        self.fake = Fake()
        self.model = AudioController(self.fake)

    def test_scale_and_mute(self):
        for level in range(17):
            self.model.apply(command('volume',level))
            self.assertEqual(self.model.sample()['volume'],level)
        self.model.apply(command('mute',True))
        state = self.model.sample()
        self.assertTrue(state['muted'])
        self.assertEqual(state['volume'],16)
        self.model.apply(command('up'))
        self.assertFalse(self.model.sample()['muted'])
        self.assertEqual(self.model.sample()['volume'],16)
        self.model.apply(command('volume',0))
        self.model.apply(command('down'))
        self.assertEqual(self.model.sample()['volume'],0)
        self.assertEqual(parse_volume('Volume: 1.20 [MUTED]'),(16,True))
        for value in ('Volume: nan','Volume: -1','unexpected','Volume: inf'):
            with self.assertRaises(AudioError):
                parse_volume(value)

    def test_outputs_and_per_device_volume(self):
        self.assertEqual([x['name'] for x in self.model.sample()['outputs']],[SPEAKER])
        self.fake.names.append(USB)
        self.assertEqual(self.model.sample()['active'],USB)
        self.model.apply(command('volume',3))
        self.fake.names.append(BT)
        self.assertEqual(self.model.sample()['active'],BT)
        self.assertTrue(self.model.sample()['muted'])
        self.model.apply(command('output',SPEAKER))
        self.assertEqual(self.model.sample()['active'],SPEAKER)
        self.assertEqual(self.model.sample()['volume'],8)
        self.model.apply(command('output',USB))
        self.assertEqual(self.model.sample()['volume'],3)
        self.fake.names.remove(USB)
        self.assertEqual(self.model.sample()['active'],BT)
        self.fake.names.remove(BT)
        self.assertEqual(self.model.sample()['active'],SPEAKER)
        with self.assertRaises(AudioError):
            self.model.apply(command('output',HDMI))

    def test_no_default_or_no_sink(self):
        self.fake.names = [HDMI]
        self.fake.active = HDMI
        self.assertEqual(self.model.sample()['volume'],-1)
        with self.assertRaises(AudioError):
            self.model.apply(command('up'))

    def test_graph_metadata_object_and_string(self):
        data = make_graph([SPEAKER],SPEAKER)
        self.assertEqual(graph(data)[1],SPEAKER)
        data[0]['metadata'][0]['value'] = json.dumps({'name':SPEAKER})
        self.assertEqual(graph(data)[1],SPEAKER)

    def test_commands_validation(self):
        for op,value in [('volume',True),('volume',17),('mute',1),('output','--bad option'),('up',2)]:
            with self.assertRaises(AudioError):
                command(op,value)
        for body,uid in [(b'{"op":"up"}',0),(b'{"op":"up","value":null}',1000),
                         (b'{"op":"volume","value":-1}',1000),(b'['*513,1000)]:
            with self.assertRaises(AudioError):
                decode_request(body,uid,1000)
        self.assertEqual(decode_request(b'{"op":"mute","value":false}',1000,1000),command('mute',False))

    def test_state_atomic_and_socket(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = self.model.sample()
            write_state(root,state)
            self.assertEqual(read_state(root),state)
            self.assertEqual((root/'audio.json').stat().st_mode & 0o777,0o600)
            (root/'audio.json').chmod(0o644)
            self.assertEqual(read_state(root),unavailable())
            with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as receiver:
                receiver.bind(str(root/CONTROL))
                receiver.settimeout(1)
                send('volume',5,root)
                self.assertEqual(json.loads(receiver.recv(512)),command('volume',5))

    def test_event_order_expiry_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'events.json'
            p.write_text(json.dumps([{'seq':1,'op':'up'},{'seq':3_000_000_001,'op':'down'},
                                     {'seq':3_000_000_002,'op':'up'}]))
            p.chmod(0o644)
            now = 4_000_000_000
            self.assertEqual(read_keys(0,now,p,os.getuid()),(3_000_000_002,[command('down'),command('up')]))
            self.assertEqual(read_keys(3_000_000_002,now,p,os.getuid()),(3_000_000_002,[]))
            q = p.with_name('link');q.symlink_to(p)
            self.assertEqual(read_keys(0,now,q,os.getuid()),(0,[]))

if __name__ == '__main__':
    unittest.main()
