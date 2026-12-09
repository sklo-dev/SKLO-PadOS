# SPDX-License-Identifier: GPL-2.0-or-later
import unittest
from status_details import device_kind, connected_devices, wifi_band, read_wifi_band, band, NM, BLUEZ


class DetailsTests(unittest.TestCase):
    def test_types(self):
        for props, expected in [({'Appearance':0x941,'Icon':'audio-headset'},'earbuds'),
                                ({'Appearance':0x942},'headset'), ({'Appearance':0x943},'headphones'),
                                ({'Appearance':0x944},'neckband'), ({'Icon':'audio-speakers'},'speaker'),
                                ({'Appearance':0x841},'speaker'), ({'Class':0x414},'speaker'), ({'Class':0x418},'headphones'),
                                ({'Class':0x540},'keyboard'), ({'Class':0x580},'mouse'),
                                ({'Class':0x200},'phone'), ({'Appearance':0x3c2},'mouse'),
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
        for bad in [dict(other,LastSeen=-1),dict(other,LastSeen=879),dict(other,LastSeen=1001),dict(other,Ssid=[66]),dict(other,Ssid=[]),dict(other,Frequency=2437)]:
            self.assertEqual(wifi_band(active,[bad],1000),'2,4')
        self.assertEqual(wifi_band(active,[dict(other,LastSeen=-1)],10),'2,4')
        self.assertEqual(wifi_band(dict(active,Frequency=5180),[],1000),'5')
        self.assertEqual(wifi_band(dict(active,Ssid=[]),[dict(other,Ssid=[])],1000),'2,4')

    def test_read_only_bus(self):
        class Bus:
            def call(self,name,path,iface,method):
                assert name==NM
                if method=='GetDevices': return (['/dev'],)
                if method=='GetAllAccessPoints': return (['/ap','/other'],)
                raise AssertionError(method)
            def properties(self,name,path,iface):
                if path=='/dev':
                    return {'DeviceType':2,'ActiveAccessPoint':'/ap'}
                return {'Ssid':[65], 'Frequency':2412 if path=='/ap' else 5180, 'LastSeen':990}
        self.assertEqual(read_wifi_band(Bus(),1000),'')

if __name__=='__main__': unittest.main()
