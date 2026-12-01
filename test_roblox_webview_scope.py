import unittest
from types import SimpleNamespace
from unittest.mock import patch
from roblox_webview_processes import select_webviews
from session_currency_proxy import Relay


class WebViewScopeTests(unittest.TestCase):
    def test_only_webviews_descended_from_verified_player_are_selected(self):
        entries=[(1,0,'RobloxPlayerBeta.exe'),(2,1,'msedgewebview2.exe'),
            (3,2,'msedgewebview2.exe'),(4,0,'OtherApp.exe'),
            (5,4,'msedgewebview2.exe'),(6,5,'msedgewebview2.exe'),
            (7,1,'RobloxCrashHandler.exe'),(8,0,'msedgewebview2.exe')]
        self.assertEqual(select_webviews(entries,[1]),[2,3])
        self.assertEqual(select_webviews(entries,[]),[])

    def test_webview_api_traffic_is_not_edited_or_purchase_mocked(self):
        relay=object.__new__(Relay);relay.connection_processes={
            ('tcp',('127.0.0.1',1234)):{'pid':2,'name':'msedgewebview2.exe'}}
        relay.game_capture=None;relay.game_skins=None;relay.simulate_purchases=True
        relay.capture_purchases=False;relay.inventory=object();relay.capture_avatar_assets=False
        context=SimpleNamespace(client=SimpleNamespace(transport_protocol='tcp',peername=('127.0.0.1',1234)))
        data=SimpleNamespace(context=context,data_client=lambda:b'\x16example',layer='original')
        with patch('session_currency_proxy.parse_client_hello',return_value=SimpleNamespace(sni='apis.roblox.com')), \
             patch('session_currency_proxy.Session') as session:
            relay.next_layer(data)
            session.assert_not_called()
            self.assertEqual(data.layer,'original')


if __name__=='__main__':unittest.main()
