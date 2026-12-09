# SPDX-License-Identifier: GPL-2.0-or-later
from datetime import date, datetime, timedelta
from decimal import Decimal, DecimalException
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo
from builtin_programs import ProgramError, AlarmStore
from converter import CURRENCY, DAY, MAX_BYTES, RateService, convert, parse_rates, currency_rows, kyiv_date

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
        self.assertEqual([x['key'] for x in currency_rows(rates)][:5],['UAH','USD','EUR','PLN','GBP'])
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


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)
        self.now=int(datetime(2026,12,9,10,tzinfo=ZoneInfo('Europe/Kyiv')).timestamp())
        self.calls=[];self.offline=False
        self.path=self.home/'.cache/sklo-shell/rates.json'

    def fetch(self, day):
        self.calls.append(day)
        if self.offline:raise OSError('fixture offline')
        return raw(day)

    def service(self):return RateService(self.home,clock=lambda:self.now,fetch=self.fetch)

    def test_daily_restart_offline_and_recovery(self):
        service=self.service();record,warning=service.refresh()
        self.assertFalse(warning);self.assertEqual(record['date'],TODAY.isoformat())
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode),0o700)
        self.assertEqual(self.calls,[TODAY])
        self.now+=DAY-1
        self.assertEqual(service.refresh()[0],record)
        self.assertEqual(self.service().refresh()[0],record)
        self.assertEqual(len(self.calls),1)
        self.now+=1;self.offline=True
        stale,warning=self.service().refresh()
        self.assertTrue(stale['failed']);self.assertFalse(warning)
        self.assertEqual(stale['rates'],record['rates']);self.assertEqual(stale['date'],record['date'])
        self.assertEqual(self.service().refresh()[0],stale)
        self.assertEqual(len(self.calls),2)
        self.now+=DAY;self.offline=False
        recovered,_=self.service().refresh()
        self.assertFalse(recovered['failed']);self.assertEqual(recovered['date'],kyiv_date(self.now).isoformat())
        self.assertEqual(len(self.calls),3)

    def test_empty_offline_then_next_day(self):
        self.offline=True
        record,_=self.service().refresh()
        self.assertEqual(record['rates'],{});self.assertTrue(record['failed'])
        self.assertEqual(self.service().refresh()[0],record)
        self.assertEqual(len(self.calls),1)
        self.now+=DAY;self.offline=False
        self.assertTrue(self.service().refresh()[0]['rates'])

    def test_atomic_failure_keeps_previous_and_bounds_retries(self):
        service=self.service();service.refresh();previous=self.path.read_bytes()
        self.now+=DAY
        with patch('builtin_programs.os.replace',side_effect=OSError('injected')):
            record,warning=service.refresh()
        self.assertTrue(warning);self.assertEqual(self.path.read_bytes(),previous)
        self.assertEqual(service.refresh()[0],record);self.assertEqual(len(self.calls),2)
        self.assertEqual(list(self.path.parent.iterdir()),[self.path])

    def test_symlink_not_overwritten(self):
        self.service().refresh();self.path.unlink()
        target=self.home/'target';target.write_text('leave intact');target.chmod(0o600)
        self.path.symlink_to(target)
        record,warning=self.service().refresh()
        self.assertTrue(record['rates']);self.assertTrue(warning)
        self.assertTrue(self.path.is_symlink());self.assertEqual(target.read_text(),'leave intact')

    def test_corrupt_cache_recovered(self):
        self.service().refresh();self.path.write_bytes(b'bad')
        record,warning=self.service().refresh()
        self.assertTrue(record['rates']);self.assertFalse(warning)
        self.assertEqual(json.loads(self.path.read_bytes()),record)

    def test_no_alarm_migration_write(self):
        store=AlarmStore(self.home)
        row={'id':'a'*32,'hour':7,'minute':15,'days':[0,2,4],'enabled':True,'last':'2026-12-07'}
        store.save([row]);path=self.home/'.config/sklo-shell/alarms.json'
        before=path.read_bytes();mtime=path.stat().st_mtime_ns
        self.service().refresh()
        self.assertEqual(AlarmStore(self.home).load(),[row]);self.assertEqual(path.read_bytes(),before)
        self.assertEqual(path.stat().st_mtime_ns,mtime)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
