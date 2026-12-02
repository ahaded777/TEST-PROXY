"""Exercise the native HTTP pipeline and persisted wallet without Roblox traffic."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from hpack import Decoder, Encoder
from local_inventory import LocalInventory
from local_robux_display import DisplaySettings
from session_currency_proxy import HTTP2, Relay, frame, local_purchase_response
from test_session_purchase_mock import frames


class NativePreviewWalletTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, XMODZ_DIAGNOSTICS_DIR=str(self.root))
        self.env.start()
        self.addCleanup(self.env.stop)
        self.path = self.root / 'local-inventory.json'
        inventory = LocalInventory(self.path)
        inventory.data.update(activeUserId=42, previewBalance=0)
        inventory.data['metadata']['beard'] = {
            'id': 123, 'name': 'Black Beard', 'assetTypeId': 42,
            'itemType': 'Asset', 'price': 44,
        }
        inventory.save()
        self.settings = DisplaySettings(self.root / 'local-robux-display.json')
        self.settings.apply(True, 100000)
        identity = self.root / 'robux-display' / 'account.json'
        identity.parent.mkdir()
        identity.write_text(json.dumps({'userId': 99,
            'source': 'users.roblox.com authenticated response'}))

    def relay(self, simulate=True, balance=None, authenticate=True):
        relay = Relay(SimpleNamespace(keys=self.root/'keys', output=self.root/'responses',
            edit=True, balance=balance, simulate_purchases=simulate,
            simulate_inventory=simulate, capture_purchases=False))
        if simulate and authenticate:
            relay.balance_display.process('users.roblox.com','/v1/users/authenticated',
                'GET',200,[],b'{"id":99}')
        return relay

    def test_native_44_purchase_is_blocked_debited_and_persisted_once(self):
        relay = self.relay()
        self.assertEqual(relay.inventory.data['activeUserId'], 99)
        self.assertEqual(relay.inventory.preview_balance(), 100000)
        session = SimpleNamespace(simulate_purchases=True, edit=True,
            host='apis.roblox.com', output=self.root/'responses',
            inventory=relay.inventory, native_wallet=relay,
            balance_display=relay.balance_display, modified=0)
        http, client_encoder, server_encoder = HTTP2(session), Encoder(), Encoder()
        for stream in (1, 3):
            body = b'{"expectedPurchaserId":99,"expectedPrice":44}'
            request = (HTTP2.PREFACE if stream == 1 else b'') + frame(1, 4, stream,
                client_encoder.encode([(':method','POST'),(':scheme','https'),
                    (':authority',session.host),
                    (':path','/marketplace-sales/v1/item/beard/purchase-item'),
                    ('authorization','TEST-ONLY'),('content-length',str(len(body)))]))
            request += frame(0, 1, stream, body)
            forwarded = http.feed(request, True)
            headers = dict(Decoder().decode(frames(forwarded)[0][3])) if stream == 1 else None
            if headers:
                self.assertEqual(headers[':method'], 'GET')
                self.assertEqual(headers[':path'], '/__local_purchase_simulation_probe__')
                self.assertNotIn('authorization', headers)
            self.assertFalse(any(kind == 0 for kind, flags, sid, payload in frames(forwarded)))
            response = http.feed(frame(1, 5, stream, server_encoder.encode([(':status','404')])), False)
            result = json.loads(b''.join(payload for kind, flags, sid, payload in frames(response) if kind == 0))
            self.assertTrue(result['simulation'])
            self.assertTrue(result['purchased'])
        stored = LocalInventory(self.path)
        self.assertEqual(stored.preview_balance(), 99956)
        self.assertEqual(len(stored.data['purchases']), 1)
        self.assertEqual(stored.data['purchases'][0]['userId'], 99)
        display = relay.balance_display
        display.process('users.roblox.com','/v1/users/authenticated','GET',200,[],b'{"id":99}')
        for route in ('/v1/user/currency', '//v1/users/99/currency'):
            result = display.process('economy.roblox.com',route,'GET',200,[],b'{"robux":0,"price":44}')
            self.assertEqual(json.loads(result), {'robux':99956,'price':44})
        restarted = self.relay()
        self.assertEqual(restarted.inventory.preview_balance(), 99956)
        self.assertEqual(len(restarted.inventory.data['purchases']), 1)

    def test_cached_identity_cannot_initialize_or_spend_before_fresh_authentication(self):
        relay = self.relay(authenticate=False)
        self.assertIsNone(relay.wallet_user)
        self.assertEqual(LocalInventory(self.path).preview_balance(), 0)
        session = SimpleNamespace(inventory=relay.inventory, native_wallet=relay)
        status, result = local_purchase_response(session,
            '/marketplace-sales/v1/item/beard/purchase-item', b'{"expectedPrice":44}')
        self.assertEqual(status, 409)
        self.assertEqual(result['reason'], 'LocalAccountNotReady')
        self.assertEqual(LocalInventory(self.path).data['purchases'], [])
        relay.balance_display.process('users.roblox.com','/v1/users/authenticated',
            'GET',200,[],b'{"id":99}')
        self.assertEqual(relay.wallet_user, 99)
        self.assertEqual(LocalInventory(self.path).preview_balance(), 100000)
        relay.balance_display.process('users.roblox.com','/v1/users/authenticated',
            'GET',401,[],b'{}')
        self.assertIsNone(relay.wallet_user)
        self.assertEqual(local_purchase_response(session,
            '/marketplace-sales/v1/item/beard/purchase-item', b'{"expectedPrice":44}')[0], 409)

    def test_display_only_does_not_initialize_spending_or_simulate_purchases(self):
        relay = self.relay(simulate=False)
        self.assertIsNone(relay.inventory)
        self.assertFalse(relay.simulate_purchases)
        self.assertEqual(LocalInventory(self.path).preview_balance(), 0)
        self.assertNotIn('source', self.settings.read())

    def test_explicit_balance_sets_available_wallet_without_recharging_history(self):
        first = self.relay()
        first.inventory.record('/marketplace-sales/v1/item/beard/purchase-item',
            {'expectedPurchaserId':99,'expectedPrice':44})
        restarted = self.relay(balance=500000)
        self.assertEqual(restarted.inventory.preview_balance(), 500000)
        self.assertEqual(len(restarted.inventory.data['purchases']), 1)
        self.assertEqual(self.settings.read()['source'], 'wallet')
        restarted.inventory.data['metadata']['second'] = {
            'id':456,'name':'Another accessory','assetTypeId':42,'itemType':'Asset','price':44}
        restarted.inventory.save()
        restarted.inventory.record('/marketplace-sales/v1/item/second/purchase-item',
            {'expectedPurchaserId':99,'expectedPrice':44})
        # Repeated authentication reads must not reset an explicit start amount.
        restarted.balance_display.process('users.roblox.com','/v1/users/authenticated',
            'GET',200,[],b'{"id":99}')
        self.assertEqual(restarted.inventory.preview_balance(), 499956)


if __name__ == '__main__':
    unittest.main()
