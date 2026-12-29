# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded, read-only status details; no Qt and no active scans."""
from dataclasses import dataclass
import time

from dbus_adapter import BLUEZ, NM, BusError, BusTimeout
from nm_model import AP, DEV, ROOT, WIFI

WIFI_BAND_PROPERTIES = {
    NM: {
        WIFI: {'ActiveAccessPoint', 'LastScan'},
        AP: {'Ssid', 'Frequency'},
    },
}
WIFI_BANDS = ('2,4', '5', '6')
# Two 120-second background scan intervals, with room for scan duration and delays.
RECENT_AP_SECONDS = 300
MAX_NEIGHBOR_APS = 32


@dataclass
class WifiBandEvidence:
    matching_ap: str | None = None
    active_ap: str | None = None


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
    """Hide the active band label when the SSID was seen on another known band."""
    current = band(active.get('Frequency'))
    name = ssid(active)
    if not name or current not in WIFI_BANDS:
        return current
    for ap in others:
        seen = ap.get('LastSeen')
        candidate = band(ap.get('Frequency'))
        if (ssid(ap) == name and type(seen) is int and seen >= 0
                and 0 <= now - seen <= RECENT_AP_SECONDS
                and candidate in WIFI_BANDS and candidate != current):
            return ''
    return current


def read_wifi_band(bus, now=None, *, evidence=None):
    """Read NM's AP cache and optionally track the AP that proved another band."""
    preferred_ap = evidence.matching_ap if evidence is not None else None
    label, active_ap, matching_ap = _wifi_band_snapshot(bus, now, preferred_ap)
    if evidence is not None:
        evidence.active_ap = active_ap
        evidence.matching_ap = matching_ap
    return label


def _wifi_band_snapshot(bus, now, preferred_ap):
    now = time.clock_gettime(time.CLOCK_BOOTTIME) if now is None else now
    for path in bus.call(NM, ROOT, NM, 'GetDevices')[0][:16]:
        try:
            if bus.properties(NM, path, DEV).get('DeviceType') != 2:
                continue
            active = bus.properties(NM, path, WIFI).get('ActiveAccessPoint', '/')
            if active == '/':
                continue
            ap = bus.properties(NM, active, AP)
        except BusTimeout:
            raise
        except BusError:
            continue
        current = band(ap.get('Frequency'))
        if not ssid(ap) or current not in WIFI_BANDS:
            return current, active, None
        try:
            paths = bus.call(NM, path, WIFI, 'GetAllAccessPoints')[0]
        except BusTimeout:
            raise
        except BusError:
            return current, active, None
        candidates = dict.fromkeys(paths)
        candidates.pop(active, None)
        # Recheck the previously matching AP first, if NM still lists it.
        if preferred_ap in candidates:
            del candidates[preferred_ap]
            candidates = {preferred_ap: None, **candidates}
        for candidate in list(candidates)[:MAX_NEIGHBOR_APS]:
            try:
                other = bus.properties(NM, candidate, AP)
            except BusTimeout:
                raise
            except BusError:
                continue
            if not wifi_band(ap, [other], now):
                return '', active, candidate
        return current, active, None
    return '', None, None
