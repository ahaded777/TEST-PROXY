"""Failure recovery and category-state tests, isolated from real accounts."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from hpack import Encoder,Decoder
from local_inventory import LocalInventory
from session_currency_proxy import HTTP1,HTTP2,Relay,frame,local_avatar_result
from test_session_purchase_mock import frames


class AvatarStabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.inv=LocalInventory(self.root/'inventory.json')
        self.inv.data.update(activeUserId=42,localAvatars={'42':{'assets':[]}})
        self.inv.save()
        self.session=SimpleNamespace(inventory=self.inv,host='avatar.roblox.com',edit=True,
            simulate_purchases=False,capture_purchases=False,capture_avatar_assets=False,
            output=self.root,balance=0,modified=0)

    def test_local_avatar_http_reads_do_not_reuse_upstream_cache_validators(self):
        for path,local in (('/v4/avatar',True),('/v2/avatar/avatar-fetch/?userId=42',True),
                           ('/v4/avatar/users/99',False),('/ordinary-read',False)):
            with self.subTest(path=path):
                h1=HTTP1(self.session)
                wire=h1.feed(('GET '+path+' HTTP/1.1\r\nHost: avatar.roblox.com\r\nIf-None-Match: old-avatar\r\nIf-Modified-Since: yesterday\r\n\r\n').encode(),True)
                self.assertEqual(b'if-none-match:' in wire.lower(),not local)
                self.assertEqual(b'if-modified-since:' in wire.lower(),not local)
                h2=HTTP2(self.session);enc=Encoder();upstream=Decoder()
                result=h2.feed(HTTP2.PREFACE+frame(1,5,1,enc.encode([
                    (':method','GET'),(':scheme','https'),(':authority','avatar.roblox.com'),(':path',path),
                    ('if-none-match','old-avatar'),('if-modified-since','yesterday')])),True)
                headers=dict(upstream.decode(frames(result[len(HTTP2.PREFACE):])[0][3]))
                self.assertEqual('if-none-match' in headers,not local)
                self.assertEqual('if-modified-since' in headers,not local)
                if local:self.assertEqual(headers['cache-control'],'no-cache')

    def test_http2_projected_avatar_cannot_be_cached_across_rig_switches(self):
        http=HTTP2(self.session);enc=Encoder();server=Encoder();dec=Decoder()
        for stream,path,local in ((1,'/v4/avatar',True),(3,'/v4/avatar/users/99',False),(5,'/ordinary-read',False)):
            http.feed((HTTP2.PREFACE if stream==1 else b'')+frame(1,5,stream,enc.encode([
                (':method','GET'),(':scheme','https'),(':authority','avatar.roblox.com'),(':path',path)])),True)
            body=b'{"avatarModel":{}}'
            result=http.feed(frame(1,4,stream,server.encode([(':status','200'),('content-length',str(len(body))),
                ('cache-control','public, max-age=300'),('etag','server-avatar'),('last-modified','yesterday')]))+
                frame(0,1,stream,body),False)
            headers=dict(dec.decode(frames(result)[0][3]))
            self.assertEqual(headers['cache-control'],'no-store' if local else 'public, max-age=300')
            if local:self.assertNotIn('last-modified',headers)

    def test_bad_updates_preserve_memory_and_disk(self):
        before=copy.deepcopy(self.inv.data);disk=self.inv.path.read_bytes()
        for fields in (None,[],{'unknown':1},{'assets':None},{'assets':[None]},
                       {'assets':[{'id':0}]},{'assets':[{'id':'-1'}]},
                       {'assets':[{'id':12,'meta':'invalid'}]},{'assetIds':'12'},
                       {'scales':None},{'scales':{'height':'NaN'}},{'scales':{'height':-1}},
                       {'scales':{'height':True}},{'scales':{'height':'Infinity'}},
                       {'avatarDefinition':{'updateAvatarConfig':{'emoteRequestModels':[{'position':9,'assetId':3}]}}}):
            with self.subTest(fields=fields):
                status,result=local_avatar_result(self.inv,'/v4/avatar',fields,{})
                self.assertEqual(status,400);self.assertIn('errors',result)
                self.assertEqual(self.inv.data,before);self.assertEqual(self.inv.path.read_bytes(),disk)

    def test_http1_rejected_update_keeps_connection_usable(self):
        http=HTTP1(self.session)
        payload=b'{"unsupported":true}'
        upstream=http.feed(b'PATCH /v4/avatar HTTP/1.1\r\nHost: avatar.roblox.com\r\nContent-Length: '+str(len(payload)).encode()+b'\r\n\r\n'+payload,True)
        self.assertNotIn(payload,upstream)
        response=http.feed(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}',False)
        self.assertIn(b'400',response.split(b'\r\n')[0])
        self.assertIn(b'/ordinary-read',http.feed(b'GET /ordinary-read HTTP/1.1\r\nHost: avatar.roblox.com\r\n\r\n',True))
        self.assertIn(b'200',http.feed(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}',False))

    def test_account_switch_during_pending_update_cannot_write_new_account(self):
        http=HTTP1(self.session);body=b'{"assets":[]}'
        http.feed(b'PATCH /v4/avatar HTTP/1.1\r\nHost: avatar.roblox.com\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body,True)
        self.inv.data['activeUserId']=99
        result=http.feed(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}',False)
        self.assertIn(b'409',result.split(b'\r\n')[0])
        self.assertNotIn('99',self.inv.data['localAvatars'])

    def test_disk_failure_returns_retryable_error_and_preserves_selection(self):
        before=copy.deepcopy(self.inv.data);disk=self.inv.path.read_bytes()
        with patch.object(self.inv,'save',side_effect=PermissionError('locked')):
            status,result=local_avatar_result(self.inv,'/v4/avatar',{'assets':[{'id':5}]},{})
        self.assertEqual(status,503);self.assertIn('errors',result)
        self.assertEqual(self.inv.data,before);self.assertEqual(self.inv.path.read_bytes(),disk)

    def test_pending_outfit_creation_cannot_follow_an_account_switch(self):
        http=HTTP1(self.session);body=b'{"name":"test"}'
        http.feed(b'POST /v4/outfits/create HTTP/1.1\r\nHost: avatar.roblox.com\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body,True)
        self.inv.data['activeUserId']=99
        response=http.feed(b'HTTP/1.1 404 Not Found\r\nContent-Length: 2\r\n\r\n{}',False)
        self.assertIn(b'409',response.split(b'\r\n')[0])
        self.assertFalse(self.inv.data.get('localOutfits'))

    def test_http1_non_json_error_is_forwarded_and_next_cycle_works(self):
        http=HTTP1(self.session)
        http.feed(b'GET /v4/avatar HTTP/1.1\r\nHost: avatar.roblox.com\r\n\r\n',True)
        body=b'<html>temporarily unavailable</html>'
        response=http.feed(b'HTTP/1.1 503 Unavailable\r\nContent-Type: text/html\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body,False)
        self.assertEqual(response.split(b'\r\n\r\n')[1],body)
        self.assertIn(b'503',response.split(b'\r\n')[0])
        self.assertTrue(http.feed(b'GET /ordinary-read HTTP/1.1\r\nHost: avatar.roblox.com\r\n\r\n',True))

    def test_corrupt_compressed_response_is_preserved(self):
        http=HTTP1(self.session)
        http.feed(b'GET /v4/avatar HTTP/1.1\r\nHost: avatar.roblox.com\r\n\r\n',True)
        body=b'not-a-gzip-stream'
        response=http.feed(b'HTTP/1.1 502 Bad Gateway\r\nContent-Encoding: gzip\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body,False)
        self.assertEqual(response.split(b'\r\n\r\n')[1],body)
        self.assertIn(b'content-encoding: gzip',response.lower())
        self.assertIn(b'502',response.split(b'\r\n')[0])

    def test_http2_rejected_update_does_not_break_other_streams(self):
        http=HTTP2(self.session);enc=Encoder();server=Encoder();dec=Decoder()
        def request(stream,path,method='GET',body=None):
            data=frame(1,4 if body else 5,stream,enc.encode([(':method',method),(':scheme','https'),(':authority','avatar.roblox.com'),(':path',path)]))
            return data+(frame(0,1,stream,body) if body else b'')
        http.feed(HTTP2.PREFACE+request(1,'/v4/avatar','PATCH',b'{}'),True)
        result=http.feed(frame(1,4,1,server.encode([(':status','200'),('content-length','2')]))+frame(0,1,1,b'{}'),False)
        self.assertEqual(dict(dec.decode(frames(result)[0][3]))[':status'],'400')
        http.feed(request(3,'/ordinary-read'),True)
        result=http.feed(frame(1,4,3,server.encode([(':status','200'),('content-length','2')]))+frame(0,1,3,b'{}'),False)
        self.assertEqual(dict(dec.decode(frames(result)[0][3]))[':status'],'200')

    def test_category_round_trip_removal_metadata_and_account_isolation(self):
        # API state coverage; does not prove these meshes render in the Player.
        kinds=[2,8,11,12,17,18,19,27,28,29,30,31,41,42,43,44,45,46,47,48,49,50,51,52,53,54,55,56,57,58,61,64,65,66,67,68,69,70,71,72,76,77,78,79]
        assets=[{'id':1000+k,'assetType':{'id':k},'meta':{'order':i,'puffiness':'1.0000'}} for i,k in enumerate(kinds)]
        baseline={'avatarModel':{'assets':copy.deepcopy(assets),'playerAvatarType':'R15'}}
        self.inv.data['avatarBaselines']={'42':baseline}
        for subset in ([a] for a in assets):
            with self.subTest(kind=subset[0]['assetType']['id']):
                status,_=local_avatar_result(self.inv,'/v4/avatar',{'assets':subset},baseline)
                self.assertEqual(status,200)
                restored=LocalInventory(self.inv.path)
                self.assertEqual(restored.data['localAvatars']['42']['assets'],subset)
        # Both head formats have category coverage above, but one valid
        # equipment set cannot put two different assets into the Head slot.
        for head in (17,79):
            combined=[a for a in assets if a['assetType']['id'] not in ({17,79}-{head})]
            status,_=local_avatar_result(self.inv,'/v4/avatar',{'assets':combined},baseline)
            self.assertEqual(status,200)
            self.assertEqual(self.inv.data['localAvatars']['42']['assets'],combined)
        assets=combined
        self.inv.data['activeUserId']=99
        local_avatar_result(self.inv,'/v4/avatar',{'assets':[]},{'avatarModel':{'assets':[]}})
        self.assertEqual(self.inv.data['localAvatars']['42']['assets'],assets)
        self.assertEqual(self.inv.data['localAvatars']['99']['assets'],[])
        self.inv.data['activeUserId']=42
        local_avatar_result(self.inv,'/v4/avatar',{'assets':[]},baseline)
        self.assertEqual(self.inv.data['localAvatars']['42']['assets'],[])

    def test_http2_finished_and_cancelled_stream_state_is_released(self):
        http=HTTP2(self.session);enc=Encoder();server=Encoder()
        http.feed(HTTP2.PREFACE,True)
        for stream in range(1,202,2):
            http.feed(frame(1,5,stream,enc.encode([(':method','GET'),(':scheme','https'),(':authority','avatar.roblox.com'),(':path','/v4/avatar')])),True)
            http.feed(frame(1,4,stream,server.encode([(':status','200'),('content-length','2')]))+frame(0,1,stream,b'{}'),False)
            self.assertFalse(http.pending);self.assertFalse(http.bodies)
            self.assertFalse(http.headers[True]);self.assertFalse(http.headers[False])
        http.feed(frame(1,4,203,enc.encode([(':method','PATCH'),(':scheme','https'),(':authority','avatar.roblox.com'),(':path','/v4/avatar')])),True)
        self.assertIn(203,http.mock_streams)
        http.feed(frame(3,0,203,(8).to_bytes(4,'big')),True)
        self.assertFalse(http.mock_streams);self.assertFalse(http.request_bodies)

    def test_closed_tcp_sessions_are_released_without_touching_live_connection(self):
        relay=object.__new__(Relay);sentinel=object();relay.sessions={'live':sentinel}
        for index in range(100):
            relay.sessions[index]=object()
            flow=SimpleNamespace(client_conn=SimpleNamespace(id=index))
            (relay.tcp_end if index%2 else relay.tcp_error)(flow)
        self.assertEqual(relay.sessions,{'live':sentinel})

if __name__=='__main__':unittest.main()
