import io
import gzip
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from email.message import Message

import numpy as np
from PIL import Image,ImageDraw
import avatar_portrait_preview as preview


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'portrait.png'
        self.model={'assets':[{'id':123},{'id':456}], 'scales':{'head':'1.000'},
            'bodyColors':{'headColor':'ffffff'},'playerAvatarType':'R15'}
        self.session=SimpleNamespace(host='avatar.roblox.com',
            inventory=SimpleNamespace(data={'activeUserId':42}),native_wallet=SimpleNamespace(wallet_user=42))
        self.headers={'cookie':'PRIVATE-TEST-ONLY','user-agent':'test'}
        self.identity=patch.object(preview,'_identity',None);self.identity.start();self.addCleanup(self.identity.stop)
        self.context=patch.object(preview,'_headers',{});self.context.start();self.addCleanup(self.context.stop)

    def authorize(self):
        self.assertTrue(preview.observe_request(self.session,'/v4/avatar/users/42','GET',list(self.headers.items())))

    def response(self,data):
        return io.BytesIO(json.dumps(data).encode() if isinstance(data,dict) else data)

    def image_bytes(self):
        image=Image.new('RGBA',(200,400));draw=ImageDraw.Draw(image)
        draw.rectangle((80,30,120,90),fill='red')
        draw.rectangle((50,90,150,190),fill='blue')
        draw.rectangle((70,191,130,370),fill='green')
        stream=io.BytesIO();image.save(stream,format='PNG');return stream.getvalue()

    def test_only_current_authenticated_same_origin_avatar_read_supplies_context(self):
        for host,method,path,uid in (
            ('assetdelivery.roblox.com','GET','/v4/avatar/users/42',42),
            ('avatar.roblox.com','POST','/v4/avatar/users/42',42),
            ('avatar.roblox.com','GET','/v4/avatar/users/99',42),
            ('avatar.roblox.com','GET','/v4/avatar/users/42',99),
        ):
            self.session.host=host;self.session.native_wallet.wallet_user=uid
            self.assertFalse(preview.observe_request(self.session,path,method,list(self.headers.items())))
        self.assertIsNone(preview._identity)
        self.session.host='avatar.roblox.com';self.session.native_wallet.wallet_user=42
        self.authorize()
        self.assertEqual(preview._identity,42)
        self.assertEqual(list(Path(self.temp.name).iterdir()),[])

    def test_preview_uses_fixed_render_endpoint_and_never_sends_credentials_to_cdn(self):
        self.authorize();requests=[]
        token_headers=Message();token_headers['x-csrf-token']='PRIVATE-CSRF-TEST'
        csrf=urllib.error.HTTPError(preview.ENDPOINT,403,'csrf',token_headers,io.BytesIO())
        manifest={'obj':'4844b24bb4b6696ccbafda0c79d2c406','mtl':'58f8c8dfcad7ad36d17e1773a698223e',
            'textures':[],'camera':{'position':{'z':-5}}}
        obj=b'v -0.5 1.5 0\nv 0.5 1.5 0\nv 0.5 2.5 0\nv -0.5 2.5 0\nv -5 0 0\nv 5 0 0\nv 5 1.5 0\nv -5 1.5 0\nv -0.6 -2 0\nv 0.6 -2 0\nv 0.6 0 0\nv -0.6 0 0\nvn 0 0 -1\nusemtl head\nf 1//1 2//1 3//1 4//1\nusemtl chest\nf 5//1 6//1 7//1 8//1\nusemtl legs\nf 9//1 10//1 11//1 12//1\n'
        mtl=b'newmtl head\nKd 1 0 0\nnewmtl chest\nKd 0 0 1\nnewmtl legs\nKd 0 1 0\n'
        responses=[csrf,{'state':'Completed','imageUrl':'https://t1.rbxcdn.com/preview.json'},
            gzip.compress(json.dumps(manifest).encode()),gzip.compress(obj),gzip.compress(mtl)]
        def open_request(request,timeout):
            requests.append(request)
            response=responses.pop(0)
            if isinstance(response,Exception):raise response
            return self.response(response)
        opener=SimpleNamespace(open=open_request)
        with patch.object(preview.urllib.request,'build_opener',return_value=opener):
            result=preview.render(self.model,self.path,42)
        self.assertEqual(result['framing'],'front-head-shoulders-chest')
        self.assertEqual(result['yawDegrees'],0)
        self.assertEqual(result['pitchDegrees'],0)
        self.assertEqual([r.full_url for r in requests[:2]],[preview.ENDPOINT]*2)
        self.assertEqual([r.get_method() for r in requests],['POST','POST','GET','GET','GET'])
        self.assertTrue(all(not r.header_items() for r in requests[2:]))
        sent=json.loads(requests[1].data)
        self.assertEqual([a['id'] for a in sent['avatarDefinition']['assets']],[123,456])
        self.assertEqual(sent['avatarDefinition']['scales']['head'],1.)
        self.assertEqual(sent['thumbnailConfig']['thumbnailType'],'3d')
        with Image.open(self.path) as image:
            self.assertEqual(image.size,(420,420));pixels=np.asarray(image)
            self.assertGreater(np.count_nonzero(pixels[...,0]>200),5000)
            self.assertGreater(np.count_nonzero(pixels[...,2]>200),1000)
        for file in self.path.parent.rglob('*'):
            if file.is_file() and file.suffix in ('.json','.obj','.mtl'):
                self.assertNotIn('PRIVATE',file.read_text())

    def test_wrong_account_and_untrusted_image_url_fail_without_writes(self):
        self.authorize()
        with self.assertRaises(ValueError):preview.render(self.model,self.path,99)
        calls=[]
        def open_request(request,timeout):
            calls.append(request.full_url)
            return self.response({'state':'Completed','imageUrl':'https://example.com/image.png'})
        with patch.object(preview.urllib.request,'build_opener',return_value=SimpleNamespace(open=open_request)):
            with self.assertRaises(ValueError):preview.render(self.model,self.path,42)
        self.assertEqual(calls,[preview.ENDPOINT]);self.assertFalse(self.path.exists())

    def test_pending_preview_is_bounded(self):
        self.authorize()
        with patch.object(preview.urllib.request,'build_opener') as build,patch.object(preview.time,'sleep'):
            build.return_value.open.side_effect=lambda *a,**k:self.response({'state':'Pending'})
            with self.assertRaises(ValueError):preview.render(self.model,self.path,42)
            self.assertEqual(build.return_value.open.call_count,8)
        self.assertFalse(self.path.exists())

    def test_manifest_resources_use_their_correct_cdn_shard(self):
        self.assertEqual(preview.cdn_reference_url('4844b24bb4b6696ccbafda0c79d2c406'),
            'https://t4.rbxcdn.com/4844b24bb4b6696ccbafda0c79d2c406')
        for value in ('https://example.com/texture','../secret','https://user@t1.rbxcdn.com/texture'):
            with self.assertRaises(ValueError):preview.cdn_reference_url(value)

    def test_isolated_worker_does_not_put_auth_in_command_line_or_files(self):
        self.authorize()
        output=SimpleNamespace(returncode=0,stdout='{"framing":"front-head-shoulders-chest"}')
        with patch.object(preview.subprocess,'run',return_value=output) as run:
            result=preview.render_isolated(self.model,self.path,42)
        arguments=run.call_args.args[0]
        self.assertNotIn('PRIVATE',str(arguments))
        self.assertNotIn('env',run.call_args.kwargs)
        self.assertEqual(json.loads(run.call_args.kwargs['input'])['headers']['cookie'],'PRIVATE-TEST-ONLY')
        self.assertEqual(result['framing'],'front-head-shoulders-chest')
        self.assertEqual(list(Path(self.temp.name).iterdir()),[])


if __name__=='__main__':unittest.main()
