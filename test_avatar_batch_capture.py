import json
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
import capture_avatar_assets as capture


class BatchCaptureTests(unittest.TestCase):
    def test_resource_cache_preserves_higher_resolution_image_and_atomic_writes(self):
        def png(size,color):
            stream=io.BytesIO();Image.new('RGBA',(size,size),color).save(stream,format='PNG')
            return stream.getvalue()
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'texture.bin'
            high=png(16,'red');low=png(4,'blue')
            self.assertTrue(capture.store_resource(path,high))
            self.assertFalse(capture.store_resource(path,low))
            self.assertEqual(path.read_bytes(),high)
            larger=png(32,'green')
            self.assertTrue(capture.store_resource(path,larger))
            self.assertEqual(path.read_bytes(),larger)
            self.assertEqual([p.name for p in path.parent.iterdir()],['texture.bin'])

    def test_older_short_asset_ids_and_version_aliases_are_matched_by_route(self):
        with patch.object(capture,'TARGETS',{12345}),patch.object(capture,'ALIASES',{67890:12345}):
            for path in ('/v1/asset/?id=12345','/v2/assetId/12345',
                         '/v1/asset/?assetVersionId=67890','/v1/assetVersionId/67890'):
                with self.subTest(path=path):
                    self.assertEqual(capture.target_id('assetdelivery.roblox.com',path),12345)
            self.assertIsNone(capture.target_id('assetdelivery.roblox.com','/v3/assets/batch?nonce=12345'))
            self.assertIsNone(capture.target_id('other.example','/v1/asset/?id=12345'))

    def test_v3_single_location_downloads_selected_model(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);asset=12345
            body=json.dumps({'assets':[{'assetId':asset,'requestId':'model',
                'location':'https://test.rbxcdn.com/public-model'}]}).encode()
            request=json.dumps({'assets':[{'asset':asset,'requestId':'model'}]}).encode()
            class Response:
                def read(self,n):return b'<roblox!synthetic-model'
                def __enter__(self):return self
                def __exit__(self,*args):pass
            def thread(*,target,daemon):return SimpleNamespace(start=target)
            with patch.object(capture,'ROOT',root),patch.object(capture,'TARGETS',{asset}), \
                 patch.object(capture,'ALIASES',{}),patch.object(capture,'RENDER_TARGETS',set()), \
                 patch.object(capture,'SEEN',set()),patch.object(capture,'refresh_targets'), \
                 patch.object(capture.threading,'Thread',side_effect=thread), \
                 patch.object(capture.urllib.request,'urlopen',return_value=Response()) as download:
                capture.capture(SimpleNamespace(host='assetdelivery.roblox.com',capture_avatar_assets=True),
                    '/v3/assets/batch',200,[],body,request)
                self.assertEqual((root/f'{asset}.rbxm').read_bytes(),b'<roblox!synthetic-model')
                download.assert_called_once_with('https://test.rbxcdn.com/public-model',timeout=15)

    def test_cdn_gzip_texture_is_decompressed_before_saving_render_input(self):
        import gzip
        with tempfile.TemporaryDirectory() as directory:
            asset=123456789;root=Path(directory)/'avatar-models'
            image=b'\x89PNG\r\n\x1a\n'+b'x'*64
            class Response:
                def read(self,n):return gzip.compress(image)
                def __enter__(self):return self
                def __exit__(self,*args):pass
            def thread(*,target,daemon):return SimpleNamespace(start=target)
            with patch.object(capture,'ROOT',root),patch.object(capture,'TARGETS',{asset}), \
                 patch.object(capture,'RENDER_TARGETS',{asset}),patch.object(capture,'SEEN',set()), \
                 patch.object(capture,'refresh_targets'),patch.object(capture.threading,'Thread',side_effect=thread), \
                 patch.object(capture.urllib.request,'urlopen',return_value=Response()):
                capture.capture(SimpleNamespace(host='assetdelivery.roblox.com',capture_avatar_assets=True),
                    f'/v1/asset/?id={asset}',302,[('location','https://test.rbxcdn.com/image')],b'')
            self.assertEqual((Path(directory)/f'headshot-render/resources/{asset}.bin').read_bytes(),image)

    def test_render_redirect_diagnostic_creates_directory_without_leaking_query(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'avatar-models';asset=123456789
            with patch.object(capture,'ROOT',root),patch.object(capture,'TARGETS',{asset}), \
                 patch.object(capture,'RENDER_TARGETS',{asset}),patch.object(capture,'refresh_targets'):
                session=SimpleNamespace(host='assetdelivery.roblox.com',capture_avatar_assets=True)
                capture.capture(session,f'/v1/asset/?id={asset}',302,
                    [('location','https://other.example/file?private=do-not-save')],b'')
            path=Path(directory)/'headshot-render/last-resource-route.json'
            self.assertTrue(path.exists())
            text=path.read_text()
            self.assertNotIn('do-not-save',text)
            self.assertFalse(json.loads(text)['accepted_cdn'])

    def test_rejected_model_read_retries_after_authenticated_account_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            asset=123456789
            class Response:
                code=401;headers={}
                def read(self,n):return b'{}'
                def __enter__(self):return self
                def __exit__(self,*args):pass
            opener=SimpleNamespace(open=lambda *args,**kwargs:Response())
            def thread(*,target,daemon):return SimpleNamespace(start=target)
            with patch.object(capture,'ROOT',Path(directory)),patch.object(capture,'CURRENT_TARGETS',{asset}), \
                 patch.object(capture,'PROBED',set()),patch.object(capture,'RETRY_AFTER',{}), \
                 patch.object(capture,'AUTH_CONTEXT',None),patch.object(capture,'WATCH_STARTED',True), \
                 patch.object(capture,'refresh_targets'),patch.object(capture,'capture') as response_capture, \
                 patch.object(capture.threading,'Thread',side_effect=thread), \
                 patch.object(capture.urllib.request,'build_opener',return_value=opener):
                session=SimpleNamespace(host='assetdelivery.roblox.com',capture_avatar_assets=True)
                capture.capture_request(session,'',[('cookie','synthetic-test-account-one')])
                self.assertEqual(response_capture.call_count,1)
                self.assertNotIn(asset,capture.PROBED)
                capture.capture_request(session,'',[('cookie','synthetic-test-account-one')])
                self.assertEqual(response_capture.call_count,1)
                capture.capture_request(session,'',[('cookie','synthetic-test-account-two')])
                self.assertEqual(response_capture.call_count,2)

    def test_asset_array_response_matches_asset_id_and_downloads_without_headers(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);asset=123456789
            body=json.dumps({'assets':[{'assetId':asset,'locations':[
                {'location':'https://test.rbxcdn.com/public-model'}]}]}).encode()
            request=json.dumps({'assets':[{'id':asset}]}).encode()
            response=SimpleNamespace(read=lambda n:b'<roblox!synthetic-model')
            class Response:
                def __enter__(self):return response
                def __exit__(self,*args):pass
            def thread(*,target,daemon):return SimpleNamespace(start=target)
            with patch.object(capture,'ROOT',root),patch.object(capture,'TARGETS',{asset}), \
                 patch.object(capture,'SEEN',set()),patch.object(capture,'refresh_targets'), \
                 patch.object(capture.threading,'Thread',side_effect=thread), \
                 patch.object(capture.urllib.request,'urlopen',return_value=Response()) as download:
                capture.capture(SimpleNamespace(host='assetdelivery.roblox.com',capture_avatar_assets=True),
                    '/v3/assets/batch',200,[],body,request)
                self.assertEqual((root/f'{asset}.rbxm').read_bytes(),b'<roblox!synthetic-model')
                download.assert_called_once_with('https://test.rbxcdn.com/public-model',timeout=15)


if __name__=='__main__':unittest.main()
