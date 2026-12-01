import gzip
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from hpack import Decoder,Encoder
import local_clothing_preview as preview
from session_currency_proxy import HTTP1,HTTP2,frame
from test_session_purchase_mock import frames


class ClothingPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);models=self.root/'avatar-models';models.mkdir()
        def model(asset,image):
            (models/f'{asset}.rbxm').write_text(f'<roblox><Item class="Shirt"><Properties>'
                f'<Content name="ShirtTemplate"><url>rbxassetid://{image}</url></Content>'
                '</Properties></Item></roblox>')
        model(10,100);model(20,200)
        avatar=lambda asset:{'assets':[{'id':asset,'assetType':{'id':11}}]}
        self.state={'activeUserId':42,'avatarBaselines':{'42':{'avatarModel':avatar(10)}},
                    'localAvatars':{'42':avatar(20)}}
        self.save()
        self.location='https://test.rbxcdn.com/selected-image?private=not-for-status'
        self.preview=preview.ClothingPreview(self.root,{200:self.location})
        self.headers=[('content-type','application/json'),('content-encoding','gzip'),('etag','upstream')]
        self.value={'assets':[{'assetId':100,'requestId':'original','location':'https://test.rbxcdn.com/original'},
                              {'assetId':300,'requestId':'unrelated','location':'https://test.rbxcdn.com/other'}]}
        self.body=gzip.compress(json.dumps(self.value).encode())
        self.session=SimpleNamespace(edit=True,simulate_purchases=False,capture_purchases=False,
            capture_avatar_assets=False,inventory=None,host='assetdelivery.roblox.com',balance=100,
            output=self.root,clothing_preview=self.preview)

    def save(self):(self.root/'local-inventory.json').write_text(json.dumps(self.state))

    def test_batch_changes_only_mapped_image_and_keeps_request_identity(self):
        headers,body=self.preview.rewrite(self.session.host,'/v3/assets/batch',200,self.headers,self.body)
        result=json.loads(body)
        self.assertEqual(result['assets'][0],self.value['assets'][0]|{'location':self.location})
        self.assertEqual(result['assets'][1],self.value['assets'][1])
        fields=dict(headers)
        self.assertNotIn('etag',fields);self.assertNotIn('content-encoding',fields)
        self.assertEqual(int(fields['content-length']),len(body));self.assertEqual(fields['cache-control'],'no-store')
        status=(self.root/'local-clothing-preview-status.json').read_text()
        self.assertNotIn('private',status);self.assertFalse(json.loads(status)['visible_appearance_verified'])

    def test_redirect_changes_location_and_preserves_response_body(self):
        result=self.preview.rewrite(self.session.host,'/v1/asset/?id=100',302,
            [('location','https://test.rbxcdn.com/original')],b'redirect')
        self.assertEqual(dict(result[0])['location'],self.location);self.assertEqual(result[1],b'redirect')
        self.assertIsNone(self.preview.rewrite(self.session.host,'/v1/asset/?id=100',302,
            [('location','https://www.roblox.com/login')],b'redirect'))

    def test_no_cross_host_unknown_account_or_unresolved_location_rewrite(self):
        self.assertIsNone(self.preview.rewrite('other.example','/v3/assets/batch',200,self.headers,self.body))
        self.preview.locations[200]='https://test.rbxcdn.com.evil.example/image'
        self.assertIsNone(self.preview.rewrite(self.session.host,'/v3/assets/batch',200,self.headers,self.body))
        self.preview.locations[200]=self.location
        self.state['activeUserId']=99;self.save()
        self.assertIsNone(self.preview.rewrite(self.session.host,'/v3/assets/batch',200,self.headers,self.body))

    def test_missing_models_malformed_content_and_failed_assets_remain_unchanged(self):
        for status,body in ((403,self.body),(200,b'not-gzip')):
            self.assertIsNone(self.preview.rewrite(self.session.host,'/v3/assets/batch',status,self.headers,body))
        (self.root/'avatar-models/20.rbxm').unlink()
        self.assertIsNone(self.preview.rewrite(self.session.host,'/v3/assets/batch',200,self.headers,self.body))

    def test_selection_change_stops_previous_texture_mapping(self):
        self.assertEqual(self.preview.mapping(),{100:200})
        self.state['localAvatars']['42']['assets'][0]['id']=10;self.save()
        self.assertEqual(self.preview.mapping(),{})

    def test_http1_chunked_response_has_valid_replacement_framing(self):
        http=HTTP1(self.session)
        http.feed(b'POST /v3/assets/batch HTTP/1.1\r\nHost: assetdelivery.roblox.com\r\nContent-Length: 2\r\n\r\n{}',True)
        response=(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Encoding: gzip\r\n'
                  b'Transfer-Encoding: chunked\r\n\r\n'+f'{len(self.body):x}\r\n'.encode()+self.body+b'\r\n0\r\n\r\n')
        out=b''.join(http.feed(response[i:i+17],False) for i in range(0,len(response),17))
        head,body=out.split(b'\r\n\r\n',1)
        self.assertNotIn(b'transfer-encoding',head.lower());self.assertNotIn(b'content-encoding',head.lower())
        self.assertEqual(json.loads(body)['assets'][0]['location'],self.location)
        self.assertIn(f'content-length: {len(body)}'.encode(),head.lower())

    def test_http2_rewritten_stream_preserves_hpack_and_cleans_up(self):
        http=HTTP2(self.session);request_encoder=Encoder();server_encoder=Encoder();client_decoder=Decoder()
        http.feed(HTTP2.PREFACE,True)
        for stream,path,expected in ((1,'/v3/assets/batch',self.location),(3,'/unrelated',None)):
            http.feed(frame(1,5,stream,request_encoder.encode([
                (':method','GET'),(':scheme','https'),(':authority',self.session.host),(':path',path)])),True)
            headers=[(':status','200')]+self.headers+[('content-length',str(len(self.body)))]
            out=http.feed(frame(1,4,stream,server_encoder.encode(headers))+frame(0,1,stream,self.body),False)
            parts=frames(out);fields=dict(client_decoder.decode(parts[0][3]))
            body=b''.join(p for kind,flags,s,p in parts if kind==0)
            if expected:
                self.assertNotIn('content-encoding',fields)
                self.assertEqual(json.loads(body)['assets'][0]['location'],expected)
            else:self.assertEqual(body,self.body)
            self.assertEqual(int(fields['content-length']),len(body))
            self.assertNotIn(stream,http.pending);self.assertNotIn(stream,http.headers[True])


if __name__=='__main__':unittest.main()
