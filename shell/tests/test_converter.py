# SPDX-License-Identifier: GPL-2.0-or-later
from datetime import date, datetime, timedelta
from http.client import IncompleteRead, BadStatusLine, HTTPException
from io import BytesIO
from threading import Event
from decimal import Decimal, DecimalException
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo
from builtin_programs import ProgramError, AlarmStore
from converter import (CURRENCY, DAY, MAX_BYTES, RETRY, RateService, convert, parse_rates, currency_rows,
    location, expected_day, parse_ecb, parse_nbp, valid_rate, pair_status, fetch_rates, NoRedirect, ECB_URL, NBP_URL)

TODAY = date(2026, 12, 9)


def payload(day=TODAY):
    def row(cc, name, lot, units, per):
        return {'cc': cc, 'txt': name, 'rate': lot, 'units': units,
                'rate_per_unit': per, 'exchangedate': day.strftime('%d.%m.%Y')}
    return [row('EUR', 'Євро', 48, 1, 48), row('USD', 'Долар США', 40, 1, 40),
            row('PLN', 'Злотий', 10, 1, 10), row('JPY', 'Єна', 30, 100, 0.3),
            row('XAU', 'Золото', 5000, 1, 5000), row('GBP', 'Фунт', 54, 1, 54)]


def raw(day=TODAY):
    return json.dumps(payload(day), ensure_ascii=False).encode()


class ConversionTests(unittest.TestCase):
    def test_physical_categories(self):
        for amount, category, source, target, result in (
                ('1', 'Довжина', 'миля', 'м', '1609.344'), ('1', 'Маса', 'фунт', 'кг', '0.45359237'),
                ('1', 'Площа', 'га', 'м²', '10000'), ('2', 'Об’єм', 'л', 'мл', '2000'),
                ('1', 'Об’єм', 'галон (США)', 'л', '3.785411784'),
                ('36', 'Швидкість', 'км/год', 'м/с', '10'), ('1,5', 'Час', 'год', 'хв', '90'),
                ('1', 'Обсяг даних', 'ГіБ', 'Б', '1073741824'), ('8', 'Обсяг даних', 'біт', 'Б', '1'),
                ('1', 'Обсяг даних', 'ГБ', 'Б', '1000000000')):
            with self.subTest(category=category, source=source):
                self.assertEqual(Decimal(convert(amount, category, source, target)), Decimal(result))

    def test_temperature_and_absolute_zero(self):
        for a,s,t,r in [('32','°F','°C','0'),('212','°F','°C','100'),('-40','°C','°F','-40'),
                         ('0','K','°F','-459.67'),('-459.67','°F','K','0'),('-273.15','°C','K','0')]:
            self.assertEqual(Decimal(convert(a,'Температура',s,t)),Decimal(r))
        for a,s in [('-0.01','K'),('-273.16','°C'),('-459.68','°F')]:
            with self.assertRaises(ProgramError):convert(a,'Температура',s,s)

    def test_decimal_bounds_and_invalid(self):
        self.assertEqual(Decimal(convert('1e100','Довжина','км','мм')), Decimal('1e106'))
        self.assertEqual(Decimal(convert('1e-100','Довжина','мм','км')), Decimal('1e-106'))
        for value in ('1e101','1e-101','NaN','Infinity','1+2','1.2.3','1'*97,'1e9999',''):
            with self.subTest(value=value), self.assertRaises(ProgramError):
                convert(value,'Довжина','м','мм')
        with self.assertRaises(ProgramError):convert('1','Довжина','кг','м')

    def test_cross_rates_and_per_unit(self):
        rates = parse_rates(raw(),TODAY)
        self.assertEqual(convert('100',CURRENCY,'EUR','USD',rates),'120')
        self.assertEqual(convert('100',CURRENCY,'JPY','UAH',rates),'30')
        self.assertEqual(convert('48',CURRENCY,'UAH','EUR',rates),'1')
        self.assertEqual(convert('12.3',CURRENCY,'PLN','PLN',rates),'12.3')
        self.assertNotIn('XAU',rates)
        self.assertEqual([x['key'] for x in currency_rows(rates)][:5],['EUR','USD','UAH','PLN','GBP'])
        with self.assertRaises(ProgramError):convert('1',CURRENCY,'XXX','USD',rates)


class ParsingTests(unittest.TestCase):
    def test_broken_empty_stale_and_future(self):
        for data in (b'{',b'[]',b'{}',b'null',b'x'*(MAX_BYTES+1),raw(TODAY-timedelta(days=1)),raw(TODAY+timedelta(days=1))):
            with self.assertRaises((ValueError,DecimalException)):parse_rates(data,TODAY)

    def test_validation_duplicate_missing_nonfinite(self):
        cases = []
        for key,value in [('cc','usd'),('units',0),('units',True),('rate_per_unit',None),
                          ('rate_per_unit',0),('rate_per_unit',-1),('rate_per_unit',float('nan')),
                          ('rate_per_unit',float('inf')),('txt','bad\nname')]:
            rows=payload(); rows[0][key]=value; cases.append(rows)
        rows=payload();rows.append(dict(rows[0]));cases.append(rows)
        rows=payload();del rows[0]['rate_per_unit'];cases.append(rows)
        cases.append([r for r in payload() if r['cc']!='USD'])
        for rows in cases:
            with self.assertRaises((ValueError,DecimalException)):
                parse_rates(json.dumps(rows).encode(),TODAY)
        with self.assertRaises(ProgramError):parse_rates(b'[{"cc":"EUR","cc":"USD"}]',TODAY)


def ecb_raw(day):
    return ('<?xml version="1.0" encoding="UTF-8"?>'
        '<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">'
        '<gesmes:subject>Reference rates</gesmes:subject><gesmes:Sender><gesmes:name>ECB</gesmes:name></gesmes:Sender>'
        f'<Cube><Cube time="{day.isoformat()}"><Cube currency="USD" rate="1.2"/>'
        '<Cube currency="PLN" rate="4.8"/><Cube currency="JPY" rate="160"/><Cube currency="GBP" rate="0.9"/>'
        '</Cube></Cube></gesmes:Envelope>').encode()


def nbp_raw(day):
    return json.dumps([{'table':'A','effectiveDate':day.isoformat(),'rates':[
        {'code':'EUR','currency':'euro','mid':4.5}, {'code':'USD','currency':'dolar','mid':3.6},
        {'code':'UAH','currency':'hrywna','mid':0.09}, {'code':'CLP','currency':'peso chilijskie','mid':0.0045}]}]).encode()


def fixture_fetch(source,day):
    return {'ECB':ecb_raw,'NBU':raw,'NBP':nbp_raw}[source](day)


def stamp(year,month,day,hour=17,minute=0,zone='Europe/Berlin'):
    return int(datetime(year,month,day,hour,minute,tzinfo=ZoneInfo(zone)).timestamp())


class SourceTests(unittest.TestCase):
    def test_locations(self):
        for zone,cc,currency in [('Europe/Berlin','DE','EUR'),('Europe/Warsaw','PL','PLN'),
                ('Europe/Kyiv','UA','UAH'),('Europe/Kiev','UA','UAH'),('America/New_York','US','USD'),
                ('Europe/Sofia','BG','EUR'),('Europe/London','GB','GBP'),('Europe/Zurich','CH','CHF')]:
            with self.subTest(zone=zone):self.assertEqual(location(zone)[:2],(cc,currency))
        self.assertEqual(location('Mars/Base')[:2],('','EUR'))
        self.assertEqual(location('Etc/UTC')[:2],('','EUR'))

    def test_ambiguous_timezone(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'zone1970.tab').write_text('DE,PL\t+0+0\tEurope/Shared\nDE,AT\t+0+0\tEurope/SharedEUR\n')
            self.assertEqual(location('Europe/Shared',root)[:2],('','EUR'))
            self.assertEqual(location('Europe/SharedEUR',root)[:2],('','EUR'))
            (root/'zone.tab').write_text('PL\t+0+0\tEurope/Shared\n')
            self.assertEqual(location('Europe/Shared',root)[:2],('PL','PLN'))

    def test_calendar(self):
        self.assertEqual(expected_day('ECB',stamp(2026,12,9,16,14)),date(2026,12,8))
        self.assertEqual(expected_day('ECB',stamp(2026,12,9,16,15)),TODAY)
        self.assertEqual(expected_day('ECB',stamp(2026,12,12)),date(2026,12,11))
        self.assertEqual(expected_day('ECB',stamp(2026,4,6)),date(2026,4,2)) # Easter Monday
        self.assertEqual(expected_day('ECB',stamp(2026,5,1)),date(2026,4,30))
        self.assertEqual(expected_day('NBP',stamp(2026,12,9,12,14)),date(2026,12,8))
        self.assertEqual(expected_day('NBP',stamp(2026,12,9,12,15)),TODAY)
        self.assertEqual(expected_day('NBP',stamp(2026,12,24)),date(2026,12,23))
        self.assertEqual(expected_day('NBP',stamp(2026,6,4)),date(2026,6,3)) # Corpus Christi
        self.assertEqual(expected_day('NBU',stamp(2026,12,12)),date(2026,12,11))
        self.assertEqual(expected_day('NBU',stamp(2027,1,1)),date(2027,1,1))
        self.assertEqual(expected_day('NBU',stamp(2026,8,1)),date(2026,8,1)) # monthly effective day

    def test_ecb(self):
        day,rates=parse_ecb(ecb_raw(TODAY))
        self.assertEqual(day,TODAY)
        self.assertEqual(convert('100',CURRENCY,'EUR','USD',rates),'120')
        self.assertEqual(convert('100',CURRENCY,'EUR','JPY',rates),'16000')
        for data in [b'',b'<Cube/>',b'x'*(MAX_BYTES+1),
                     ecb_raw(TODAY).replace(b'<Cube time=',b'<!DOCTYPE test><Cube time='),
                     ecb_raw(TODAY).replace(b'1.2',b'1,2'),
                     ecb_raw(TODAY).replace(b'currency="PLN"',b'currency="USD"'),
                     ecb_raw(TODAY).replace(b'currency="JPY"',b'currency="XXX"'),
                     ecb_raw(TODAY).replace(b'2026-12-09',b'bad')]:
            with self.subTest(data=data[:60]),self.assertRaises((ValueError,DecimalException)):
                parse_ecb(data)

    def test_nbp(self):
        day,rates=parse_nbp(nbp_raw(TODAY))
        self.assertEqual(day,TODAY)
        self.assertEqual(convert('10',CURRENCY,'EUR','PLN',rates),'45')
        for data in [b'[]',b'{}',nbp_raw(TODAY).replace(b'"A"',b'"B"'),
                     nbp_raw(TODAY).replace(b'"mid": 4.5',b'"mid": "4,5"'),
                     nbp_raw(TODAY).replace(b'"code": "USD"',b'"code": "EUR"')]:
            with self.assertRaises((ValueError,DecimalException)):parse_nbp(data)
        for value in ('1,2','1 2','NaN','0',None,True):
            with self.assertRaises((ValueError,DecimalException)):valid_rate(value)


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)
        self.now=stamp(2026,12,9)
        self.calls=[];self.failure=None;self.zone='Europe/Berlin'
        self.path=self.home/'.cache/sklo-shell/rates.json'

    def fetch(self,source,day):
        self.calls.append((source,day))
        if self.failure:raise self.failure
        return fixture_fetch(source,day)

    def service(self):return RateService(self.home,clock=lambda:self.now,fetch=self.fetch,zone=lambda:self.zone)

    def test_cross_rates_and_source_dates(self):
        loc,rates,warning=self.service().refresh()
        self.assertEqual(loc[:2],('DE','EUR'));self.assertFalse(warning)
        self.assertEqual(convert('100',CURRENCY,'EUR','USD',rates),'120')
        self.assertEqual(convert('100',CURRENCY,'USD','UAH',rates),'4000')
        self.assertEqual(rates['UAH']['bank'],'NBU')
        self.assertIn('ЄЦБ',pair_status(rates,'USD','UAH',self.now))
        self.assertIn('НБУ',pair_status(rates,'USD','UAH',self.now))
        self.assertEqual([x['key'] for x in currency_rows(rates,'EUR')][:4],['EUR','USD','UAH','PLN'])
        self.zone='Europe/Warsaw'
        loc,rates,_=self.service().refresh()
        self.assertEqual(loc[:2],('PL','PLN'));self.assertEqual(self.calls[-1],('NBP',TODAY))
        self.assertEqual(len(self.calls),3)
        self.assertEqual(convert('100',CURRENCY,'EUR','PLN',rates),'450')
        self.assertEqual(convert('100',CURRENCY,'USD','PLN',rates),'360')
        self.assertEqual(rates['UAH']['bank'],'NBU')
        self.assertEqual(currency_rows(rates,'PLN')[0]['key'],'PLN')
        self.zone='Europe/Kyiv'
        loc,rates,_=self.service().refresh()
        self.assertEqual(loc[:2],('UA','UAH'));self.assertEqual(len(self.calls),3)
        self.assertEqual(convert('100',CURRENCY,'USD','UAH',rates),'4000')

    def test_weekend_holiday_and_restart(self):
        self.now=stamp(2026,4,2);self.service().refresh();self.calls.clear()
        self.now=stamp(2026,4,3);self.service().refresh()
        self.assertNotIn('ECB',[s for s,_ in self.calls]);self.calls.clear()
        self.now=stamp(2026,4,4);self.service().refresh();self.assertEqual(self.calls,[])
        self.now=stamp(2026,4,6);self.service().refresh()
        self.assertNotIn('ECB',[s for s,_ in self.calls]);self.calls.clear()
        self.now=stamp(2026,4,7,16,14);self.service().refresh()
        self.assertNotIn('ECB',[s for s,_ in self.calls]);self.calls.clear()
        self.now=stamp(2026,4,7,16,15);self.service().refresh();self.assertEqual(self.calls,[('ECB',date(2026,4,7))])

    def test_long_offline_one_request_each_and_retry(self):
        service=self.service();_,old,_=service.refresh();self.calls.clear()
        self.now+=30*DAY;self.failure=IncompleteRead(b'partial',10)
        _,rates,warning=service.refresh()
        self.assertEqual(rates,old);self.assertEqual(len(self.calls),2);self.assertIn('Не вдалося',warning)
        self.assertIn('застарілі',pair_status(rates,'EUR','USD',self.now))
        self.now+=RETRY-1;self.service().refresh();self.assertEqual(len(self.calls),2)
        self.now+=1;self.failure=None
        _,rates,warning=self.service().refresh()
        self.assertEqual(len(self.calls),4);self.assertFalse(warning)
        self.assertNotEqual(rates,old)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode),0o700)

    def test_manual_cooldown_and_http_exception(self):
        self.failure=BadStatusLine('bad');self.service().refresh()
        self.assertEqual(len(self.calls),2)
        _,rates,warning=self.service().refresh(force=True)
        self.assertEqual(rates,{});self.assertIn('15 хв',warning);self.assertEqual(len(self.calls),2)
        self.now+=RETRY;self.failure=None;self.service().refresh(force=True)
        self.assertEqual(len(self.calls),4)
        self.now+=RETRY;self.service().refresh(force=True);self.assertEqual(len(self.calls),6)

    def test_v1_migration_cache_delivery_before_network(self):
        self.path.parent.mkdir(parents=True,mode=0o700)
        self.path.write_text(json.dumps({'version':1,'attempted':self.now-DAY,'date':TODAY.isoformat(),
            'rates':parse_rates(raw(),TODAY),'failed':False}));self.path.chmod(0o600)
        self.failure=OSError('offline');published=[]
        _,rates,warning=self.service().refresh(publish=lambda data:published.append((data,len(self.calls))))
        self.assertEqual(published[0][1],0);self.assertIn('UAH',published[0][0][1]);self.assertIn('UAH',rates)
        self.assertEqual(json.loads(self.path.read_bytes())['version'],2)
        self.assertTrue(warning)

    def test_cancel_no_queued_sources(self):
        stop=Event()
        def fetch(source,day):
            value=self.fetch(source,day);stop.set();return value
        service=RateService(self.home,clock=lambda:self.now,fetch=fetch,zone=lambda:self.zone)
        service.refresh(cancel=stop);self.assertEqual(self.calls,[('ECB',TODAY)])
        stop.clear();service.refresh(cancel=stop);self.assertEqual(self.calls,[('ECB',TODAY),('NBU',TODAY)])

    def test_zone_event_only(self):
        service=self.service();service.refresh();self.calls.clear();self.now+=DAY
        service.refresh(zone_change_only=True);self.assertEqual(self.calls,[])
        self.zone='Europe/Warsaw';service.refresh(zone_change_only=True)
        self.assertEqual([s for s,_ in self.calls],['NBP','ECB','NBU'])

    def test_stale_future_or_downgrade(self):
        service=self.service();_,old,_=service.refresh();self.now+=DAY
        for offset in (-8,2):
            service.fetch=lambda source,day:fixture_fetch(source,day+timedelta(days=offset))
            _,rates,warning=service.refresh(force=True)
            self.assertEqual(rates,old);self.assertTrue(warning);self.now+=RETRY

    def test_atomic_failure_keeps_previous(self):
        service=self.service();service.refresh();previous=self.path.read_bytes();self.now+=DAY
        with patch('builtin_programs.os.replace',side_effect=OSError('injected')):
            _,rates,warning=service.refresh()
        self.assertIn('зберегти',warning);self.assertEqual(self.path.read_bytes(),previous)
        self.assertEqual(list(self.path.parent.iterdir()),[self.path])

    def test_symlink_not_overwritten(self):
        self.service().refresh();self.path.unlink();target=self.home/'target';target.write_text('leave intact');target.chmod(0o600)
        self.path.symlink_to(target);_,rates,warning=self.service().refresh()
        self.assertTrue(rates);self.assertTrue(warning);self.assertTrue(self.path.is_symlink());self.assertEqual(target.read_text(),'leave intact')

    def test_corrupt_cache_recovered(self):
        self.service().refresh();self.path.write_bytes(b'bad')
        _,rates,warning=self.service().refresh();self.assertTrue(rates);self.assertFalse(warning)
        self.assertEqual(json.loads(self.path.read_bytes())['version'],2)

    def test_no_alarm_migration_write(self):
        store=AlarmStore(self.home)
        row={'id':'a'*32,'hour':7,'minute':15,'days':[0,2,4],'enabled':True,'last':'2026-12-07'}
        store.save([row]);path=self.home/'.config/sklo-shell/alarms.json';before=path.read_bytes();mtime=path.stat().st_mtime_ns
        self.service().refresh()
        self.assertEqual(AlarmStore(self.home).load(),[row]);self.assertEqual(path.read_bytes(),before);self.assertEqual(path.stat().st_mtime_ns,mtime)


class TransportTests(unittest.TestCase):
    class Response(BytesIO):
        status=200
        def __init__(self,data,headers=None):super().__init__(data);self.headers=headers or {}

    class Opener:
        def __init__(self,response):self.response=response;self.requests=[]
        def open(self,request,timeout):self.requests.append((request.full_url,timeout));return self.response

    def test_urls_limits_and_no_redirects(self):
        for source,url in [('ECB',ECB_URL),('NBP',NBP_URL),('NBU','https://bank.gov.ua/NBU_Exchange/exchange_site?start=20261209&end=20261209&sort=cc&order=asc&json')]:
            opener=self.Opener(self.Response(b'abc',{'Content-Length':'3'}))
            self.assertEqual(fetch_rates(source,TODAY,opener=opener),b'abc');self.assertEqual(opener.requests,[(url,5)])
        with self.assertRaises(OSError):NoRedirect().redirect_request(None,None,302,'found',{},'https://example.test')
        with self.assertRaises(ProgramError):fetch_rates('ECB',TODAY,opener=self.Opener(self.Response(b'x'*(MAX_BYTES+1))))
        with self.assertRaises(ProgramError):fetch_rates('ECB',TODAY,opener=self.Opener(self.Response(b'',{'Content-Length':str(MAX_BYTES+1)})))
        with self.assertRaises(HTTPException):fetch_rates('ECB',TODAY,opener=self.Opener(self.Response(b'abc',{'Content-Length':'4'})))

    def test_deadline_even_if_read_returns_eof(self):
        clock=iter((0,1,11))
        with self.assertRaises(TimeoutError):fetch_rates('ECB',TODAY,opener=self.Opener(self.Response(b'')),monotonic=lambda:next(clock))


if __name__=='__main__':unittest.main()
