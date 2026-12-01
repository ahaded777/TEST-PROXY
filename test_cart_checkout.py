"""Multi-item Marketplace checkout (cloud/v2/avatar-marketplace-orders) simulation."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from hpack import Decoder, Encoder

from local_inventory import LocalInventory
from session_currency_proxy import HTTP1, HTTP2, frame, mock_payload
from test_session_purchase_mock import frames

ORDER = '/cloud/v2/avatar-marketplace-orders?idempotencyKey.key=00000000-test'
# Shape built by the client's checkout page: collectible IDs and price only,
# no assetId/bundleId on the request lines.
FIELDS = {'purchasingUser': 'users/42', 'strategy': 'BEST_EFFORT',
          'fulfillmentGroups': [{'lineItems': [
              {'collectibleItemId': 'cid-hat', 'collectibleProductId': 'pid-hat', 'agreedPriceRobux': 50},
              {'collectibleItemId': 'cid-shoes', 'collectibleProductId': 'pid-shoes', 'agreedPriceRobux': 80},
              {'collectibleProductId': 'pid-scarf', 'agreedPriceRobux': 10}]}]}


class CartCheckoutTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.inv = LocalInventory(self.path / 'inventory.json')
        self.inv.data['activeUserId'] = 42
        self.inv.data['previewBalance'] = 1000
        self.inv.data['metadata'] = {
            'cid-hat': {'id': 111, 'name': 'Hat', 'assetTypeId': 8, 'itemType': 'Asset',
                        'collectibleItemId': 'cid-hat', 'collectibleProductId': 'pid-hat'},
            'cid-shoes': {'id': 222, 'name': 'Shoes', 'itemType': 'Bundle', 'bundleType': 3,
                          'collectibleItemId': 'cid-shoes', 'collectibleProductId': 'pid-shoes', 'items': []},
            'cid-scarf': {'id': 333, 'name': 'Scarf', 'assetTypeId': 43, 'itemType': 'Asset',
                          'collectibleItemId': 'cid-scarf', 'collectibleProductId': 'pid-scarf'}}
        self.session = SimpleNamespace(inventory=self.inv, edit=True, simulate_purchases=True,
                                       capture_purchases=False, capture_avatar_assets=False,
                                       host='apis.roblox.com', output=self.path, balance=100, modified=0)

    def assert_lines(self, result):
        lines = result['fulfillmentGroups'][0]['lineItems']
        self.assertEqual(result['status'], 'SUCCEEDED')
        self.assertTrue(all(line['status'] == 'SUCCEEDED' for line in lines))
        self.assertEqual(lines[0]['assetId'], '111')
        self.assertEqual(lines[1]['bundleId'], '222')
        self.assertNotIn('assetId', lines[1])
        self.assertEqual(lines[2]['assetId'], '333')  # matched by collectibleProductId
        self.assertEqual(lines[0]['collectibleProductId'], 'pid-hat')
        self.assertEqual({p['collectibleItemId'] for p in self.inv.data['purchases']},
                         {'cid-hat', 'cid-shoes', 'cid-scarf'})

    def test_mock_payload_adds_ids_without_mutating_request(self):
        result = mock_payload(ORDER, FIELDS, self.inv)
        self.assertEqual(result['fulfillmentGroups'][0]['lineItems'][0]['assetId'], '111')
        self.assertNotIn('status', FIELDS['fulfillmentGroups'][0]['lineItems'][0])
        self.assertNotIn('assetId', FIELDS['fulfillmentGroups'][0]['lineItems'][0])

    def test_unknown_item_keeps_status_without_guessing_an_id(self):
        fields = {'fulfillmentGroups': [{'lineItems': [{'collectibleItemId': 'nope'}]}]}
        line = mock_payload(ORDER, fields, self.inv)['fulfillmentGroups'][0]['lineItems'][0]
        self.assertEqual(line['status'], 'SUCCEEDED')
        self.assertNotIn('assetId', line)
        self.assertNotIn('bundleId', line)

    def test_http1_checkout_returns_per_item_results(self):
        http = HTTP1(self.session)
        body = json.dumps(FIELDS).encode()
        request = (b'POST ' + ORDER.encode() + b' HTTP/1.1\r\nHost: apis.roblox.com\r\n'
                   b'Content-Type: application/json\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n\r\n' + body)
        upstream = http.feed(request, True)
        self.assertTrue(upstream.startswith(b'GET '))
        self.assertNotIn(b'agreedPriceRobux', upstream)
        response = http.feed(b'HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n', False)
        head, payload = response.split(b'\r\n\r\n', 1)
        self.assertIn(b' 200 ', head.split(b'\r\n')[0] + b' ')
        self.assert_lines(json.loads(payload))

    def test_http2_checkout_returns_per_item_results(self):
        http = HTTP2(self.session)
        body = json.dumps(FIELDS).encode()
        headers = Encoder().encode([(':method', 'POST'), (':scheme', 'https'), (':authority', 'apis.roblox.com'),
                                    (':path', ORDER), ('content-length', str(len(body)))])
        upstream = http.feed(HTTP2.PREFACE + frame(1, 4, 1, headers) + frame(0, 1, 1, body), True)
        entries = frames(upstream)
        self.assertEqual(dict(Decoder().decode(entries[0][3]))[':method'], 'GET')
        self.assertFalse(any(kind == 0 for kind, flags, stream, payload in entries))
        response = http.feed(frame(1, 5, 1, Encoder().encode([(':status', '404')])), False)
        payload = b''.join(payload for kind, flags, stream, payload in frames(response) if kind == 0)
        self.assert_lines(json.loads(payload))


if __name__ == '__main__':
    unittest.main()
