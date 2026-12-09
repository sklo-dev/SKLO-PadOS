# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded, read-only status details; no Qt and no active scans."""
import time

BLUEZ = 'org.bluez'
NM = 'org.freedesktop.NetworkManager'


def device_kind(props):
    appearance = props.get('Appearance')
    kinds = {0x0941: 'earbuds', 0x0942: 'headset', 0x0943: 'headphones',
             0x0944: 'neckband', 0x03c1: 'keyboard', 0x03c2: 'mouse',
             0x0841: 'speaker', 0x0842: 'speaker', 0x0843: 'speaker',
             0x0844: 'speaker', 0x0845: 'speaker'}
    if type(appearance) is int:
        if appearance in kinds:
            return kinds[appearance]
        if appearance & 0xffc0 == 0x0040:
            return 'phone'
    icon = props.get('Icon')
    icons = {'audio-headphones': 'headphones', 'audio-headset': 'headset',
             'audio-earbuds': 'earbuds', 'audio-speakers': 'speaker',
             'input-keyboard': 'keyboard', 'input-mouse': 'mouse', 'phone': 'phone'}
    if isinstance(icon, str) and icon in icons:
        return icons[icon]
    cls = props.get('Class')
    if type(cls) is int and 0 <= cls <= 0xffffff:
        major = (cls >> 8) & 31
        minor = (cls >> 2) & 63
        if major == 4:
            return {1: 'headset', 2: 'headset', 5: 'speaker', 6: 'headphones',
                    7: 'speaker', 10: 'speaker'}.get(minor, 'other')
        if major == 2:
            return 'phone'
        if major == 5:
            if cls & 0x40:
                return 'keyboard'
            if cls & 0x80:
                return 'mouse'
    return 'other'


def connected_devices(objects, radio):
    """Return at most two rows and the exact overflow. No addresses/names in UI."""
    rows = []
    count = 0
    if radio == 'on':
        for path, interfaces in sorted(objects.items()):
            props = interfaces.get(BLUEZ + '.Device1', {})
            if props.get('Connected') is not True:
                continue
            adapter = objects.get(props.get('Adapter'), {}).get(BLUEZ + '.Adapter1', {})
            if adapter.get('Powered') is not True:
                continue
            count += 1
            if len(rows) < 2:
                percent = interfaces.get(BLUEZ + '.Battery1', {}).get('Percentage')
                rows.append(dict(kind=device_kind(props), percent=percent if type(percent) is int and
                                 0 <= percent <= 100 else -1))
    return dict(bluetoothDevices=rows, bluetoothExtra=max(0, count - len(rows)))


def band(frequency):
    if type(frequency) is not int:
        return ''
    if 2400 <= frequency <= 2500:
        return '2,4'
    if 4900 <= frequency < 5925:
        return '5'
    if 5925 <= frequency <= 7125:
        return '6'
    return ''


def ssid(ap):
    raw = ap.get('Ssid', [])
    if not isinstance(raw, (bytes, bytearray, list, tuple)) or not 1 <= len(raw) <= 32:
        return b''
    try:
        return bytes(raw)
    except (ValueError, TypeError):
        return b''


def wifi_band(active, others, now):
    """Only positive evidence of both 2.4/5 GHz removes the active band label."""
    current = band(active.get('Frequency'))
    name = ssid(active)
    if not name or current not in ('2,4', '5'):
        return current
    for ap in others:
        seen = ap.get('LastSeen')
        if (ssid(ap) == name and type(seen) is int and seen >= 0 and 0 <= now - seen <= 120
                and band(ap.get('Frequency')) in ('2,4', '5')
                and band(ap.get('Frequency')) != current):
            return ''
    return current


def read_wifi_band(bus, now=None):
    """Use only NM's existing AP cache. Caller supplies a D-Bus deadline."""
    now = time.clock_gettime(time.CLOCK_BOOTTIME) if now is None else now
    root = '/org/freedesktop/NetworkManager'
    for path in bus.call(NM, root, NM, 'GetDevices')[0][:16]:
        if bus.properties(NM, path, NM + '.Device').get('DeviceType') != 2:
            continue
        wireless = bus.properties(NM, path, NM + '.Device.Wireless')
        active = wireless.get('ActiveAccessPoint', '/')
        if active == '/':
            continue
        ap = bus.properties(NM, active, NM + '.AccessPoint')
        paths = bus.call(NM, path, NM + '.Device.Wireless', 'GetAllAccessPoints')[0]
        # Bounded by both count and the caller's deadline. Stop on first proof.
        for candidate in list(dict.fromkeys(paths))[:32]:
            if candidate != active:
                other = bus.properties(NM, candidate, NM + '.AccessPoint')
                if wifi_band(ap, [other], now) == '' and band(ap.get('Frequency')):
                    return ''
        return wifi_band(ap, [], now)
    return ''
