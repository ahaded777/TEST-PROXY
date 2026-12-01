import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from hpack import Encoder,Decoder
from local_inventory import LocalInventory
from session_currency_proxy import HTTP1,HTTP2,frame
from test_session_purchase_mock import frames


class NativeStartupModalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)
        (self.path/'local-startup-modal.json').write_text('{"enabled":true}')
        self.inventory=LocalInventory(self.path/'inventory.json')
        self.session=SimpleNamespace(inventory=self.inventory,edit=True,simulate_purchases=True,
            capture_purchases=False,capture_avatar_assets=False,host='apis.roblox.com',
            output=self.path,balance=100)
        self.target='/modals-api/v1/modal?entryPoint=HomepageLaunch&hasDetectedDeepLink=false'

    def test_http1_no_content_becomes_native_dialog(self):
        http=HTTP1(self.session)
        request=f'GET {self.target} HTTP/1.1\r\nHost: apis.roblox.com\r\n\r\n'.encode()
        self.assertEqual(http.feed(request,True),request)
        result=http.feed(b'HTTP/1.1 204 No Content\r\n\r\n',False)
        self.assertIn(b'200',result.split(b'\r\n')[0])
        headers,body=result.split(b'\r\n\r\n',1)
        self.assertIn(b'content-type: application/json',headers.lower())
        self.assertEqual(json.loads(body)['sdui']['props']['titleText'],'XMODZ PROXY')

    def test_http2_headers_only_no_content_becomes_complete_json_response(self):
        http=HTTP2(self.session)
        enc=Encoder()
        request=HTTP2.PREFACE+frame(1,5,1,enc.encode([
            (':method','GET'),(':scheme','https'),(':authority','apis.roblox.com'),(':path',self.target)]))
        http.feed(request,True)
        result=http.feed(frame(1,5,1,Encoder().encode([(':status','204')])),False)
        entries=frames(result)
        headers=dict(Decoder().decode(entries[0][3]))
        body=b''.join(payload for kind,flags,stream,payload in entries if kind==0)
        self.assertEqual(headers[':status'],'200')
        self.assertEqual(int(headers['content-length']),len(body))
        self.assertEqual(json.loads(body)['sdui']['componentType'],'Dialog')

    def test_real_modals_auth_errors_and_other_entrypoints_are_preserved(self):
        for method,status,body,target in [('GET',401,b'',self.target),
                ('GET',200,b'{"modalId":"real"}',self.target),
                ('POST',204,b'',self.target),
                ('GET',204,b'','/modals-api/v1/modal?entryPoint=Other')]:
            self.assertIsNone(self.inventory.startup_modal_preview('apis.roblox.com',target,method,status,body))

    def test_discord_button_uses_native_external_link_and_preserves_dismiss(self):
        config=self.path/'local-startup-modal.json'
        config.write_text(json.dumps({'enabled':True,'discordUrl':'https://discord.gg/xmodzproject',
            'imageAsset':'rbxassetid://99402296385516','logoAsset':'rbxassetid://74697457747293'}))
        props=self.inventory.startup_modal_preview('apis.roblox.com',self.target,'GET',204,b'')['sdui']['props']
        self.assertEqual(props['primaryButtonText'],'Join Discord')
        self.assertEqual(props['primaryButtonAction'],{'actionType':'OpenExternalLink','actionParams':{
            'url':'https://discord.gg/xmodzproject','skipLeaveConfirmation':True}})
        self.assertEqual(props['secondaryButtonAction'],props['onClose'])
        self.assertEqual(props['image'],'rbxassetid://99402296385516')
        children=props['bodyComponent']['children']
        self.assertEqual(children[0]['props']['image'],'rbxassetid://74697457747293')
        self.assertEqual(children[1]['props']['text'],props['bodyText'])
        config.write_text(json.dumps({'enabled':True,'discordUrl':'https://other.example',
            'imageAsset':'file:///private.png'}))
        props=self.inventory.startup_modal_preview('apis.roblox.com',self.target,'GET',204,b'')['sdui']['props']
        self.assertNotIn('image',props)
        self.assertEqual(props['primaryButtonAction']['actionType'],'DismissDialog')


if __name__=='__main__':unittest.main()
