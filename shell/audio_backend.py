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
import time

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
    devices = {item.get('id'): ((item.get('info') or {}).get('props') or {})
               for item in data if item.get('type') == 'PipeWire:Interface:Device'}
    for item in data:
        info = item.get('info') or {}
        props = info.get('props') or {}
        if item.get('type') == 'PipeWire:Interface:Metadata' and (item.get('props') or props).get('metadata.name') == 'default':
            for entry in item.get('metadata') or []:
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
        device_id = str(props.get('device.id'))
        dev = devices.get(int(device_id), {}) if device_id.isascii() and device_id.isdecimal() else {}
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
        if (type(obj) is not dict or set(obj) - {'ui'} != set(unavailable()) or
                type(obj['volume']) is not int or not -1 <= obj['volume'] <= 16 or
                type(obj['muted']) is not bool or type(obj['error']) is not str or
                type(obj.get('ui', False)) is not bool or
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
        path = None
    finally:
        if path is not None:
            os.unlink(path)


class AudioController:
    def __init__(self, run=None, clock=time.monotonic, sleep=time.sleep):
        self.run = run or self._run
        self.clock, self.sleep = clock, sleep
        self.previous = set()
        self.selected = ''
        self.pending = None

    @staticmethod
    def _run(*args, timeout=1.5):
        try:
            result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    timeout=timeout, check=True,
                                    env={**os.environ, 'LC_ALL':'C'})
            if len(result.stdout) > 4 * 1024 * 1024:
                raise ValueError
            return result.stdout.decode('utf-8', errors='replace')
        except (OSError, subprocess.SubprocessError, ValueError):
            raise AudioError('PipeWire не відповідає') from None

    def snapshot(self, *, timeout=None):
        try:
            dump = self.run('pw-dump') if timeout is None else self.run('pw-dump', timeout=timeout)
            return graph(json.loads(dump))
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            raise AudioError('Некоректний граф PipeWire') from None

    @staticmethod
    def best(outputs, names):
        rank = {'speaker':0,'usb':1,'bluetooth':2}
        return max(names, key=lambda n:(rank[outputs[n]['kind']], n), default='')

    def choose(self, outputs):
        names = set(outputs)
        new = {n for n in names - self.previous if outputs[n]['kind'] != 'speaker'}
        if new:
            target = self.best(outputs, new)
        elif self.selected not in names:
            target = self.best(outputs, names)
        else:
            target = self.selected
        self.previous, self.selected = names, target

    def select_default(self, outputs, active, *, explicit=False, wait_pending=False):
        target = self.selected
        if not target or target == active:
            self.pending = None
            return outputs, active
        selection = (target, outputs[target]['id'])
        if selection != self.pending or explicit:
            self.run('wpctl', 'set-default', str(selection[1]))
            self.pending = selection
        elif not wait_pending:
            return outputs, active

        # set-default sets configured metadata. WirePlumber updates the actual
        # default asynchronously. Bound each dump by the remaining wait.
        deadline = self.clock() + 1
        while (remaining := deadline - self.clock()) > 0:
            try:
                outputs, active = self.snapshot(timeout=remaining)
            except AudioError:
                break
            if active == target or target not in outputs:
                self.pending = None
                break
            self.sleep(max(0, min(.05, deadline - self.clock())))
        return outputs, active

    def sample(self):
        outputs, active = self.snapshot()
        self.choose(outputs)
        return self.state(*self.select_default(outputs, active))

    def state(self, outputs, active):
        rows = [{k:v for k,v in row.items() if k != 'id'} for row in outputs.values()]
        rows.sort(key=lambda r: (r['kind'] != 'speaker',r['label'],r['name']))
        if active not in outputs:
            return dict(unavailable('Немає активного виходу'), outputs=rows)
        volume, muted = parse_volume(self.run('wpctl','get-volume',str(outputs[active]['id'])))
        return dict(volume=volume, muted=muted, outputs=rows, active=active, error='')

    def apply(self, req):
        op, value = req['op'], req.get('value')
        if op in ('up', 'down'):
            self.apply_keys([req])
            return
        outputs, active = self.snapshot()
        if op == 'output':
            if value not in outputs:
                raise AudioError('Вихід більше не підключений')
            self.previous, self.selected = set(outputs), value
            outputs, active = self.select_default(outputs, active, explicit=True)
            if active != value:
                raise AudioError('Вихід ще не готовий')
            return self.state(outputs, active)
        ident = self.active_id(outputs, active)
        if op == 'mute':
            self.run('wpctl','set-mute',ident,'1' if value else '0')
        elif op == 'volume':
            self.set_volume(ident, value)
            if value > 0:
                self.run('wpctl', 'set-mute', ident, '0')
        else:
            raise AudioError('Некоректна дія зі звуком')

    def active_id(self, outputs, active):
        self.choose(outputs)
        outputs, active = self.select_default(outputs, active, wait_pending=True)
        if active not in outputs or active != self.selected:
            raise AudioError('Вихід ще не готовий')
        return str(outputs[active]['id'])

    def set_volume(self, ident, level):
        self.run('wpctl', 'set-volume', '--limit', '1.0', ident, str(level / 16))

    def apply_keys(self, events):
        ident = self.active_id(*self.snapshot())
        level, muted = parse_volume(self.run('wpctl', 'get-volume', ident))
        unmute = False
        for event in events:
            up = event['op'] == 'up'
            unmute |= up
            level = max(0, min(16, level + (1 if up else -1)))
        self.set_volume(ident, level)
        if muted and unmute:
            self.run('wpctl', 'set-mute', ident, '0')
