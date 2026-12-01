import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from local_inventory import LocalInventory
from session_currency_proxy import HTTP1


class LocalThemeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)
        self.inventory=LocalInventory(self.path/'inventory.json')
        self.inventory.data['activeUserId']=42
        self.session=SimpleNamespace(inventory=self.inventory,edit=True,
            simulate_purchases=True,capture_purchases=False,capture_avatar_assets=False,
            host='apis.roblox.com',output=self.path,balance=100)
        self.http=HTTP1(self.session)
        self.target='/user-settings-api/v1/user-settings'

    def request(self,fields):
        body=json.dumps(fields).encode()
        return (f'POST {self.target} HTTP/1.1\r\nHost: apis.roblox.com\r\n'
            f'Cookie: test-cookie\r\nContent-Length: {len(body)}\r\n\r\n').encode()+body

    def test_theme_write_is_local_and_settings_read_uses_saved_selection(self):
        request=self.request({'accountTheme':'CosmicDust'})
        # Fragmented body must be held until its complete shape is known.
        self.assertEqual(self.http.feed(request[:-5],True),b'')
        upstream=self.http.feed(request[-5:],True)
        self.assertTrue(upstream.startswith(b'GET '+self.target.encode()))
        self.assertNotIn(b'CosmicDust',upstream)
        self.assertIn(b'test-cookie',upstream)
        baseline={'accountTheme':'Default','themeType':'Dark','allowSensitiveIssues':'unchanged'}
        body=json.dumps(baseline).encode()
        response=self.http.feed(f'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n'.encode()+body,False)
        self.assertEqual(json.loads(response.split(b'\r\n\r\n',1)[1]),{**baseline,'accountTheme':'CosmicDust'})
        restored=LocalInventory(self.path/'inventory.json')
        self.assertEqual(restored.theme_response('apis.roblox.com',self.target,baseline)['accountTheme'],'CosmicDust')
        restored.data['activeUserId']=99
        self.assertIs(restored.theme_response('apis.roblox.com',self.target,baseline),baseline)

    def test_mixed_and_non_theme_settings_pass_to_server_unchanged(self):
        for fields in ({'voiceChatOptIn':False},{'accountTheme':'CosmicDust','allowSensitiveIssues':'unchanged'}):
            http=HTTP1(self.session)
            upstream=http.feed(self.request(fields),True)
            self.assertTrue(upstream.startswith(b'POST '))
            self.assertEqual(json.loads(upstream.split(b'\r\n\r\n',1)[1]),fields)
            self.assertNotIn('localAppThemes',self.inventory.data)


if __name__=='__main__':unittest.main()
