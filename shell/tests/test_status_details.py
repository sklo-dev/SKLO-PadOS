# SPDX-License-Identifier: GPL-2.0-or-later
import unittest
from dbus_adapter import BusError, BusTimeout, NM, BLUEZ
from nm_model import AP, DEV, WIFI
from status_details import device_kind, connected_devices, wifi_band, read_wifi_band, band, WifiBandEvidence


class WifiBus:
    def __init__(self):
        self.devices = ['/dev']
        self.paths = ['/ap', '/other']
        self.properties_read = []
        self.methods = []
        self.props = {
            ('/dev', DEV): {'DeviceType': 2},
            ('/dev', WIFI): {'ActiveAccessPoint': '/ap'},
            ('/ap', AP): {'Ssid': [65], 'Frequency': 2412},
            ('/other', AP): {'Ssid': [65], 'Frequency': 5180, 'LastSeen': 990},
        }

    def call(self, name, path, iface, method):
        assert name == NM
        self.methods.append(method)
        if method == 'GetDevices':
            return (self.devices,)
        if method == 'GetAllAccessPoints':
            return (self.paths,)
        raise AssertionError(method)

    def properties(self, name, path, iface):
        assert name == NM
        self.properties_read.append((path, iface))
        value = self.props.get((path, iface))
        if isinstance(value, BusError):
            raise value
        if value is None:
            raise BusError("Object disappeared")
        return value


class DetailsTests(unittest.TestCase):
    def test_types(self):
        for props, expected in [({'Appearance':0x941,'Icon':'audio-headset'},'earbuds'),
                                ({'Appearance':0x942},'headset'), ({'Appearance':0x943},'headphones'),
                                ({'Appearance':0x944},'neckband'), ({'Icon':'audio-speakers'},'speaker'),
                                ({'Appearance':0x841},'speaker'), ({'Class':0x414},'speaker'), ({'Class':0x418},'headphones'),
                                ({'Class':0x540},'keyboard'), ({'Class':0x580},'mouse'),
                                ({'Class':0x200},'phone'), ({'Appearance':0x3c2},'mouse'),
                                ({'Class':0x414,'Icon':'audio-card'},'speaker'), ({'Icon':'audio-card'},'other'),
                                ({'Icon':'../../bad'},'other'), ({'Icon':[]},'other')]:
            self.assertEqual(device_kind(props),expected,props)

    def test_devices(self):
        objects={'/a':{BLUEZ+'.Adapter1':{'Powered':True}},'/off':{BLUEZ+'.Adapter1':{'Powered':False}}}
        for n, value in enumerate([0,None,100,101]):
            objects['/a/'+str(n)]={BLUEZ+'.Device1':{'Connected':True,'Adapter':'/a','Icon':'input-mouse'}}
            if value is not None:
                objects['/a/'+str(n)][BLUEZ+'.Battery1']={'Percentage':value}
        objects['/a/disconnected']={BLUEZ+'.Device1':{'Connected':False,'Adapter':'/a'}}
        objects['/off/1']={BLUEZ+'.Device1':{'Connected':True,'Adapter':'/off'}}
        result=connected_devices(objects,'on')
        self.assertEqual(result,dict(bluetoothDevices=[dict(kind='mouse',percent=0),dict(kind='mouse',percent=-1)],bluetoothExtra=2))
        self.assertEqual(connected_devices(objects,'off')['bluetoothDevices'],[])
        del objects['/a/0']; del objects['/a/1']
        self.assertEqual([x['percent'] for x in connected_devices(objects,'on')['bluetoothDevices']],[100,-1])

    def test_frequency(self):
        self.assertEqual([band(f) for f in [2412,2484,5180,5955,0,True,None]],['2,4','2,4','5','6','','',''])

    def test_dual_evidence(self):
        active={'Ssid':[65], 'Frequency':2412}
        other={'Ssid':[65], 'Frequency':5180,'LastSeen':999}
        self.assertEqual(wifi_band(active,[other],1000),'')
        for recent in (879, 760, 700):
            self.assertEqual(wifi_band(active,[dict(other,LastSeen=recent)],1000),'')
        for bad in [dict(other,LastSeen=-1),dict(other,LastSeen=699),dict(other,LastSeen=1001),dict(other,Ssid=[66]),dict(other,Ssid=[]),dict(other,Frequency=2437)]:
            self.assertEqual(wifi_band(active,[bad],1000),'2,4')
        self.assertEqual(wifi_band(active,[dict(other,LastSeen=-1)],10),'2,4')
        self.assertEqual(wifi_band(dict(active,Frequency=5180),[],1000),'5')
        self.assertEqual(wifi_band(dict(active,Ssid=[]),[dict(other,Ssid=[])],1000),'2,4')
        for first, second in ((2412, 5955), (5180, 5955), (5955, 2412), (5955, 5180)):
            self.assertEqual(wifi_band(dict(active,Frequency=first),[dict(other,Frequency=second)],1000),'')
        self.assertEqual(wifi_band(dict(active,Frequency=5955),[],1000),'6')

    def test_read_only_bus_skips_disappearing_objects(self):
        bus = WifiBus()
        bus.devices.insert(0, '/removed-device')
        bus.paths.insert(1, '/removed-ap')
        self.assertEqual(read_wifi_band(bus, 1000), '')
        del bus.props['/other', AP]
        self.assertEqual(read_wifi_band(bus, 1000), '2,4')

    def test_skip_neighbor_reads_without_valid_active_ssid_and_band(self):
        for active, expected in (({'Frequency': 5180}, '5'), ({'Ssid': [65]}, '')):
            with self.subTest(active=active):
                bus = WifiBus()
                bus.props['/ap', AP] = active
                self.assertEqual(read_wifi_band(bus, 1000), expected)
                self.assertEqual(bus.methods, ['GetDevices'])

    def test_neighbor_budget_and_preferred_ap(self):
        bus = WifiBus()
        bus.paths = ['/ap', '/ap'] + [f'/neighbor{i}' for i in range(50)] + ['/other']
        self.assertEqual(read_wifi_band(bus, 1000), '2,4')
        self.assertEqual(sum(iface == AP for _, iface in bus.properties_read), 33)
        bus.properties_read.clear()
        evidence = WifiBandEvidence(matching_ap='/other')
        self.assertEqual(read_wifi_band(bus, 1000, evidence=evidence), '')
        self.assertEqual(evidence.matching_ap, '/other')
        self.assertEqual([path for path, iface in bus.properties_read if iface == AP], ['/ap', '/other'])
        bus.paths.remove('/other')
        self.assertEqual(read_wifi_band(bus, 1000, evidence=evidence), '2,4')
        self.assertIsNone(evidence.matching_ap)

    def test_deadline_keeps_evidence_and_stops_ap_walk(self):
        bus = WifiBus()
        evidence = WifiBandEvidence()
        self.assertEqual(read_wifi_band(bus, 1000, evidence=evidence), '')
        self.assertEqual((evidence.active_ap, evidence.matching_ap), ('/ap', '/other'))
        bus.props['/other', AP] = BusTimeout("deadline")
        bus.paths.append('/unread')
        with self.assertRaises(BusTimeout):
            read_wifi_band(bus, 1000, evidence=evidence)
        self.assertNotIn(('/unread', AP), bus.properties_read)
        self.assertEqual((evidence.active_ap, evidence.matching_ap), ('/ap', '/other'))

if __name__=='__main__': unittest.main()
