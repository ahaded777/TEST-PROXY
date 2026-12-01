import hashlib
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from hpack import Decoder, Encoder

from session_currency_proxy import HTTP2, RecordDirection, Relay, expand, frame, mock_payload, local_purchase_response
from local_inventory import LocalInventory


def frames(data):
    if data.startswith(HTTP2.PREFACE):
        data = data[len(HTTP2.PREFACE):]
    result = []
    while data:
        length = int.from_bytes(data[:3], "big")
        assert len(data) >= 9 + length
        result.append((data[3], data[4], int.from_bytes(data[5:9], "big"), data[9:9+length]))
        data = data[9+length:]
    return result


class PurchaseMockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.session = SimpleNamespace(simulate_purchases=True, edit=True, host="apis.roblox.com",
                                       output=Path(self.temp.name), balance=67676767, modified=0)
        self.http = HTTP2(self.session)
        self.client_encoder = Encoder()

    def request(self, stream, method, path, body=b"", preface=False):
        headers = [(":method", method), (":scheme", "https"), (":authority", "apis.roblox.com"),
                   (":path", path), ("authorization", "PRIVATE-TEST-ONLY"),
                   ("content-length", str(len(body)))]
        data = (HTTP2.PREFACE if preface else b"") + frame(1, 4 | (0 if body else 1), stream, self.client_encoder.encode(headers))
        if body:
            data += frame(0, 1, stream, body)
        return data

    def test_bulk_cart_is_blocked_before_network_and_returns_per_item_results(self):
        inventory=LocalInventory(Path(self.temp.name)/'inventory.json')
        inventory.data['activeUserId']=42
        inventory.data['previewBalance']=100
        inventory.data['metadata']={'cart-hat':{'id':123,'name':'Hat','assetTypeId':8,'itemType':'Asset','price':25}}
        self.session.inventory=inventory
        fields={'fulfillmentGroups':[{'lineItems':[{'assetId':123}]}]}
        upstream=self.http.feed(self.request(1,'POST','/cloud/v2/avatar-marketplace-orders',
            json.dumps(fields).encode(),True),True)
        entries=frames(upstream)
        self.assertEqual(dict(Decoder().decode(entries[0][3]))[':method'],'GET')
        self.assertFalse(any(kind==0 for kind,flags,stream,payload in entries))
        self.assertNotIn(b'assetId',upstream)
        result=self.http.feed(frame(1,5,1,Encoder().encode([(':status','404')])),False)
        payload=b''.join(payload for kind,flags,stream,payload in frames(result) if kind==0)
        self.assertEqual(json.loads(payload)['fulfillmentGroups'][0]['lineItems'][0]['status'],'SUCCEEDED')
        self.assertEqual(len(inventory.data['purchases']),1)

    def test_local_save_error_returns_clear_failure_and_rolls_back_preview(self):
        inventory=LocalInventory(Path(self.temp.name)/'inventory.json')
        inventory.data['activeUserId']=42
        inventory.data['previewBalance']=100
        inventory.data['metadata']={'collar':{'id':77,'name':'White Fur Collar','assetTypeId':43,
            'itemType':'Asset','price':25}}
        session=SimpleNamespace(inventory=inventory,output=Path(self.temp.name))
        before=json.dumps(inventory.data,sort_keys=True)
        with patch.object(inventory,'save',side_effect=PermissionError('file locked')):
            status,result=local_purchase_response(session,
                '/marketplace-sales/v1/item/collar/purchase-item',
                b'{"expectedPurchaserId":42}')
        self.assertEqual(status,503)
        self.assertEqual(result['reason'],'LocalSaveFailed')
        self.assertIn('No Roblox purchase was sent',result['errorMessage'])
        self.assertEqual(json.dumps(inventory.data,sort_keys=True),before)

    def test_purchase_is_replaced_before_network_and_next_stream_hpack_is_valid(self):
        request = self.request(1, "POST", "/marketplace-sales/v1/item/test/purchase-item",
                               b'{"expectedPrice":100,"SECRET-PURCHASE-BODY":true}', True)
        upstream = self.http.feed(request, True)
        decoded = frames(upstream)
        self.assertEqual(len(decoded), 1)
        self.assertEqual(decoded[0][1], 5)  # END_HEADERS | END_STREAM
        decoder = Decoder()
        headers = dict(decoder.decode(decoded[0][3]))
        self.assertEqual(headers[":method"], "GET")
        self.assertEqual(headers[":path"], "/__local_purchase_simulation_probe__")
        self.assertNotIn("authorization", headers)
        self.assertNotIn(b"SECRET-PURCHASE-BODY", upstream)
        next_request = self.http.feed(self.request(3, "GET", "/ordinary-read"), True)
        next_headers = dict(decoder.decode(frames(next_request)[0][3]))
        self.assertEqual(next_headers[":path"], "/ordinary-read")

    def test_mock_response_is_marked_local_and_has_correct_length(self):
        self.http.feed(self.request(1, "POST", "/v1/purchases/products/123", b"{}", True), True)
        encoder = Encoder()
        upstream = frame(1, 4, 1, encoder.encode([(':status', '404'), ('content-type', 'application/json'), ('content-length', '2')]))
        upstream += frame(0, 1, 1, b"{}")
        response = frames(self.http.feed(upstream, False))
        headers = dict(Decoder().decode(response[0][3]))
        body = response[1][3]
        self.assertEqual(headers[":status"], "200")
        self.assertEqual(int(headers["content-length"]), len(body))
        self.assertEqual(headers["x-local-simulation"], "true")
        result = json.loads(body)
        self.assertTrue(result["purchased"])
        self.assertTrue(result["simulation"])
        self.assertEqual(result["productId"], 123)

    def test_encrypted_client_record_is_reencrypted_as_read_only_get(self):
        secret = b"S" * 48
        self.session.keys = SimpleNamespace(get=lambda label, random: secret if label == 'CLIENT_TRAFFIC_SECRET_0' else None)
        self.session.random = "00" * 32
        self.session.cipher = 0x1302
        self.session.http = self.http
        key = expand(secret, b'key', 32, hashlib.sha384)
        iv = expand(secret, b'iv', 12, hashlib.sha384)
        aead = AESGCM(key)
        plain = self.request(1, 'POST', '/v1/purchases/products/123', b'{"never":"forward"}', True) + b'\x17'
        header = b'\x17\x03\x03' + (len(plain) + 16).to_bytes(2, 'big')
        record = header + aead.encrypt(iv, plain, header)
        direction = RecordDirection(self.session, True)
        result = direction.feed(record[:11])
        self.assertEqual(result, b'')
        result = direction.feed(record[11:])
        decoded = aead.decrypt(iv, result[5:], result[:5])
        headers = dict(Decoder().decode(frames(decoded[:-1])[0][3]))
        self.assertEqual(headers[':method'], 'GET')
        self.assertNotIn(b'never', decoded)

    def test_unreadable_client_application_record_is_blocked(self):
        self.session.keys = SimpleNamespace(get=lambda label, random: None)
        self.session.random = "00" * 32
        self.session.cipher = 0x1302
        direction = RecordDirection(self.session, True)
        with self.assertRaisesRegex(ValueError, 'blocked undecodable'):
            direction.feed(b'\x17\x03\x03\x00\x10' + b'X' * 16)

    def test_inventory_only_edit_rewrites_encrypted_avatar_request(self):
        state=LocalInventory(Path(self.temp.name)/'state.json');state.data['activeUserId']=42
        self.session.inventory=state;self.session.host='avatar.roblox.com'
        self.session.simulate_purchases=False
        secret=b'S'*48
        self.session.keys=SimpleNamespace(get=lambda label,random:secret if label=='CLIENT_TRAFFIC_SECRET_0' else None)
        self.session.random='00'*32;self.session.cipher=0x1302;self.session.http=self.http
        aead=AESGCM(expand(secret,b'key',32,hashlib.sha384));iv=expand(secret,b'iv',12,hashlib.sha384)
        plain=self.request(1,'PATCH','/v4/avatar',b'{"assets":[]}',True)+b'\x17'
        header=b'\x17\x03\x03'+(len(plain)+16).to_bytes(2,'big')
        direction=RecordDirection(self.session,True)
        result=direction.feed(header+aead.encrypt(iv,plain,header))
        decoded=aead.decrypt(iv,result[5:],result[:5])
        headers=dict(Decoder().decode(frames(decoded[:-1])[0][3]))
        self.assertEqual(headers[':method'],'GET')
        self.assertEqual(headers[':path'],'/v4/avatar/users/42')
        self.assertNotIn(b'assets',decoded)

    def test_http1_purchase_body_never_leaves_and_response_is_mocked(self):
        raw = (b'POST /v1/purchases/products/123 HTTP/1.1\r\nHost: apis.roblox.com\r\n'
               b'Authorization: PRIVATE-TEST-ONLY\r\nContent-Length: 14\r\n\r\n{"price":10000}')
        upstream = self.http.feed(raw[:100], True) + self.http.feed(raw[100:], True)
        self.assertTrue(upstream.startswith(b'GET /__local_purchase_simulation_probe__ HTTP/1.1'))
        self.assertNotIn(b'Authorization', upstream)
        self.assertNotIn(b'price', upstream)
        response = self.http.feed(b'HTTP/1.1 404 Not Found\r\nContent-Length: 2\r\n\r\n{}', False)
        headers, body = response.split(b'\r\n\r\n', 1)
        self.assertIn(b'200', headers.split(b'\r\n')[0])
        self.assertTrue(json.loads(body)['simulation'])

    def test_http1_read_only_request_is_preserved(self):
        request = b'GET /read-only HTTP/1.1\r\nHost: apis.roblox.com\r\n\r\n'
        upstream = self.http.feed(request, True)
        self.assertTrue(upstream.startswith(b'GET /read-only HTTP/1.1'))
        response = b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}'
        downstream = self.http.feed(response, False)
        self.assertTrue(downstream.endswith(b'{}'))

    def test_look_fixture_has_one_local_result_per_item(self):
        directory = Path(self.temp.name) / 'diagnostics'
        directory.mkdir()
        (directory / 'look-123.json').write_text(json.dumps({'look': {'items': [
            {'id': 11, 'itemType': 'Asset'}, {'id': 22, 'itemType': 'Bundle'}]}}))
        with patch('session_currency_proxy.diagnostics_root', return_value=directory):
            result = mock_payload('/look-api/v2/looks/123/purchase')
        self.assertEqual(result['lookId'], '123')
        self.assertEqual([item['itemId'] for item in result['purchaseResults']], [11, 22])
        self.assertTrue(all(item['simulation'] for item in result['purchaseResults']))

    def test_item_mock_matches_captured_genuine_success_contract(self):
        result = mock_payload('/marketplace-sales/v1/item/test-item/purchase-item')
        self.assertEqual({k:v for k,v in result.items() if k != 'simulation'}, {
            'purchaseResult': 'Purchase transaction success', 'purchased': True,
            'pending': False, 'errorMessage': None})
        self.assertTrue(result['simulation'])

    def test_passive_capture_preserves_original_bytes_even_if_parser_fails(self):
        message = SimpleNamespace(content=b'ORIGINAL-NETWORK-BYTES', from_client=True)
        def fail(data):
            raise ValueError('unrecognized capture format')
        session = SimpleNamespace(edit=False, directions={True: SimpleNamespace(feed=fail)})
        relay = object.__new__(Relay)
        relay.sessions = {'connection': session}
        killed = []
        flow = SimpleNamespace(messages=[message], client_conn=SimpleNamespace(id='connection'), kill=lambda: killed.append(True))
        relay.tcp_message(flow)
        self.assertEqual(message.content, b'ORIGINAL-NETWORK-BYTES')
        self.assertFalse(killed)

    def test_http1_avatar_patch_is_blocked_and_saved_locally(self):
        self.session.host = 'avatar.roblox.com'
        state = LocalInventory(Path(self.temp.name) / 'local.json')
        state.data['activeUserId'] = 42
        self.session.inventory = state
        payload = json.dumps({'updateTypes': [4], 'avatarDefinition': {'updateAvatarModel': {'assets': [{'id': 123}]}}}).encode()
        request = b'PATCH /v4/avatar HTTP/1.1\r\nHost: avatar.roblox.com\r\nContent-Length: ' + str(len(payload)).encode() + b'\r\n\r\n' + payload
        upstream = self.http.feed(request, True)
        self.assertTrue(upstream.startswith(b'GET /v4/avatar/users/42 HTTP/1.1'))
        self.assertNotIn(b'PATCH', upstream)
        self.assertNotIn(b'123', upstream)
        body = json.dumps({'avatarModel': {'assets': [{'id': 999}], 'playerAvatarType': 'R15'}}).encode()
        reply = b'HTTP/1.1 200 OK\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n\r\n' + body
        result = self.http.feed(reply, False).split(b'\r\n\r\n', 1)[1]
        acknowledgement = json.loads(result)
        self.assertTrue(acknowledgement['success'])
        self.assertEqual(acknowledgement['invalidAssets'], [])
        self.assertEqual(acknowledgement['validation']['invalidAssets'], [])
        self.assertNotIn('avatarModel', acknowledgement)
        self.assertEqual(state.data['localAvatars']['42']['assets'][0]['id'], 123)

    def test_http2_avatar_patch_is_blocked_and_saved_locally(self):
        self.session.host = 'avatar.roblox.com'
        state = LocalInventory(Path(self.temp.name) / 'local-h2.json')
        state.data['activeUserId'] = 42
        self.session.inventory = state
        payload = json.dumps({'updateTypes': [4], 'avatarDefinition': {'updateAvatarModel': {'assets': [{'id': 123}]}}}).encode()
        upstream = self.http.feed(self.request(1, 'PATCH', '/v4/avatar', payload, True), True)
        headers = dict(Decoder().decode(frames(upstream)[0][3]))
        self.assertEqual(headers[':method'], 'GET')
        self.assertEqual(headers[':path'], '/v4/avatar/users/42')
        self.assertNotIn(b'123', upstream)
        body = json.dumps({'avatarModel': {'assets': [{'id': 999}], 'playerAvatarType': 'R15'}}).encode()
        encoder = Encoder()
        response = frame(1, 4, 1, encoder.encode([(':status','200'),('content-length',str(len(body)))]))
        response += frame(0, 1, 1, body)
        downstream = frames(self.http.feed(response, False))
        acknowledgement = json.loads(downstream[1][3])
        self.assertTrue(acknowledgement['success'])
        self.assertEqual(acknowledgement['validation']['invalidAssets'], [])
        self.assertNotIn('avatarModel', acknowledgement)
        self.assertEqual(state.data['localAvatars']['42']['assets'][0]['id'], 123)

    def test_http2_emote_config_patch_is_blocked_and_saved_locally(self):
        self.session.host='avatar.roblox.com'
        state=LocalInventory(Path(self.temp.name)/'emotes-h2.json')
        state.data['activeUserId']=42;self.session.inventory=state
        payload=json.dumps({'updateTypes':[5],'avatarDefinition':{'updateAvatarConfig':{
            'emoteRequestModels':[{'position':2,'assetId':123456}]}}}).encode()
        upstream=self.http.feed(self.request(1,'PATCH','/v4/avatar',payload,True),True)
        headers=dict(Decoder().decode(frames(upstream)[0][3]))
        self.assertEqual(headers[':method'],'GET')
        self.assertNotIn(b'123456',upstream)
        body=json.dumps({'avatarModel':{'assets':[{'id':999}]}}).encode()
        encoder=Encoder()
        response=frame(1,4,1,encoder.encode([(':status','200'),('content-length',str(len(body)))]))
        response+=frame(0,1,1,body)
        downstream=frames(self.http.feed(response,False))
        self.assertTrue(json.loads(downstream[1][3])['success'])
        self.assertEqual(state.data['localAvatarConfigurations']['42']['emotes'][0]['assetId'],123456)
        self.assertEqual(state.data['localAvatars']['42']['assets'],[{'id':999}])


if __name__ == '__main__':
    unittest.main()
