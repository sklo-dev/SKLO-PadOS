# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic Google responses and a real localhost callback; no real credentials."""
import base64
import hashlib
import json
from datetime import date
from threading import Event, Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

from youtube_backend import (Api, Quota, Session, YoutubeError, SCOPE, TOKEN, REVOKE,
                             credentials, authorize, exchange, pkce, row, duration, watch_url)

CLIENT = {'client_id':'fixture.apps.googleusercontent.com', 'client_secret':'not-a-real-secret'}
TOKENS = dict(access_token='fixture-access', refresh_token='fixture-refresh', token_type='Bearer', expires_in=3600, scope=SCOPE)
VIDEO = 'abcdefghijk'


def response(value, status=200, etag=''):
    return status, etag, json.dumps(value).encode()


class Store:
    def __init__(self, value=None): self.value = value
    def load(self): return None if self.value is None else dict(self.value)
    def save(self, value): self.value = dict(value)
    def delete(self): self.value = None


class OAuthTests(unittest.TestCase):
    def test_pkce(self):
        verifier, challenge = pkce()
        self.assertTrue(43 <= len(verifier) <= 128)
        self.assertEqual(challenge, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('='))
        self.assertNotEqual(pkce()[0], verifier)

    def test_callback_rejects_bad_state_and_exchanges_valid_code(self):
        callbacks, seen, errors = [], {}, []
        def browser(url):
            q = parse_qs(urlsplit(url).query)
            seen.update(q)
            self.assertEqual(q['scope'], [SCOPE])
            self.assertEqual(q['code_challenge_method'], ['S256'])
            self.assertNotIn('client_secret', q)
            redirect = q['redirect_uri'][0]
            self.assertEqual(urlsplit(redirect).hostname, '127.0.0.1')
            def visit():
                try:
                    with self.assertRaises(HTTPError) as exc:
                        urlopen(redirect + '?code=fixture-code&state=bad', timeout=2)
                    self.assertEqual(exc.exception.code, 400)
                    with urlopen(redirect + '?' + urlencode({'code':'fixture-code','state':q['state'][0]}), timeout=2) as r:
                        self.assertEqual(r.status, 200)
                        self.assertNotIn(b'fixture-code', r.read())
                except BaseException as e:
                    errors.append(e)
            t = Thread(target=visit); t.start(); callbacks.append(t)
            return True
        def http(method, url, headers, form):
            self.assertEqual((method,url), ('POST',TOKEN))
            self.assertEqual(form['code'], 'fixture-code')
            self.assertEqual(form['redirect_uri'], seen['redirect_uri'][0])
            self.assertEqual(base64.urlsafe_b64encode(hashlib.sha256(form['code_verifier'].encode()).digest()).decode().rstrip('='),seen['code_challenge'][0])
            return response(TOKENS)
        try:
            self.assertEqual(authorize(CLIENT,browser,Event(),http,timeout=4),TOKENS)
        finally:
            for t in callbacks: t.join(3)
        self.assertFalse(errors, errors)

    def test_cancellation_and_timeout(self):
        cancel=Event(); cancel.set()
        with self.assertRaisesRegex(YoutubeError,'Скасовано'):
            authorize(CLIENT,lambda u:self.fail('browser opened'),cancel)
        with self.assertRaisesRegex(YoutubeError,'вичерпано'):
            authorize(CLIENT,lambda u:True,Event(),timeout=.01)

    def test_denial_callback(self):
        threads=[]
        def browser(url):
            q=parse_qs(urlsplit(url).query)
            def visit():
                with urlopen(q['redirect_uri'][0]+'?'+urlencode({'error':'access_denied','state':q['state'][0]}),timeout=2) as r:
                    r.read()
            t=Thread(target=visit);t.start();threads.append(t);return True
        try:
            with self.assertRaisesRegex(YoutubeError,'не надано'):
                authorize(CLIENT,browser,Event(),lambda *args:self.fail('token exchanged'),timeout=3)
        finally:
            for t in threads:t.join(3)

    def test_token_errors_redacted_and_scope(self):
        for data in ({'error':'invalid_grant','error_description':'fixture-sensitive'}, {'error':'access_denied','error_description':'fixture-sensitive'}):
            with self.assertRaises(YoutubeError) as e:
                exchange({},lambda *args:response(data,400))
            self.assertNotIn('fixture-sensitive',str(e.exception))
        for changes in ({'scope': SCOPE+' extra'}, {'access_token':'bad\nheader'}, {'expires_in':True}, {'token_type':123}, {'refresh_token':None}):
            with self.subTest(changes=changes), self.assertRaises(YoutubeError):
                exchange({},lambda *args:response(dict(TOKENS,**changes)))
        with self.assertRaises(YoutubeError): credentials('fake','fake')

    def test_saved_session_refresh_revoke(self):
        store=Store(dict(CLIENT,refresh_token='fixture-refresh'))
        calls=[]
        def http(method,url,headers,form):
            calls.append((method,url,form))
            return response(TOKENS) if url==TOKEN else response({})
        session=Session(store,Quota(),http)
        self.assertTrue(session.load())
        self.assertEqual(session.access(),'fixture-access')
        self.assertEqual(session.access(),'fixture-access')
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0][2]['grant_type'],'refresh_token')
        self.assertEqual(session.disconnect(),'')
        self.assertEqual(calls[-1][1],REVOKE)
        self.assertIsNone(store.value)
        self.assertEqual(session.api.bytes,0)
        self.assertEqual(session.access_token,'')

    def test_failed_revoke_removes_local_data_and_warns(self):
        store=Store(dict(CLIENT,refresh_token='fixture-refresh'))
        session=Session(store,Quota(),lambda *a:response({},503))
        session.load()
        self.assertIn('вручну',session.disconnect())
        self.assertIsNone(store.value)

    def test_connect_store_failure_revokes(self):
        class FailingStore(Store):
            def save(self, value): raise YoutubeError('Locked')
        calls=[]
        session=Session(FailingStore(),Quota(),lambda *a:(calls.append(a) or response({})))
        with patch('youtube_backend.authorize',return_value=TOKENS),self.assertRaises(YoutubeError):
            session.connect(CLIENT,lambda x:True,Event())
        self.assertEqual(calls[0][1],REVOKE)
        self.assertIsNone(session.saved)


class ApiTests(unittest.TestCase):
    def test_pagination_etag_and_cache(self):
        calls=[]; now=[0.0]; q=Quota()
        def http(method,url,headers,form):
            calls.append((url,dict(headers)))
            if 'If-None-Match' in headers:return 304,'',b''
            token=parse_qs(urlsplit(url).query).get('pageToken',[''])[0]
            return response({'items':[{'id':token or 'first'}],'nextPageToken':'second' if not token else ''},etag='fixture-etag')
        api=Api(lambda force=False:'fixture-access',q,http,lambda:now[0])
        params={'part':'snippet','mine':'true'}
        self.assertEqual(api.page('playlists',params),([{'id':'first'}],'second'))
        self.assertEqual(api.page('playlists',params),([{'id':'first'}],'second'))
        self.assertEqual(len(calls),1)
        now[0]=61
        self.assertEqual(api.page('playlists',params),([{'id':'first'}],'second'))
        self.assertEqual(calls[-1][1]['If-None-Match'],'fixture-etag')
        self.assertEqual(api.page('playlists',params,'second'),([{'id':'second'}],''))
        self.assertEqual(q.units,3)
        api.clear();self.assertEqual((api.bytes,len(api.cache)),(0,0))

    def test_quota_reset_and_separate_buckets(self):
        today=[date(2026,12,8)];q=Quota(lambda:today[0])
        for _ in range(100):q.charge('search')
        with self.assertRaisesRegex(YoutubeError,'100 запитів'):q.charge('search')
        q.charge('videos');self.assertEqual(q.units,1)
        q.units=10000
        with self.assertRaisesRegex(YoutubeError,'10 000'):q.charge('videos')
        today[0]=date(2026,12,9);q.charge('search')
        self.assertEqual((q.search,q.units),(1,0))

    def test_401_retry_403_quota_and_no_write(self):
        q=Quota();calls=[];forces=[]
        def access(force=False):forces.append(force);return 'fixture-access'
        def http(*args):
            calls.append(args)
            if len(calls)==1:return response({},401)
            return response({'error':{'errors':[{'reason':'quotaExceeded','message':'secret-response'}]}},403)
        api=Api(access,q,http)
        with self.assertRaisesRegex(YoutubeError,'Квота') as e:api.get('search',q='one')
        self.assertNotIn('secret-response',str(e.exception));self.assertEqual(forces,[False,True]);self.assertEqual(q.search,2)
        with self.assertRaises(YoutubeError):api.get('videos.insert')
        self.assertEqual(len(calls),2)

    def test_cache_size_and_cancel(self):
        q=Quota();api=Api(lambda *_:'fixture-access',q,lambda *a:response({'data':'x'*140000}))
        for i in range(40):api.get('videos',id=str(i))
        self.assertLessEqual(api.bytes,2*1024*1024);self.assertLessEqual(len(api.cache),16)
        cancel=Event();cancel.set()
        with self.assertRaisesRegex(YoutubeError,'Скасовано'):api.get('videos',cancel,id='last')
        self.assertEqual(q.units,40)

    def test_catalogue_and_feed(self):
        calls=[]
        snippet=dict(title='Відео',channelTitle='Канал',publishedAt='2026-12-01T00:00:00Z',resourceId={'videoId':VIDEO},thumbnails={'medium':{'url':'https://i.ytimg.com/vi/abcdefghijk/mqdefault.jpg'}})
        def http(method,url,headers,form):
            endpoint=urlsplit(url).path.rsplit('/',1)[1];calls.append(endpoint)
            if endpoint=='subscriptions':return response({'items':[{'snippet':{'title':'Канал','resourceId':{'channelId':'UCfixture'}}}],'nextPageToken':'next'})
            if endpoint=='playlists':return response({'items':[{'id':'PLfixture','snippet':{'title':'Мій список'}}]})
            if endpoint=='channels':return response({'items':[{'id':'UCfixture','contentDetails':{'relatedPlaylists':{'uploads':'UUfixture'}}}]})
            if endpoint=='playlistItems':return response({'items':[{'snippet':snippet}]})
            if endpoint=='search':return response({'items':[{'id':{'videoId':VIDEO},'snippet':snippet}]})
            if endpoint=='videos':return response({'items':[{'id':VIDEO,'contentDetails':{'duration':'PT1H2M3S'}}]})
            self.fail(endpoint)
        session=Session(Store(),Quota(),http)
        session.api=Api(lambda *_:'fixture-access',session.api.quota,http)
        channels,nxt=session.browse('subscriptions');self.assertEqual(nxt,'next')
        self.assertEqual(channels[0]['id'],'UCfixture')
        self.assertEqual(session.browse('playlists')[0][0]['title'],'Мій список')
        for data in (session.recent(channels),session.browse('channel','UCfixture')[0],session.browse('playlist','PLfixture')[0],session.browse('search','запит')[0]):
            self.assertEqual(data[0]['duration'],'1:02:03');self.assertEqual(data[0]['id'],VIDEO)
        self.assertIn('search',calls)
        self.assertEqual(session.api.quota.search,1)

    def test_identity_validation(self):
        session=Session(Store(),Quota())
        session.api=Api(lambda *_:'fixture-access',Quota(),lambda *a:response({'items':[{'id':'UCfixture','snippet':{'title':'Мій канал'}}]}))
        self.assertEqual(session.identity(),'Мій канал')
        session.api=Api(lambda *_:'fixture-access',Quota(),lambda *a:response({'items':[{},{}]}))
        with self.assertRaises(YoutubeError):session.identity()

    def test_url_thumbnail_duration_validation(self):
        self.assertEqual(watch_url(VIDEO),'https://www.youtube.com/watch?v='+VIDEO)
        for bad in ('https://evil.test','abcdefghijk&x=1',None):
            with self.assertRaises(YoutubeError):watch_url(bad)
        for url in ('file:///secret','http://i.ytimg.com/foo','https://i.ytimg.com@evil.test/a','https://evil.test/x'):
            self.assertEqual(row(VIDEO,{'thumbnails':{'medium':{'url':url}}},'video')['thumbnail'],'')
        self.assertEqual(duration('PT5M3S'),'5:03');self.assertEqual(duration('broken'),'')

if __name__=='__main__':unittest.main()
