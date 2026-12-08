# SPDX-License-Identifier: GPL-2.0-or-later
"""PipeWire 1.4 / WirePlumber 0.5 control, without Qt or privileged access."""
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import tempfile

RUNTIME = Path('/run/sklo-shell')
STATE = 'audio.json'
CONTROL = 'audio-control.sock'
SPEAKER = 'alsa_output.platform-cht-bsw-rt5659.HiFi__Speaker__sink'
MAX_OUTPUTS = 32
KEY_EVENTS = Path('/run/sklo-audio-keys/events.json')


class AudioError(Exception):
    pass


def unavailable(error='Звук недоступний'):
    return dict(volume=-1, muted=False, outputs=[], active='', error=error)


def valid_name(value):
    return (type(value) is str and 0 < len(value) <= 256 and
            re.fullmatch(r'[A-Za-z0-9_.:+-]+', value) is not None)


def parse_volume(text):
    match = re.fullmatch(r'Volume: (\d{1,3}(?:\.\d{1,8})?)( \[MUTED\])?\s*', text)
    if not match:
        raise AudioError('Некоректна відповідь wpctl')
    value = float(match[1])
    return min(16, int(value * 16 + 0.5)), bool(match[2])


def graph(data):
    """Return supported physical sinks and the actual default from pw-dump."""
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise AudioError('Некоректний граф PipeWire')
    outputs, active = {}, ''
    devices = {item.get('id'): (item.get('info') or {}).get('props', {})
               for item in data if item.get('type') == 'PipeWire:Interface:Device'}
    for item in data:
        info = item.get('info') or {}
        props = info.get('props', {})
        if item.get('type') == 'PipeWire:Interface:Metadata' and item.get('props', props).get('metadata.name') == 'default':
            for entry in item.get('metadata', []):
                if entry.get('subject') == 0 and entry.get('key') == 'default.audio.sink':
                    value = entry.get('value')
                    if isinstance(value, str):
                        value = json.loads(value)
                    if isinstance(value, dict) and valid_name(value.get('name')):
                        active = value['name']
        if item.get('type') != 'PipeWire:Interface:Node' or props.get('media.class') != 'Audio/Sink':
            continue
        name, ident = props.get('node.name'), item.get('id')
        if not valid_name(name) or type(ident) is not int or ident <= 0:
            continue
        device_id = props.get('device.id')
        dev = devices.get(device_id, devices.get(int(device_id), {}) if str(device_id).isdigit() else {})
        if name == SPEAKER:
            kind, label = 'speaker', 'Динаміки'
        elif name.startswith('bluez_output.'):
            kind, label = 'bluetooth', 'Bluetooth'
        elif name.startswith('alsa_output.usb-') or dev.get('device.bus') == 'usb':
            kind, label = 'usb', 'USB'
        else:
            continue
        if kind != 'speaker':
            detail = props.get('node.description') or dev.get('device.description') or name
            label += ' · ' + ''.join(c for c in str(detail) if c.isprintable())[:100]
        outputs[name] = dict(id=ident, name=name, label=label, kind=kind)
    if len(outputs) > MAX_OUTPUTS:
        raise AudioError('Забагато звукових виходів')
    return outputs, active


def command(kind, value=None):
    if kind in ('up', 'down') and value is None:
        return {'op': kind}
    if kind == 'volume' and type(value) is int and 0 <= value <= 16:
        return {'op': kind, 'value': value}
    if kind == 'mute' and type(value) is bool:
        return {'op': kind, 'value': value}
    if kind == 'output' and valid_name(value):
        return {'op': kind, 'value': value}
    raise AudioError('Некоректна дія зі звуком')


def decode_request(data, uid, owner):
    if len(data) > 512 or uid != owner:
        raise AudioError('Некоректний відправник')
    try:
        req = json.loads(data)
        op = req['op']
        result = command(op, req.get('value'))
        if result != req:
            raise ValueError
        return result
    except (ValueError, KeyError, TypeError, RecursionError, AttributeError):
        raise AudioError('Некоректний запит') from None


def read_keys(since, now, path=KEY_EVENTS, owner=0):
    """Root publishes a bounded, ordered ring. Never replay keys after a restart/sleep."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != owner or stat.S_IMODE(info.st_mode) != 0o644:
                raise ValueError
            data = stream.read(8193)
        if len(data) > 8192:
            raise ValueError
        rows = json.loads(data)
        if type(rows) is not list or len(rows) > 64:
            raise ValueError
        previous, events = -1, []
        for row in rows:
            if (type(row) is not dict or set(row) != {'seq','op'} or
                    type(row['seq']) is not int or not previous < row['seq'] <= now or
                    row['op'] not in ('up','down')):
                raise ValueError
            previous = row['seq']
            if previous > since and now - previous <= 3_000_000_000:
                events.append({'op':row['op']})
        return max(since, previous), events
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return since, []


def send(kind, value=None, runtime=RUNTIME):
    payload = json.dumps(command(kind, value), separators=(',', ':')).encode()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_NONBLOCK) as sock:
            sock.sendto(payload, str(Path(runtime) / CONTROL))
    except OSError:
        raise AudioError('Служба звуку недоступна') from None


def read_state(runtime=RUNTIME):
    try:
        fd = os.open(Path(runtime) / STATE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
                raise ValueError
            data = stream.read(16385)
        if len(data) > 16384:
            raise ValueError
        obj = json.loads(data)
        if (type(obj) is not dict or set(obj) != set(unavailable()) or
                type(obj['volume']) is not int or not -1 <= obj['volume'] <= 16 or
                type(obj['muted']) is not bool or type(obj['error']) is not str or
                len(obj['error']) > 200 or type(obj['outputs']) is not list or
                len(obj['outputs']) > MAX_OUTPUTS):
            raise ValueError
        names = set()
        for row in obj['outputs']:
            if (type(row) is not dict or set(row) != {'name','label','kind'} or
                    not valid_name(row['name']) or row['name'] in names or
                    row['kind'] not in ('speaker','usb','bluetooth') or
                    type(row['label']) is not str or not 0 < len(row['label']) <= 128):
                raise ValueError
            names.add(row['name'])
        if (type(obj['active']) is not str or (obj['active'] and obj['active'] not in names) or
                (obj['volume'] >= 0 and not obj['active'])):
            raise ValueError
        return obj
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return unavailable()


def write_state(runtime, state):
    fd, path = tempfile.mkstemp(prefix='.audio-', dir=runtime)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(state, stream, ensure_ascii=False, separators=(',', ':'))
        os.replace(path, Path(runtime) / STATE)
    finally:
        if os.path.exists(path):
            os.unlink(path)


class AudioController:
    def __init__(self, run=None):
        self.run = run or self._run
        self.previous = set()
        self.selected = ''

    @staticmethod
    def _run(*args):
        try:
            result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=1.5, check=True,
                                    env={**os.environ, 'LC_ALL':'C'})
            if len(result.stdout) > 4 * 1024 * 1024:
                raise ValueError
            return result.stdout.decode('utf-8')
        except (OSError, subprocess.SubprocessError, ValueError):
            raise AudioError('PipeWire не відповідає') from None

    def snapshot(self):
        try:
            return graph(json.loads(self.run('pw-dump')))
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            raise AudioError('Некоректний граф PipeWire') from None

    @staticmethod
    def best(outputs, names):
        rank = {'speaker':0,'usb':1,'bluetooth':2}
        return max(names, key=lambda n:(rank[outputs[n]['kind']], n), default='')

    def choose(self, outputs, active):
        names = set(outputs)
        new = {n for n in names - self.previous if outputs[n]['kind'] != 'speaker'}
        if new:
            target = self.best(outputs, new)
        elif self.selected not in names:
            target = self.best(outputs, names)
        else:
            target = self.selected
        if target and target != active:
            self.run('wpctl','set-default',str(outputs[target]['id']))
        self.previous, self.selected = names, target
        return target != active and bool(target)

    def sample(self):
        outputs, active = self.snapshot()
        if self.choose(outputs, active):
            outputs, active = self.snapshot()  # only report actual default, not desired target
        rows = [{k:v for k,v in row.items() if k != 'id'} for row in outputs.values()]
        rows.sort(key=lambda r: (r['kind'] != 'speaker',r['label'],r['name']))
        if active not in outputs:
            return dict(unavailable('Немає активного виходу'), outputs=rows)
        volume, muted = parse_volume(self.run('wpctl','get-volume',str(outputs[active]['id'])))
        return dict(volume=volume, muted=muted, outputs=rows, active=active, error='')

    def apply(self, req):
        outputs, active = self.snapshot()
        op, value = req['op'], req.get('value')
        if op == 'output':
            if value not in outputs:
                raise AudioError('Вихід більше не підключений')
            self.run('wpctl','set-default',str(outputs[value]['id']))
            self.previous, self.selected = set(outputs), value
            return
        if self.choose(outputs, active):
            outputs, active = self.snapshot()
        if active not in outputs or active != self.selected:
            raise AudioError('Вихід ще не готовий')
        ident = str(outputs[active]['id'])
        if op == 'mute':
            self.run('wpctl','set-mute',ident,'1' if value else '0')
            return
        if op in ('up','down'):
            level, muted = parse_volume(self.run('wpctl','get-volume',ident))
            value = max(0,min(16,level + (1 if op == 'up' else -1)))
            self.run('wpctl','set-volume',ident,str(value/16),'--limit','1.0')
            if op == 'up' and muted:
                self.run('wpctl','set-mute',ident,'0')
        elif op == 'volume':
            self.run('wpctl','set-volume',ident,str(value/16),'--limit','1.0')
        else:
            raise AudioError('Некоректна дія зі звуком')
