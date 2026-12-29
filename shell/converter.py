# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded Decimal conversion and private multi-source rate snapshots."""
from datetime import datetime, date, timedelta
from decimal import Decimal, DecimalException, localcontext
import json
from http.client import HTTPException
from xml.etree import ElementTree as ET
import os
from pathlib import Path
import re
import time
from urllib.request import build_opener, HTTPRedirectHandler, Request, ProxyHandler
from zoneinfo import ZoneInfo

from builtin_programs import ProgramError, directory, atomic_write, read_file, unique_pairs

D = Decimal
DAY = 86400
MAX_BYTES = 128 * 1024
URL = 'https://bank.gov.ua/NBU_Exchange/exchange_site'
POPULAR = ('UAH', 'USD', 'EUR', 'PLN', 'GBP', 'CHF', 'CAD', 'CZK', 'JPY', 'AUD')
NON_CURRENCY = {'XAU', 'XAG', 'XPT', 'XPD', 'XDR', 'XTS', 'XXX'}
NUMBER = re.compile(r'[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:[eE][+-]?[0-9]{1,3})?\Z')
CODE = re.compile(r'[A-Z]{3}\Z')
# Each ratio is a numerator and denominator relative to a base SI unit.
# Factors defined as strings avoid binary floating point and pre-rounded ratios.
UNITS = {
    'Довжина': [('мм', '0.001'), ('см', '0.01'), ('м', '1'), ('км', '1000'),
                ('дюйм', '0.0254'), ('фут', '0.3048'), ('ярд', '0.9144'), ('миля', '1609.344')],
    'Маса': [('мг', '0.000001'), ('г', '0.001'), ('кг', '1'), ('т', '1000'),
             ('унція', '0.028349523125'), ('фунт', '0.45359237')],
    'Площа': [('мм²', '0.000001'), ('см²', '0.0001'), ('м²', '1'), ('га', '10000'),
              ('км²', '1000000'), ('фут²', '0.09290304'), ('акр', '4046.8564224')],
    'Об’єм': [('мл', '0.001'), ('л', '1'), ('м³', '1000'), ('дюйм³', '0.016387064'),
             ('галон (США)', '3.785411784'), ('галон (ВБ)', '4.54609')],
    'Температура': [('°C', '1'), ('°F', '1'), ('K', '1')],
    'Швидкість': [('м/с', '1'), ('км/год', ('5', '18')), ('миль/год', '0.44704'), ('вузол', ('1852', '3600'))],
    'Час': [('мс', '0.001'), ('с', '1'), ('хв', '60'), ('год', '3600'), ('доба', '86400'), ('тиждень', '604800')],
    'Обсяг даних': [('біт', ('1', '8')), ('Б', '1'), ('кБ', '1000'), ('МБ', '1000000'),
                    ('ГБ', '1000000000'), ('ТБ', '1000000000000'), ('КіБ', '1024'),
                    ('МіБ', '1048576'), ('ГіБ', '1073741824'), ('ТіБ', '1099511627776')],
}
CURRENCY = 'Валюти'
CATEGORIES = tuple(UNITS) + (CURRENCY,)
DEFAULTS = {'Довжина': ('м', 'см'), 'Маса': ('кг', 'г'), 'Площа': ('м²', 'см²'),
            'Об’єм': ('л', 'мл'), 'Температура': ('°C', '°F'), 'Швидкість': ('км/год', 'м/с'),
            'Час': ('год', 'хв'), 'Обсяг даних': ('ГБ', 'ГіБ'), CURRENCY: ('EUR', 'UAH')}


def number(text):
    if not isinstance(text, str) or len(text) > 96 or not NUMBER.fullmatch(text.strip()):
        raise ProgramError('Введіть число')
    value = D(text.strip().replace(',', '.'))
    if len(value.as_tuple().digits) > 60 or (value and not -100 <= value.adjusted() <= 100):
        raise ProgramError('Число поза допустимими межами')
    return value


def ratio(factor):
    a, b = factor if isinstance(factor, tuple) else (factor, '1')
    return D(a), D(b)


def temperature(value, source, target):
    # Compare before division to handle absolute zero exactly.
    if value < {'°C': D('-273.15'), '°F': D('-459.67'), 'K': D(0)}[source]:
        raise ProgramError('Температура нижча за абсолютний нуль')
    if source == target:
        return value
    # Fahrenheit -> Kelvin expressed without an intermediate rounded Celsius.
    k = (value + D('459.67')) * 5 / 9 if source == '°F' else (
        value + D('273.15') if source == '°C' else value)
    if target == '°F':
        return k * 9 / 5 - D('459.67')
    return k - D('273.15') if target == '°C' else k


def formatted(value):
    if not value:
        return '0'
    if not value.is_finite() or not -120 <= value.adjusted() <= 120:
        raise ProgramError('Результат поза допустимими межами')
    # 28 significant digits for output, 50 internally; scientific form avoids
    # enormous strings at the ends of the supported range.
    with localcontext() as ctx:
        ctx.prec = 28
        value = value.normalize()
        return format(value, 'f' if -8 <= value.adjusted() <= 24 else 'E')


def short(text, digits=6):
    """Коротка форма вже порахованого результату для підказок на екрані."""
    with localcontext() as ctx:
        ctx.prec = digits
        ctx.Emin, ctx.Emax = -200, 200
        value = (+D(text)).normalize()
        if not value:
            return '0'
        return format(value, 'f' if -8 <= value.adjusted() <= 12 else 'E')


def convert(text, category, source, target, rates=None):
    value = number(text)
    try:
        with localcontext() as ctx:
            ctx.prec = 50
            ctx.Emin, ctx.Emax = -200, 200
            if category == CURRENCY:
                rows = rates or {}
                if source not in rows or target not in rows:
                    raise ProgramError('Курс цієї валюти недоступний')
                # Rates share a single numeraire; bank snapshots use EUR.
                a, b = D(rows[source]['rate']), D(rows[target]['rate'])
                result = value if source == target else value * a / b
            else:
                units = dict(UNITS.get(category, ()))
                if source not in units or target not in units:
                    raise ProgramError('Невідома одиниця')
                if category == 'Температура':
                    result = temperature(value, source, target)
                else:
                    a, b = ratio(units[source]); c, d = ratio(units[target])
                    result = value if source == target else value * a * d / (b * c)
            return formatted(result)
    except DecimalException as error:
        raise ProgramError('Не вдалося обчислити результат') from error


def kyiv_date(now):
    return datetime.fromtimestamp(now, ZoneInfo('Europe/Kyiv')).date()


def valid_rate(value):
    if type(value) not in (int, D, str):
        raise ProgramError('Некоректний курс')
    if isinstance(value, str) and (len(value) > 80 or ',' in value or not NUMBER.fullmatch(value)):
        raise ProgramError('Некоректний курс')
    try:
        v = D(value)
    except DecimalException as error:
        raise ProgramError('Некоректний курс') from error
    if not v.is_finite() or not D('0.000000000001') <= v <= D('1000000000000') or len(v.as_tuple().digits) > 40:
        raise ProgramError('Некоректний курс')
    return str(v)


def label(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 120 or any(not c.isprintable() for c in value):
        raise ProgramError('Некоректна назва валюти')
    return value


def json_data(raw, limit=MAX_BYTES):
    if not isinstance(raw, bytes) or len(raw) > limit:
        raise ProgramError('Завелика відповідь')
    return json.loads(raw.decode('utf-8'), parse_float=D, object_pairs_hook=unique_pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ProgramError('Некоректне число JSON')))


def parse_rates(raw, expected):
    payload = json_data(raw)
    if type(payload) is not list or not 1 <= len(payload) <= 250:
        raise ProgramError('Порожній або пошкоджений список НБУ')
    rates = {'UAH': {'name': 'Гривня', 'rate': '1'}}
    for row in payload:
        if type(row) is not dict:
            raise ProgramError('Некоректний запис НБУ')
        code = row.get('cc')
        if not isinstance(code, str) or not CODE.fullmatch(code):
            raise ProgramError('Некоректний код валюти')
        if code in NON_CURRENCY:
            continue
        if code in rates or row.get('exchangedate') != expected.strftime('%d.%m.%Y'):
            raise ProgramError('Повторний або застарілий курс НБУ')
        # The range API explicitly provides rate_per_unit. Never infer units
        # from a currency code or accidentally use the lot rate.
        if type(row.get('units')) is not int or not 1 <= row['units'] <= 1000000:
            raise ProgramError('Некоректна кількість одиниць НБУ')
        rates[code] = {'name': label(row.get('txt')), 'rate': valid_rate(row.get('rate_per_unit'))}
    if not {'USD', 'EUR'} <= rates.keys():
        raise ProgramError('Неповний список курсів НБУ')
    return rates


# Explicit ISO 3166 -> ISO 4217 table for supported currencies and common
# destinations. Unmapped countries are labelled as such, never geolocated.
# Bulgaria adopted EUR on 2026-01-01. Territories with a distinct currency
# are not inferred from the administering country.
COUNTRY_CURRENCY = {}
for currency, countries in {
    'EUR': 'AD AT BE BG HR CY EE FI FR DE GR IE IT LV LT LU MT MC ME NL PT SK SI ES SM VA XK AX BL GF GP MQ RE MF PM YT TF',
    'USD': 'US AS BQ EC FM GU MH MP PR PW SV TC TL UM VG VI',
    'PLN': 'PL', 'UAH': 'UA', 'GBP': 'GB GG IM JE', 'CHF': 'CH LI',
    'CZK': 'CZ', 'DKK': 'DK FO GL', 'HUF': 'HU', 'RON': 'RO', 'SEK': 'SE',
    'ISK': 'IS', 'NOK': 'NO SJ', 'TRY': 'TR', 'AUD': 'AU CC CX HM KI NR NF TV',
    'BRL': 'BR', 'CAD': 'CA', 'CNY': 'CN', 'HKD': 'HK', 'IDR': 'ID', 'ILS': 'IL PS',
    'INR': 'IN', 'JPY': 'JP', 'KRW': 'KR', 'MXN': 'MX', 'MYR': 'MY', 'NZD': 'NZ CK NU PN TK',
    'PHP': 'PH', 'SGD': 'SG', 'THB': 'TH', 'ZAR': 'ZA', 'AED': 'AE', 'AFN': 'AF',
    'ALL': 'AL', 'AMD': 'AM', 'AOA': 'AO', 'ARS': 'AR', 'AWG': 'AW', 'AZN': 'AZ',
    'BAM': 'BA', 'BBD': 'BB', 'BDT': 'BD', 'BHD': 'BH', 'BIF': 'BI', 'BMD': 'BM',
    'BND': 'BN', 'BOB': 'BO', 'BSD': 'BS', 'BTN': 'BT', 'BWP': 'BW', 'BYN': 'BY',
    'BZD': 'BZ', 'CDF': 'CD', 'CLP': 'CL', 'COP': 'CO', 'CRC': 'CR', 'CUP': 'CU',
    'CVE': 'CV', 'DJF': 'DJ', 'DOP': 'DO', 'DZD': 'DZ', 'EGP': 'EG', 'ERN': 'ER',
    'ETB': 'ET', 'FJD': 'FJ', 'FKP': 'FK', 'GEL': 'GE', 'GHS': 'GH', 'GIP': 'GI',
    'GMD': 'GM', 'GNF': 'GN', 'GTQ': 'GT', 'GYD': 'GY', 'HNL': 'HN', 'HTG': 'HT',
    'IQD': 'IQ', 'IRR': 'IR', 'JMD': 'JM', 'JOD': 'JO', 'KES': 'KE', 'KGS': 'KG',
    'KHR': 'KH', 'KMF': 'KM', 'KPW': 'KP', 'KWD': 'KW', 'KYD': 'KY', 'KZT': 'KZ',
    'LAK': 'LA', 'LBP': 'LB', 'LKR': 'LK', 'LRD': 'LR', 'LSL': 'LS', 'LYD': 'LY',
    'MAD': 'MA EH', 'MDL': 'MD', 'MGA': 'MG', 'MKD': 'MK', 'MMK': 'MM', 'MNT': 'MN',
    'MOP': 'MO', 'MRU': 'MR', 'MUR': 'MU', 'MVR': 'MV', 'MWK': 'MW', 'MZN': 'MZ',
    'NAD': 'NA', 'NGN': 'NG', 'NIO': 'NI', 'NPR': 'NP', 'OMR': 'OM', 'PAB': 'PA',
    'PEN': 'PE', 'PGK': 'PG', 'PKR': 'PK', 'PYG': 'PY', 'QAR': 'QA', 'RSD': 'RS',
    'RUB': 'RU', 'RWF': 'RW', 'SAR': 'SA', 'SBD': 'SB', 'SCR': 'SC', 'SDG': 'SD',
    'SHP': 'SH', 'SLE': 'SL', 'SOS': 'SO', 'SRD': 'SR', 'SSP': 'SS', 'STN': 'ST',
    'SYP': 'SY', 'SZL': 'SZ', 'TJS': 'TJ', 'TMT': 'TM', 'TND': 'TN', 'TOP': 'TO',
    'TTD': 'TT', 'TWD': 'TW', 'TZS': 'TZ', 'UGX': 'UG', 'UYU': 'UY', 'UZS': 'UZ',
    'VES': 'VE', 'VND': 'VN', 'VUV': 'VU', 'WST': 'WS', 'XAF': 'CM CF TD CG GQ GA',
    'XCD': 'AI AG DM GD KN LC MS VC', 'XCG': 'CW SX', 'XOF': 'BJ BF CI GW ML NE SN TG',
    'XPF': 'NC PF WF', 'YER': 'YE', 'ZMW': 'ZM', 'ZWG': 'ZW',
}.items():
    COUNTRY_CURRENCY.update((cc, currency) for cc in countries.split())

COUNTRY_NAMES = {'DE':'Німеччина','PL':'Польща','UA':'Україна','US':'США','GB':'Велика Британія',
                 'FR':'Франція','IT':'Італія','ES':'Іспанія','AT':'Австрія','CH':'Швейцарія',
                 'CZ':'Чехія','CA':'Канада','JP':'Японія','BG':'Болгарія'}
NAMES = dict(EUR='Євро', USD='Долар США', UAH='Гривня', PLN='Злотий', GBP='Фунт стерлінгів',
             CHF='Швейцарський франк', CAD='Канадський долар', CZK='Чеська крона', JPY='Єна',
             AUD='Австралійський долар', DKK='Данська крона', HUF='Форинт', RON='Румунський лей',
             SEK='Шведська крона', ISK='Ісландська крона', NOK='Норвезька крона', TRY='Турецька ліра',
             BRL='Бразильський реал', CNY='Юань', HKD='Гонконгський долар', IDR='Індонезійська рупія',
             ILS='Новий ізраїльський шекель', INR='Індійська рупія', KRW='Південнокорейська вона',
             MXN='Мексиканське песо', MYR='Малайзійський рингіт', NZD='Новозеландський долар',
             PHP='Філіппінське песо', SGD='Сінгапурський долар', THB='Бат', ZAR='Ранд')
POPULAR = ('EUR','USD','UAH','PLN','GBP','CHF','CAD','CZK','JPY','AUD')
SOURCE_NAMES = {'ECB':'ЄЦБ','NBU':'НБУ','NBP':'NBP'}
BASES = {'ECB':'EUR','NBU':'UAH','NBP':'PLN'}
ZONES = {'ECB':'Europe/Berlin','NBU':'Europe/Kyiv','NBP':'Europe/Warsaw'}
ECB_URL = 'https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml'
NBP_URL = 'https://api.nbp.pl/api/exchangerates/tables/A/?format=json'
RETRY = 15 * 60
MAX_CACHE = 256 * 1024


def system_zone():
    # Do not resolve the symlink's target through tzdata's aliases: e.g.
    # Europe/Busingen may share the clock rules of another country.
    try:
        target = os.readlink('/etc/localtime')
        path = os.path.abspath(os.path.join('/etc', target))
        prefix = '/usr/share/zoneinfo/'
        if path.startswith(prefix):
            value = path[len(prefix):]
            ZoneInfo(value)
            return value
    except (OSError, ValueError, KeyError):
        pass
    # Some Debian installations use a regular /etc/localtime file.
    try:
        with open('/etc/timezone', encoding='ascii') as f:
            value = f.read(256).strip()
        ZoneInfo(value)
        return value
    except (OSError, ValueError, KeyError):
        return ''


def location(zone, root=Path('/usr/share/zoneinfo')):
    if not isinstance(zone, str) or not zone:
        return ('', 'EUR', 'країну не визначено')
    if zone == 'Europe/Kiev':
        zone = 'Europe/Kyiv'
    countries = []
    # zone.tab has one country per explicitly named zone; zone1970.tab may
    # group several countries. Prefer the former, never pick an arbitrary one.
    for filename in ('zone.tab','zone1970.tab'):
        try:
            with (Path(root)/filename).open(encoding='utf-8') as f:
                for line in f:
                    if not line.startswith('#'):
                        fields = line.rstrip('\n').split('\t')
                        if len(fields) >= 3 and fields[2] == zone:
                            countries.extend(fields[0].split(','))
            if countries:
                break
        except (OSError, UnicodeError):
            continue
    countries = sorted(set(countries))
    if len(countries) != 1:
        currencies = {COUNTRY_CURRENCY.get(c) for c in countries}
        return ('', next(iter(currencies)) if len(currencies)==1 and None not in currencies else 'EUR',
                'країну не визначено')
    cc = countries[0]
    name = COUNTRY_NAMES.get(cc, cc)
    if name == cc:
        try:
            with (Path(root)/'iso3166.tab').open(encoding='utf-8') as f:
                for line in f:
                    if line.startswith(cc+'\t'):
                        name = line.strip().split('\t',1)[1]
                        break
        except (OSError, UnicodeError):
            pass
    currency = COUNTRY_CURRENCY.get(cc)
    return cc, currency or 'EUR', name if currency else name + ': валюту не визначено'


def easter(year):
    # Gregorian computus (Meeus/Jones/Butcher).
    a=year%19; b,c=divmod(year,100); d,e=divmod(b,4)
    f=(b+8)//25; g=(b-f+1)//3; h=(19*a+b-d-g+15)%30
    i,k=divmod(c,4); l=(32+2*e+2*i-h-k)%7; m=(a+11*h+22*l)//451
    month, day=divmod(h+l-7*m+114,31)
    return date(year,month,day+1)


def working_day(source, day):
    if day.weekday() >= 5:
        return False
    md = (day.month, day.day)
    if source == 'ECB':
        return md not in {(1,1),(5,1),(12,25),(12,26)} and day not in {
            easter(day.year)-timedelta(days=2),easter(day.year)+timedelta(days=1)}
    if source == 'NBP':
        return md not in {(1,1),(1,6),(5,1),(5,3),(8,15),(11,1),(11,11),(12,24),(12,25),(12,26)} and day not in {
            easter(day.year)+timedelta(days=1),easter(day.year)+timedelta(days=60)}
    # NBU's effective-date API includes weekends/holidays. Ukraine's bank
    # calendar can change during martial law. Do not invent a holiday list.
    return True


def expected_day(source, now):
    local = datetime.fromtimestamp(now, ZoneInfo(ZONES[source]))
    today = local.date()
    day = today
    if source != 'NBU':
        cutoff = (16,15) if source == 'ECB' else (12,15)
        if (local.hour,local.minute) < cutoff:
            day -= timedelta(days=1)
    while not working_day(source,day):
        day -= timedelta(days=1)
    if source == 'NBU':
        # Monthly rates take effect on day 1 even if it is a weekend.
        day = max(day,today.replace(day=1))
    return day


def iso_day(value):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',value):
        raise ProgramError('Некоректна дата курсу')
    return date.fromisoformat(value)


def checked_rows(rows, base):
    if type(rows) is not dict or not 1 <= len(rows) <= 251 or not {base,'EUR','USD'} <= rows.keys():
        raise ProgramError('Неповний список курсів')
    for code,row in rows.items():
        if not isinstance(code,str) or not CODE.fullmatch(code) or code in NON_CURRENCY or type(row) is not dict or set(row)!={'name','rate'}:
            raise ProgramError('Некоректна валюта')
        label(row['name'])
        if not isinstance(row['rate'],str):
            raise ProgramError('Некоректний курс')
        valid_rate(row['rate'])
    if D(rows[base]['rate']) != 1:
        raise ProgramError('Некоректна базова валюта')
    return rows


def parse_ecb(raw):
    # Strict UTF-8 + prohibit DTD, entities and other declarations BEFORE
    # ElementTree sees the document. Bounded size, exact namespaces/shape.
    if not isinstance(raw,bytes) or len(raw)>MAX_BYTES:
        raise ProgramError('Завелика відповідь ЄЦБ')
    xml = raw.decode('utf-8-sig')
    if '<!' in xml or '\x00' in xml or re.search(r'encoding\s*=\s*[\"\'](?!utf-8[\"\'])',xml,re.I):
        raise ProgramError('Неприпустимий XML ЄЦБ')
    try:
        root=ET.fromstring(xml)
    except ET.ParseError as error:
        raise ProgramError('Пошкоджена відповідь ЄЦБ') from error
    envelope='{http://www.gesmes.org/xml/2002-08-01}Envelope'
    cube='{http://www.ecb.int/vocabulary/2002-08-01/eurofxref}Cube'
    outer=root.findall(cube)
    if root.tag!=envelope or len(outer)!=1 or len(outer[0])!=1 or outer[0][0].tag!=cube:
        raise ProgramError('Некоректний формат ЄЦБ')
    table=outer[0][0]
    day=iso_day(table.get('time'))
    if not 1<=len(table)<=250:
        raise ProgramError('Неповний список ЄЦБ')
    rows={'EUR':{'name':NAMES['EUR'],'rate':'1'}}
    with localcontext() as ctx:
        ctx.prec=50
        for item in table:
            code=item.get('currency')
            if item.tag!=cube or len(item) or not isinstance(code,str) or not CODE.fullmatch(code) or code in rows or code in NON_CURRENCY:
                raise ProgramError('Некоректний запис ЄЦБ')
            # ECB quotes currency units per EUR, invert to EUR per unit.
            value=D(valid_rate(item.get('rate')))
            rows[code]={'name':NAMES.get(code,code),'rate':str(1/value)}
    # Internal reciprocals can have 50 digits; keep them at 40 for cache
    # validation; this exceeds final output precision (28 digits).
    with localcontext() as ctx:
        ctx.prec=40
        for row in rows.values():row['rate']=str(+D(row['rate']))
    checked_rows(rows,'EUR')
    if 'PLN' not in rows or 'JPY' not in rows:
        raise ProgramError('Неповний список ЄЦБ')
    return day,rows


def parse_nbp(raw):
    obj=json_data(raw)
    if type(obj) is not list or len(obj)!=1 or type(obj[0]) is not dict or obj[0].get('table')!='A':
        raise ProgramError('Некоректна таблиця NBP')
    day=iso_day(obj[0].get('effectiveDate'))
    data=obj[0].get('rates')
    if type(data) is not list or not 1<=len(data)<=250:
        raise ProgramError('Порожня таблиця NBP')
    rows={'PLN':{'name':NAMES['PLN'],'rate':'1'}}
    for row in data:
        if type(row) is not dict or not isinstance(row.get('code'),str) or not CODE.fullmatch(row['code']):
            raise ProgramError('Некоректний запис NBP')
        code=row['code']
        if code in NON_CURRENCY:continue
        if code in rows:raise ProgramError('Повторна валюта NBP')
        rows[code]={'name':NAMES.get(code,label(row.get('currency'))),'rate':valid_rate(row.get('mid'))}
    return day,checked_rows(rows,'PLN')


def currency_rows(rates, primary='EUR'):
    order=(primary,)+tuple(c for c in POPULAR if c!=primary)
    codes=sorted(rates,key=lambda c:(order.index(c) if c in order else len(order),c))
    return [{'key':c,'label':c+' · '+NAMES.get(c,rates[c]['name'])} for c in codes]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise OSError('Неочікуване перенаправлення')


def fetch_rates(source, day, *, opener=None, monotonic=time.monotonic):
    if source == 'ECB':url,accept=ECB_URL,'application/xml'
    elif source == 'NBP':url,accept=NBP_URL,'application/json'
    elif source == 'NBU':
        token=day.strftime('%Y%m%d')
        url,accept=f'{URL}?start={token}&end={token}&sort=cc&order=asc&json','application/json'
    else:raise ProgramError('Невідоме джерело')
    request=Request(url,headers={'Accept':accept,'User-Agent':'SKLO-PadOS/034b'})
    deadline=monotonic()+10
    # No redirect and no ambient proxy credentials. System TLS validation.
    opener=opener or build_opener(ProxyHandler({}),NoRedirect())
    with opener.open(request,timeout=5) as response:
        if response.status != 200:
            raise OSError('Неочікуваний HTTP статус')
        length=response.headers.get('Content-Length')
        if length is not None:
            if not re.fullmatch(r'[0-9]{1,10}',length) or int(length)>MAX_BYTES:
                raise ProgramError('Некоректний розмір відповіді')
            length=int(length)
        data=bytearray()
        while True:
            if monotonic()>deadline:raise TimeoutError('Таймаут курсів')
            chunk=response.read1(min(8192,MAX_BYTES+1-len(data)))
            if monotonic()>deadline:raise TimeoutError('Таймаут курсів')
            if not chunk:
                if length is not None and len(data)!=length:
                    raise HTTPException('Неповна відповідь')
                return bytes(data)
            data.extend(chunk)
            if len(data)>MAX_BYTES:raise ProgramError('Завелика відповідь')


def empty_snapshot():
    return {'date':'','rates':{},'attempted':None,'failed':False}


def empty_record():
    return {'version':2,'sources':{}}


def validate_record(obj, now):
    if type(obj) is not dict:
        raise ProgramError('Пошкоджений кеш')
    # Migrate the first release's NBU-only cache in memory, retain rates
    # offline. It is persisted atomically with the next attempted refresh.
    if type(obj.get('version')) is int and obj.get('version')==1 and set(obj)=={'version','attempted','date','rates','failed'}:
        obj={'version':2,'sources':{'NBU':{k:v for k,v in obj.items() if k!='version'}}}
    if set(obj)!=set(empty_record()) or type(obj['version']) is not int or obj['version']!=2 or type(obj['sources']) is not dict:
        raise ProgramError('Пошкоджений кеш')
    for source,snapshot in obj['sources'].items():
        if source not in BASES or type(snapshot) is not dict or set(snapshot)!=set(empty_snapshot()):
            raise ProgramError('Пошкоджений кеш джерела')
        attempted=snapshot['attempted']
        if (attempted is not None and (type(attempted) is not int or attempted<0)) or type(snapshot['failed']) is not bool:
            raise ProgramError('Некоректна спроба оновлення')
        if snapshot['rates']:
            today=datetime.fromtimestamp(now,ZoneInfo(ZONES[source])).date()
            if iso_day(snapshot['date'])>today:raise ProgramError('Майбутній курс')
            checked_rows(snapshot['rates'],BASES[source])
        elif snapshot['rates']!={} or snapshot['date']!='':
            raise ProgramError('Некоректний порожній кеш')
    return obj


def merge_rates(record, primary):
    """Coherent EUR numeraire. Prefer the local table when PLN/UAH is primary.

    Other currencies come from ECB first and NBU next; no synthetic quotes.
    Each row carries the actual bank and date of its normalization.
    """
    order=['ECB','NBU']
    if primary=='PLN':order=['NBP','ECB','NBU']
    elif primary=='UAH':order=['NBU','ECB']
    merged={}
    with localcontext() as ctx:
        ctx.prec=50
        for source in order:
            snapshot=record['sources'].get(source,empty_snapshot())
            rows=snapshot['rates']
            if not rows:continue
            eur=D(rows['EUR']['rate'])
            for code,row in rows.items():
                if code not in merged or (code == 'UAH' and source == 'NBU'):
                    merged[code]={'name':NAMES.get(code,row['name']), 'rate':str(D(row['rate'])/eur),
                                  'bank':source,'date':snapshot['date']}
    return merged


def pair_status(rates, source, target, now):
    rows=[rates[c] for c in (source,target) if c in rates]
    if len(rows)!=2:return 'Курс цієї пари недоступний'
    if source==target:return 'Однакова валюта · перерахунок 1:1'
    # EUR=1 is just the common bridge, not an additional bank observation.
    if source=='EUR' and target!='EUR':rows=rows[1:]
    elif target=='EUR' and source!='EUR':rows=rows[:1]
    keys=list(dict.fromkeys((r['bank'],r['date']) for r in rows))
    parts=[]
    for bank,day in keys:
        today=datetime.fromtimestamp(now,ZoneInfo(ZONES[bank])).date()
        stale=(today-iso_day(day)).days>3
        parts.append(SOURCE_NAMES[bank]+' · '+day+(' (застарілі)' if stale else ''))
    if len(parts)>1:
        prefix='Розрахунковий крос-курс через EUR · '
    elif BASES[keys[0][0]] in (source,target):
        prefix='Офіційний курс '
    else:
        prefix='Розрахунковий крос-курс · '
    return prefix+'; '.join(parts)


class RateService:
    """One worker, one newest snapshot per source; no background schedule."""
    parts=('.cache','sklo-shell')
    filename='rates.json'

    def __init__(self,home,*,clock=time.time,fetch=fetch_rates,zone=system_zone,zone_root=Path('/usr/share/zoneinfo')):
        self.home,self.clock,self.fetch=Path(home),clock,fetch
        self.zone,self.zone_root=zone,zone_root
        self.record=None
        self.warning=''
        self.last_zone=None

    def _load(self,now):
        try:
            with directory(self.home,self.parts) as fd:raw,_=read_file(fd,self.filename,MAX_CACHE)
            return validate_record(json_data(raw, MAX_CACHE),now)
        except FileNotFoundError:return empty_record()
        except (OSError,ValueError,DecimalException,RecursionError):
            self.warning='Не вдалося прочитати кеш курсів'
            return empty_record()

    def _save(self):
        try:
            raw=(json.dumps(self.record,ensure_ascii=False,separators=(',',':'))+'\n').encode('utf-8')
            if len(raw)>MAX_CACHE:raise ProgramError('Завеликий кеш')
            with directory(self.home,self.parts,True) as fd:atomic_write(fd,self.filename,raw)
            self.warning=''
        except (OSError,ValueError):self.warning='Не вдалося зберегти кеш курсів'

    def _view(self, loc, wanted, limited=()):
        rates=merge_rates(self.record,loc[1])
        failed=[SOURCE_NAMES[s] for s in wanted if self.record['sources'].get(s,{}).get('failed')]
        warning=' · '.join(filter(None,['Не вдалося оновити: '+', '.join(failed) if failed else '',
            'Повтор не раніше ніж через 15 хв: '+', '.join(limited) if limited else '',self.warning]))
        return loc,rates,warning

    def refresh(self, force=False, cancel=None, publish=None, zone_change_only=False):
        now=int(self.clock())
        zone=self.zone()
        changed_zone=zone!=self.last_zone
        self.last_zone=zone
        loc=location(zone,self.zone_root)
        if self.record is None:self.record=self._load(now)
        # A backwards wall-clock change must not display future effective dates.
        # Drop only offending source snapshots, retain the others.
        for source,snapshot in list(self.record['sources'].items()):
            try:validate_record({'version':2,'sources':{source:snapshot}},now)
            except (ValueError,DecimalException):del self.record['sources'][source]
        wanted=['ECB','NBU']
        if loc[1]=='PLN':wanted=['NBP','ECB','NBU']
        elif loc[1]=='UAH':wanted=['NBU','ECB']
        # Deliver an existing cache promptly, before any slow network read.
        if publish is not None and not (cancel is not None and cancel.is_set()):
            publish(self._view(loc,wanted))
        if zone_change_only and not changed_zone:
            return self._view(loc,wanted)
        limited=[]
        for source in wanted:
            if cancel is not None and cancel.is_set():break
            now=int(self.clock()); due=expected_day(source,now)
            previous=self.record['sources'].get(source,empty_snapshot())
            attempted=previous['attempted']
            if attempted is not None and 0<=now-attempted<RETRY:
                if force:limited.append(SOURCE_NAMES[source])
                continue
            if not force and previous['date']>=due.isoformat():continue
            try:
                raw=self.fetch(source,due)
                if source=='ECB':day,rates=parse_ecb(raw)
                elif source=='NBP':day,rates=parse_nbp(raw)
                else:day,rates=due,parse_rates(raw,due)
                today=datetime.fromtimestamp(now,ZoneInfo(ZONES[source])).date()
                if not due-timedelta(days=7)<=day<=today or day.isoformat()<previous['date']:
                    raise ProgramError('Застарілий або майбутній курс')
                current={'date':day.isoformat(),'rates':rates,'attempted':now,'failed':day<due}
            except (OSError,ValueError,DecimalException,RecursionError,HTTPException):
                current=dict(previous,attempted=now,failed=True)
            current['attempted']=max(0,int(self.clock()))
            self.record['sources'][source]=current
            self._save()
            if publish is not None and not (cancel is not None and cancel.is_set()):
                publish(self._view(loc,wanted))
        return self._view(loc,wanted,limited)
