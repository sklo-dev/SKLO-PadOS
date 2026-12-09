# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded Decimal conversion and daily, private NBU rate snapshots."""
from datetime import datetime, date
from decimal import Decimal, DecimalException, localcontext
import json
from pathlib import Path
import re
import time
from urllib.request import build_opener, HTTPRedirectHandler, Request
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
                # UAH per ONE unit, not banknote lots; cross-rate via UAH.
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
        raise ProgramError('Некоректний курс НБУ')
    if isinstance(value, str) and (len(value) > 80 or not NUMBER.fullmatch(value)):
        raise ProgramError('Некоректний курс НБУ')
    v = D(value)
    if not v.is_finite() or not D('0.000000000001') <= v <= D('1000000000000') or len(v.as_tuple().digits) > 40:
        raise ProgramError('Некоректний курс НБУ')
    return str(v)


def label(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 120 or any(not c.isprintable() for c in value):
        raise ProgramError('Некоректна назва валюти')
    return value


def json_data(raw):
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ProgramError('Завелика відповідь НБУ')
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


def currency_rows(rates):
    codes = sorted(rates, key=lambda cc: (POPULAR.index(cc) if cc in POPULAR else len(POPULAR), cc))
    return [{'key': cc, 'label': cc + ' · ' + rates[cc]['name']} for cc in codes]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise OSError('Неочікуване перенаправлення НБУ')


def fetch_rates(day):
    token = day.strftime('%Y%m%d')
    url = f'{URL}?start={token}&end={token}&sort=cc&order=asc&json'
    request = Request(url, headers={'Accept': 'application/json', 'User-Agent': 'SKLO-PadOS/034'})
    deadline = time.monotonic() + 10
    with build_opener(NoRedirect()).open(request, timeout=5) as response:
        data = bytearray()
        while True:
            if time.monotonic() > deadline:
                raise TimeoutError('Таймаут НБУ')
            chunk = response.read1(min(8192, MAX_BYTES + 1 - len(data)))
            if not chunk:
                return bytes(data)
            data.extend(chunk)
            if len(data) > MAX_BYTES:
                raise ProgramError('Завелика відповідь НБУ')


def empty_record():
    return {'version': 1, 'attempted': None, 'date': '', 'rates': {}, 'failed': False}


def validate_record(obj, today):
    if (type(obj) is not dict or set(obj) != set(empty_record()) or type(obj['version']) is not int
            or obj['version'] != 1 or type(obj['failed']) is not bool
            or (obj['attempted'] is not None and (type(obj['attempted']) is not int or obj['attempted'] < 0))
            or type(obj['date']) is not str or type(obj['rates']) is not dict or len(obj['rates']) > 251):
        raise ProgramError('Пошкоджений кеш курсів')
    if not obj['rates']:
        if obj['date'] or (obj['attempted'] is not None and not obj['failed']):
            raise ProgramError('Пошкоджений кеш курсів')
        return obj
    if obj['attempted'] is None or not {'USD', 'EUR', 'UAH'} <= obj['rates'].keys():
        raise ProgramError('Неповний кеш курсів')
    day = date.fromisoformat(obj['date'])
    if day.isoformat() != obj['date'] or day > today:
        raise ProgramError('Некоректна дата кешу')
    for cc, row in obj['rates'].items():
        if not CODE.fullmatch(cc) or cc in NON_CURRENCY or type(row) is not dict or set(row) != {'name', 'rate'}:
            raise ProgramError('Некоректна валюта в кеші')
        if type(row['rate']) is not str:
            raise ProgramError('Некоректний курс у кеші')
        label(row['name']); valid_rate(row['rate'])
    if D(obj['rates']['UAH']['rate']) != 1:
        raise ProgramError('Некоректна базова валюта')
    return obj


class RateService:
    """Use only from one worker. Persist the attempt even on network failure."""
    parts = ('.cache', 'sklo-shell')
    filename = 'rates.json'

    def __init__(self, home, *, clock=time.time, fetch=fetch_rates):
        self.home, self.clock, self.fetch = Path(home), clock, fetch
        self.record = None
        self.warning = ''

    def _load(self, today):
        try:
            with directory(self.home, self.parts) as fd:
                raw, _ = read_file(fd, self.filename, MAX_BYTES)
            return validate_record(json_data(raw), today)
        except FileNotFoundError:
            return empty_record()
        except (OSError, ValueError, DecimalException, RecursionError):
            self.warning = 'Не вдалося прочитати кеш курсів'
            return empty_record()

    def refresh(self):
        now = int(self.clock())
        today = kyiv_date(now)
        if self.record is None:
            self.record = self._load(today)
        try:
            validate_record(self.record, today)
        except (ValueError, DecimalException):
            self.record = empty_record()
        previous = self.record
        attempted = previous['attempted']
        # At most one attempt per rolling 24 h, even if offline or restarted.
        # A backward wall-clock jump permits a new attempt rather than a lockout.
        if attempted is not None and 0 <= now - attempted < DAY:
            return previous, self.warning
        try:
            rates = parse_rates(self.fetch(today), today)
            current = {'version': 1, 'attempted': now, 'date': today.isoformat(), 'rates': rates, 'failed': False}
        except (OSError, ValueError, DecimalException, RecursionError):
            current = dict(previous, attempted=now, failed=True)
        self.record = current
        self.warning = ''
        try:
            raw = (json.dumps(current, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')
            if len(raw) > MAX_BYTES:
                raise ProgramError('Завеликий кеш')
            with directory(self.home, self.parts, True) as fd:
                atomic_write(fd, self.filename, raw)
        except (OSError, ValueError):
            self.warning = 'Не вдалося зберегти кеш курсів'
        return current, self.warning
