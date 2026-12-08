# SPDX-License-Identifier: GPL-2.0-or-later
"""Read-only YouTube Data API. No media extraction, cookies or video storage."""
from collections import OrderedDict
from contextlib import contextmanager, closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from zoneinfo import ZoneInfo

SCOPE = 'https://www.googleapis.com/auth/youtube.readonly'
AUTH = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN = 'https://oauth2.googleapis.com/token'
REVOKE = 'https://oauth2.googleapis.com/revoke'
API = 'https://youtube.googleapis.com/youtube/v3/'
VIDEO = re.compile(r'[A-Za-z0-9_-]{11}\Z')
IDENT = re.compile(r'[A-Za-z0-9_-]{1,128}\Z')
MAX_BODY = 2 * 1024 * 1024
ATTRS = {'application': 'dev.sklo.youtube', 'purpose': 'oauth-readonly-v1'}


class YoutubeError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def transport(method, url, headers=None, form=None):
    """Fixed HTTPS endpoints only; return sanitized status, never log bodies."""
    req = Request(url, data=urlencode(form).encode('ascii') if form is not None else None,
                  headers=headers or {}, method=method)
    try:
        opener = build_opener(NoRedirect())
        try:
            response = opener.open(req, timeout=8)
        except HTTPError as exc:
            response = exc
        with response:
            data = response.read(MAX_BODY + 1)
            if len(data) > MAX_BODY:
                raise YoutubeError('Відповідь сервера завелика')
            return response.status, response.headers.get('ETag', ''), data
    except (OSError, URLError, ValueError):
        raise YoutubeError('Мережа недоступна або відповідь перервана') from None


def obj(data):
    try:
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except (ValueError, UnicodeError, RecursionError):
        raise YoutubeError('Некоректна відповідь сервера') from None


def credential(value, maximum=8192):
    return isinstance(value, str) and 0 < len(value) <= maximum and all(32 < ord(c) < 127 for c in value)


def credentials(client_id, client_secret):
    if not (credential(client_id, 256) and client_id.endswith('.apps.googleusercontent.com')
            and credential(client_secret, 256)):
        raise YoutubeError('Потрібні Client ID і Client secret типу Desktop app')
    return {'client_id': client_id, 'client_secret': client_secret}


def pkce():
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
    return verifier, challenge


def authorization_url(client_id, redirect, challenge, state):
    return AUTH + '?' + urlencode(dict(client_id=client_id, redirect_uri=redirect,
        response_type='code', scope=SCOPE, code_challenge=challenge, code_challenge_method='S256',
        state=state, access_type='offline', prompt='consent', include_granted_scopes='false'))


class CallbackServer(HTTPServer):
    def __init__(self, state):
        self.state, self.result = state, None
        super().__init__(('127.0.0.1', 0), Callback)
        self.timeout = .25

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(1)
        return sock, addr

    def handle_error(self, request, client_address):
        pass  # no callback URL or traceback in logs

    @property
    def redirect(self):
        return f'http://127.0.0.1:{self.server_port}/callback'


class Callback(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        result = None
        try:
            url = urlsplit(self.path)
            q = parse_qs(url.query, max_num_fields=16, keep_blank_values=True)
            if (len(self.path) <= 8192 and url.path == '/callback' and not url.netloc and not url.scheme
                    and self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'
                    and len(q.get('state', [])) == 1 and q['state'][0].isascii()
                    and hmac.compare_digest(q['state'][0], self.server.state)):
                if 'error' in q and 'code' not in q:
                    result = ('error', '')
                elif 'error' not in q and len(q.get('code', [])) == 1 and credential(q['code'][0], 4096):
                    result = ('code', q['code'][0])
        except (ValueError, TypeError):
            pass
        if result is not None:
            self.server.result = result
        message = ('Return to SKLO Pad OS.' if result else 'Invalid callback.').encode('ascii')
        self.send_response(200 if result else 400)
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Length', str(len(message)))
        self.end_headers()
        self.wfile.write(message)


def check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise YoutubeError('Скасовано')


def exchange(form, http=transport):
    status, _, data = http('POST', TOKEN, {'Accept': 'application/json'}, form)
    value = obj(data)
    if status != 200:
        if value.get('error') == 'invalid_grant':
            raise YoutubeError('Дозвіл Google відкликано або він сплив. Підключіть обліковий запис знову')
        raise YoutubeError('Google не надав токен; перевірте OAuth-клієнт і дозвіл')
    if (not credential(value.get('access_token')) or text(value.get('token_type'), 20).lower() != 'bearer'
            or type(value.get('expires_in')) is not int or not 1 <= value['expires_in'] <= 86400
            or ('scope' in value and value['scope'] != SCOPE)
            or ('refresh_token' in value and not credential(value['refresh_token']))):
        raise YoutubeError('Некоректний токен або область доступу Google')
    return value


def revoke(token, http=transport):
    status, _, data = http('POST', REVOKE, None, {'token': token})
    if status == 200:
        return
    if status == 400 and obj(data).get('error') == 'invalid_token':
        return
    raise YoutubeError('Не вдалося відкликати дозвіл Google')


def authorize(client, open_browser, cancel, http=transport, timeout=180):
    verifier, challenge = pkce()
    state = secrets.token_urlsafe(32)
    with CallbackServer(state) as server:
        check_cancel(cancel)
        if not open_browser(authorization_url(client['client_id'], server.redirect, challenge, state)):
            raise YoutubeError('Не вдалося відкрити браузер')
        deadline = time.monotonic() + timeout
        while server.result is None:
            check_cancel(cancel)
            if time.monotonic() >= deadline:
                raise YoutubeError('Час входу вичерпано')
            server.handle_request()
        check_cancel(cancel)
        if server.result[0] != 'code':
            raise YoutubeError('Доступ Google не надано')
        value = exchange(dict(client, code=server.result[1], code_verifier=verifier,
                              redirect_uri=server.redirect, grant_type='authorization_code'), http)
    if not value.get('refresh_token'):
        raise YoutubeError('Google не надав refresh-токен; повторіть надання дозволу')
    if cancel is not None and cancel.is_set():
        # Consent may have succeeded while the UI was closing; do not retain it.
        try:
            revoke(value['refresh_token'], http)
        finally:
            check_cancel(cancel)
    return value


class SecretStore:
    """Only a pre-existing, unlocked Secret Service default collection; no plaintext fallback."""
    @contextmanager
    def collection(self):
        try:
            import secretstorage
            from secretstorage.collection import get_collection_by_alias
            with closing(secretstorage.dbus_init()) as bus:
                collection = get_collection_by_alias(bus, 'default')
                if collection.is_locked():
                    raise YoutubeError('Відкрийте й розблокуйте базу KeePassXC')
                yield collection
        except YoutubeError:
            raise
        except Exception:
            raise YoutubeError('Secret Service недоступний; відкрийте KeePassXC у цьому сеансі') from None

    def load(self):
        with self.collection() as collection:
            items = list(collection.search_items(ATTRS))
            if not items:
                return None
            if len(items) != 1 or items[0].is_locked():
                raise YoutubeError('Неоднозначний або заблокований запис KeePassXC')
            raw = items[0].get_secret()
            if len(raw) > 32768:
                raise YoutubeError('Некоректний запис KeePassXC')
            data = obj(raw)
            client = credentials(data.get('client_id'), data.get('client_secret'))
            if not credential(data.get('refresh_token')):
                raise YoutubeError('Некоректний запис KeePassXC')
            return dict(client, refresh_token=data['refresh_token'])

    def save(self, data):
        with self.collection() as collection:
            collection.create_item('SKLO YouTube (readonly)', ATTRS, json.dumps(data).encode('utf-8'), replace=True)

    def delete(self):
        with self.collection() as collection:
            for item in collection.search_items(ATTRS):
                item.delete()


class Quota:
    """Conservative local estimate; Google Cloud is authoritative; separate search bucket."""
    def __init__(self, day=lambda: datetime.now(ZoneInfo('America/Los_Angeles')).date()):
        self.day = day
        self.date = day()
        self.units = self.search = 0

    def charge(self, endpoint):
        now = self.day()
        if now != self.date:
            self.date, self.units, self.search = now, 0, 0
        if endpoint == 'search':
            if self.search >= 100:
                raise YoutubeError('Локальна межа пошуку: 100 запитів на добу')
            self.search += 1
        else:
            if self.units >= 10000:
                raise YoutubeError('Локальна межа API: 10 000 одиниць на добу')
            self.units += 1


class Api:
    ENDPOINTS = frozenset({'subscriptions', 'playlists', 'playlistItems', 'channels', 'search', 'videos'})

    def __init__(self, access, quota, http=transport, clock=time.monotonic):
        self.access, self.quota, self.http, self.clock = access, quota, http, clock
        self.cache = OrderedDict()
        self.bytes = 0

    def clear(self):
        self.cache.clear()
        self.bytes = 0

    def get(self, endpoint, cancel=None, **params):
        if endpoint not in self.ENDPOINTS:
            raise YoutubeError('Метод API не дозволений')
        check_cancel(cancel)
        url = API + endpoint + '?' + urlencode(sorted(params.items()))
        old = self.cache.get(url)
        if old is not None and self.clock() - old[0] < 60:
            self.access()  # do not serve cached data after token refresh failure
            self.cache.move_to_end(url)
            return obj(old[2])
        headers = {'Accept': 'application/json'}
        if old and old[1]:
            headers['If-None-Match'] = old[1]
        for attempt in range(2):
            check_cancel(cancel)
            headers['Authorization'] = 'Bearer ' + self.access(attempt == 1)
            self.quota.charge(endpoint)
            status, etag, raw = self.http('GET', url, headers, None)
            if status != 401:
                break
        check_cancel(cancel)
        if status == 304 and old:
            etag, raw = old[1], old[2]
        elif status != 200:
            try:
                reason = obj(raw).get('error', {}).get('errors', [{}])[0].get('reason', '')
            except (YoutubeError, TypeError, IndexError, AttributeError):
                reason = ''
            if reason in ('quotaExceeded', 'dailyLimitExceeded', 'rateLimitExceeded', 'userRateLimitExceeded') or status == 429:
                raise YoutubeError('Квота або ліміт частоти YouTube вичерпано')
            if status == 401:
                self.clear()
                raise YoutubeError('Доступ Google недійсний; підключіть обліковий запис знову')
            if status == 403:
                raise YoutubeError('YouTube відмовив у доступі; перевірте API та дозволи')
            raise YoutubeError('YouTube API тимчасово недоступний')
        value = obj(raw)
        if old:
            self.bytes -= len(old[2])
            del self.cache[url]
        if len(raw) <= 1024 * 1024:
            while self.cache and (len(self.cache) >= 16 or self.bytes + len(raw) > 2 * 1024 * 1024):
                _, item = self.cache.popitem(last=False)
                self.bytes -= len(item[2])
            self.cache[url] = (self.clock(), etag if len(etag) <= 256 else '', raw)
            self.bytes += len(raw)
        return value

    def page(self, endpoint, params, token='', cancel=None):
        if token:
            if not credential(token, 512):
                raise YoutubeError('Некоректна сторінка API')
            params = dict(params, pageToken=token)
        value = self.get(endpoint, cancel, **params)
        rows = value.get('items', [])
        nxt = value.get('nextPageToken', '')
        if not isinstance(rows, list) or len(rows) > 50 or (nxt and not credential(nxt, 512)):
            raise YoutubeError('Некоректна сторінка API')
        return [r for r in rows if isinstance(r, dict)], nxt


def text(value, limit=512):
    return value[:limit] if isinstance(value, str) else ''


def thumbnail(snippet):
    for key in ('medium', 'default', 'high'):
        value = snippet.get('thumbnails', {}).get(key, {}).get('url', '')
        if not isinstance(value, str) or len(value) > 1024:
            continue
        try:
            u = urlsplit(value)
            if u.scheme == 'https' and u.netloc in ('i.ytimg.com', 'yt3.ggpht.com', 'yt3.googleusercontent.com'):
                return value
        except ValueError:
            pass
    return ''


def row(ident, snippet, kind):
    pattern = VIDEO if kind == 'video' else IDENT
    if not isinstance(ident, str) or not pattern.fullmatch(ident) or not isinstance(snippet, dict):
        return None
    return dict(id=ident, kind=kind, title=text(snippet.get('title')) or 'Без назви',
                channel=text(snippet.get('videoOwnerChannelTitle') or snippet.get('channelTitle')),
                published=text(snippet.get('publishedAt'), 40), thumbnail=thumbnail(snippet), duration='')


def duration(value):
    match = re.fullmatch(r'PT(?:(\d{1,5})H)?(?:(\d{1,2})M)?(?:(\d{1,2})S)?', text(value, 40))
    if not match or not any(match.groups()):
        return ''
    h, m, s = (int(x or 0) for x in match.groups())
    return f'{h}:{m:02}:{s:02}' if h else f'{m}:{s:02}'


def watch_url(ident):
    if not isinstance(ident, str) or not VIDEO.fullmatch(ident):
        raise YoutubeError('Некоректне відео')
    return 'https://www.youtube.com/watch?v=' + ident


class Session:
    def __init__(self, store, quota, http=transport, clock=time.monotonic):
        self.store, self.http, self.clock = store, http, clock
        self.saved, self.access_token, self.expiry = None, '', 0
        self.api = Api(self.access, quota, http, clock)

    def clear(self):
        self.saved, self.access_token, self.expiry = None, '', 0
        self.api.clear()

    def load(self):
        self.clear()
        self.saved = self.store.load()
        return self.saved is not None

    def connect(self, client, browser, cancel):
        if self.store.load() is not None:
            raise YoutubeError('Спершу відключіть попередній обліковий запис')
        value = authorize(client, browser, cancel, self.http)
        data = dict(client, refresh_token=value['refresh_token'])
        try:
            check_cancel(cancel)
            self.store.save(data)
        except Exception:
            try:
                revoke(data['refresh_token'], self.http)
            except YoutubeError:
                pass
            raise
        self.clear()
        self.saved = data
        self._token(value)

    def _token(self, value):
        self.access_token, self.expiry = value['access_token'], self.clock() + max(0, value['expires_in'] - 60)

    def access(self, force=False):
        if self.saved is None:
            raise YoutubeError('Підключіть обліковий запис Google')
        if force or not self.access_token or self.clock() >= self.expiry:
            try:
                value = exchange(dict(self.saved, grant_type='refresh_token'), self.http)
            except YoutubeError:
                self.api.clear()
                self.access_token, self.expiry = '', 0
                raise
            if value.get('refresh_token'):
                data = dict(self.saved, refresh_token=value['refresh_token'])
                self.store.save(data)
                self.saved = data
            self._token(value)
        return self.access_token

    def disconnect(self):
        self.clear()
        data = self.store.load()
        warning = ''
        try:
            if data:
                revoke(data['refresh_token'], self.http)
        except YoutubeError:
            warning = 'Локальний дозвіл видалено. Відкличте доступ вручну в налаштуваннях Google'
        finally:
            self.clear()
            self.store.delete()
        return warning

    def identity(self, cancel=None, *, recheck=False):
        if recheck:
            self.access(True)
            self.api.clear()
        value = self.api.get('channels', cancel, part='snippet', mine='true',
                             fields='items(id,snippet(title))', maxResults=50)
        items = value.get('items', [])
        if not isinstance(items, list) or not items:
            raise YoutubeError('У цьому обліковому записі YouTube немає доступного каналу')
        # Never silently pick a channel if the API reports several identities.
        if len(items) != 1:
            raise YoutubeError('Google повернув кілька каналів; потрібен вибір облікового запису')
        channel = items[0]
        if not isinstance(channel, dict) or not isinstance(channel.get('id'), str) or not IDENT.fullmatch(channel['id']):
            raise YoutubeError('Невідома особа YouTube')
        return text(channel.get('snippet', {}).get('title')) or channel['id']

    def recent(self, channels, cancel=None):
        """Recent videos from at most ten explicitly visible subscribed channels."""
        ids = list(dict.fromkeys(r['id'] for r in channels[:10] if r.get('kind') == 'channel'
                                 and IDENT.fullmatch(r.get('id', ''))))
        if not ids:
            return []
        value = self.api.get('channels', cancel, part='contentDetails', id=','.join(ids),
                            fields='items(id,contentDetails(relatedPlaylists(uploads)))')
        candidates = []
        for item in value.get('items', [])[:10]:
            check_cancel(cancel)
            playlist = item.get('contentDetails', {}).get('relatedPlaylists', {}).get('uploads', '')
            if not isinstance(playlist, str) or not IDENT.fullmatch(playlist):
                continue
            data, _ = self.api.page('playlistItems', dict(part='snippet', maxResults=5, playlistId=playlist), cancel=cancel)
            candidates.extend(row(r.get('snippet', {}).get('resourceId', {}).get('videoId'),
                                  r.get('snippet', {}), 'video') for r in data)
        unique = {r['id']:r for r in candidates if r is not None}
        return self._videos(sorted(unique.values(), key=lambda r:r['published'], reverse=True)[:20], cancel)

    def _videos(self, rows, cancel):
        rows = [r for r in rows if r is not None]
        if rows:
            ids = ','.join(dict.fromkeys(r['id'] for r in rows))
            details = self.api.get('videos', cancel, part='contentDetails', id=ids,
                                   fields='items(id,contentDetails(duration))')
            lengths = {r['id']: duration(r.get('contentDetails', {}).get('duration'))
                       for r in details.get('items', []) if isinstance(r, dict) and 'id' in r}
            for r in rows:
                r['duration'] = lengths.get(r['id'], '')
        return rows

    def browse(self, kind, ident='', token='', cancel=None):
        common = dict(part='snippet', maxResults=20)
        if kind == 'subscriptions':
            data, nxt = self.api.page('subscriptions', dict(common, mine='true'), token, cancel)
            rows = [row(r.get('snippet', {}).get('resourceId', {}).get('channelId'), r.get('snippet', {}), 'channel') for r in data]
        elif kind == 'playlists':
            data, nxt = self.api.page('playlists', dict(common, mine='true'), token, cancel)
            rows = [row(r.get('id'), r.get('snippet', {}), 'playlist') for r in data]
        elif kind == 'search':
            if not isinstance(ident, str) or not 1 <= len(ident.strip()) <= 200:
                raise YoutubeError('Введіть запит до 200 символів')
            data, nxt = self.api.page('search', dict(common, q=ident.strip(), type='video'), token, cancel)
            rows = self._videos([row(r.get('id', {}).get('videoId'), r.get('snippet', {}), 'video') for r in data], cancel)
        elif kind in ('channel', 'playlist'):
            if not isinstance(ident, str) or not IDENT.fullmatch(ident):
                raise YoutubeError('Некоректний канал або плейлист')
            playlist = ident
            if kind == 'channel':
                channels = self.api.get('channels', cancel, part='contentDetails', id=ident,
                    fields='items(id,contentDetails(relatedPlaylists(uploads)))')
                items = channels.get('items', [])
                playlist = items[0].get('contentDetails', {}).get('relatedPlaylists', {}).get('uploads', '') if items else ''
                if not isinstance(playlist, str) or not IDENT.fullmatch(playlist):
                    raise YoutubeError('Плейлист завантажень каналу недоступний')
            data, nxt = self.api.page('playlistItems', dict(common, playlistId=playlist), token, cancel)
            rows = self._videos([row(r.get('snippet', {}).get('resourceId', {}).get('videoId'), r.get('snippet', {}), 'video') for r in data], cancel)
        else:
            raise YoutubeError('Невідома вкладка')
        return [r for r in rows if r is not None], nxt
