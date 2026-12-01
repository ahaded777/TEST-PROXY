"""Unit and mock transport checks; these do not assert Roblox rendered a value."""
import gzip
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from hpack import Encoder, Decoder
from local_robux_display import BalanceDisplay, DisplaySettings
from session_currency_proxy import HTTP1, HTTP2, Relay, frame
from test_session_purchase_mock import frames
from xmodz_services import XmodzLocalService


class DisplayFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.settings = DisplaySettings(self.root / 'local-robux-display.json')
        self.display = BalanceDisplay(self.settings, self.root / 'robux-display')
        self.settings.apply(True, 100000)

    def process(self, body=b'{"robux":0}', path='/v1/user/currency', host='economy.roblox.com',
                method='GET', status=200, headers=(), **kwargs):
        return self.display.process(host, path, method, status, headers, body, **kwargs)

    def identify(self, uid=42):
        self.process(json.dumps({'id': uid}).encode(), '/v1/users/authenticated/app-launch-info', 'users.roblox.com')


class DisplayUnitTests(DisplayFixture):
    def test_requested_amounts(self):
        for amount in (0, 1000, 100000, 1000000, 2000000000):
            with self.subTest(amount=amount):
                self.settings.apply(True, amount)
                self.assertEqual(json.loads(self.process())['robux'], amount)

    def test_changed_amount_reloads_in_existing_controller(self):
        self.assertEqual(json.loads(self.process())['robux'], 100000)
        DisplaySettings(self.settings.path).apply(True, 500000)
        self.assertEqual(json.loads(self.process())['robux'], 500000)

    def test_disable_returns_latest_original_bytes(self):
        self.process()
        self.settings.apply(False, 100000)
        self.assertEqual(self.process(b'{ "robux": 23, "price": 10 }'), b'{ "robux": 23, "price": 10 }')

    def test_reset_keeps_configured_amount_and_restores_upstream(self):
        self.settings.reset()
        self.assertFalse(self.settings.read()['enabled'])
        self.assertEqual(self.settings.read()['amount'], 100000)
        self.assertEqual(self.process(b'{"robux":9}'), b'{"robux":9}')

    def test_invalid_input_does_not_change_saved_config(self):
        before = self.settings.path.read_bytes()
        for value in (-1, '-1', '', None, True, False, 1.2, '1.0', '1e6', '+1', '1_000', '1,000',
                      'NaN', 'Infinity', 2000000001, '1' * 1000, '١٠٠٠'):
            with self.subTest(value=str(value)[:30]), self.assertRaises(ValueError):
                self.settings.apply(True, value)
            self.assertEqual(self.settings.path.read_bytes(), before)

    def test_missing_unexpected_or_malformed_fields_remain_exact(self):
        for body in (b'{}', b'[]', b'null', b'42', b'bad-json', b'{"price":10}',
                     b'{"robux":null}', b'{"robux":[]}', b'{"robux":true}', b'{"robux":"4"}',
                     b'{"robux":-1}', b'{"robux":1.5}', b'{"nested":{"robux":10}}'):
            with self.subTest(body=body):
                self.assertEqual(self.process(body), body)

    def test_other_fields_and_item_prices_are_unchanged(self):
        source = {'robux': 0, 'priceInRobux': 25, 'price': 10, 'items': [
            {'price': 200, 'robux': 9}], 'metadata': {'a': [1, None, True]}}
        expected = dict(source, robux=100000)
        self.assertEqual(json.loads(self.process(json.dumps(source).encode())), expected)

    def test_only_allowlisted_get_balance_routes(self):
        body = b'{"robux":2,"price":20}'
        for kwargs in ({'method': 'POST'}, {'method': 'HEAD'}, {'status': 401}, {'status': 500},
                       {'host': 'catalog.roblox.com'}, {'host': 'apis.roblox.com'},
                       {'path': '/v1/user/currency/purchase'}, {'path': '/catalog/currency'},
                       {'path': '/v1/products/1'}, {'path': '/v1/transactions'},
                       {'path': '/v1/user/currency/extra'}):
            with self.subTest(kwargs=kwargs):
                self.assertEqual(self.process(body, **kwargs), body)

    def test_numeric_user_route_requires_live_authenticated_identity(self):
        body = b'{"robux":0}'
        self.assertEqual(self.process(body, '/v1/users/42/currency'), body)
        self.identify()
        self.assertEqual(json.loads(self.process(path='/v1/users/42/currency'))['robux'], 100000)
        self.assertEqual(self.process(body, '/v1/users/43/currency'), body)
        self.identify(43)
        self.assertEqual(self.process(body, '/v1/users/42/currency'), body)

    def test_both_observed_routes_share_value_and_preserve_original_evidence(self):
        self.identify()
        for path in ('//v1/users/42/currency', '/v1/users/42/currency?x=1', '//v1/user/currency'):
            self.assertEqual(json.loads(self.process(path=path))['robux'], 100000)
        self.assertEqual((self.root / 'robux-display' / 'user-original.bin').read_bytes(), b'{"robux":0}')
        self.assertEqual((self.root / 'robux-display' / 'current-user-original.bin').read_bytes(), b'{"robux":0}')
        self.assertFalse(json.loads((self.root / 'robux-display' / 'status.json').read_text())['clientRenderingVerified'])

    def test_gzip_and_invalid_encoding(self):
        original = gzip.compress(b'{"robux":7,"price":99}')
        result = self.process(original, headers=[('content-encoding', 'gzip')])
        self.assertEqual(json.loads(gzip.decompress(result)), {'robux': 100000, 'price': 99})
        self.assertEqual(self.process(b'not-gzip', headers=[('content-encoding', 'gzip')]), b'not-gzip')

    def test_observation_mode_never_changes_response(self):
        self.assertEqual(self.process(editable=False), b'{"robux":0}')

    def test_invalid_configuration_fails_closed(self):
        for value in ('[]', '{', '{"version":1,"enabled":true,"amount":-1}',
                      '{"version":1,"enabled":true,"amount":"1000"}',
                      '{"version":1,"enabled":1,"amount":1000}'):
            self.settings.path.write_text(value)
            self.assertEqual(self.process(), b'{"robux":0}')
            self.assertFalse(self.settings.read()['enabled'])

    def test_missing_configuration_is_disabled(self):
        self.settings.path.unlink()
        self.assertEqual(self.process(), b'{"robux":0}')

    def test_persistence_in_fresh_python_process(self):
        code = 'import json,sys; from local_robux_display import DisplaySettings; print(json.dumps(DisplaySettings(sys.argv[1]).read()))'
        result = subprocess.run([sys.executable, '-c', code, str(self.settings.path)],
                                check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(result.stdout), {'version': 1, 'enabled': True, 'amount': 100000})

    def test_evidence_save_failure_does_not_break_response(self):
        with patch('local_robux_display.atomic_json', side_effect=PermissionError()):
            self.assertEqual(json.loads(self.process())['robux'], 100000)

    def test_config_save_failure_preserves_previous_config(self):
        with patch('local_robux_display.os.replace', side_effect=PermissionError()):
            with self.assertRaises(OSError):
                self.settings.apply(True, 500000)
        self.assertEqual(self.settings.read()['amount'], 100000)
        self.assertEqual(list(self.root.glob('*.tmp')), [])

    def test_service_state_is_separate_from_purchase_balance(self):
        service = XmodzLocalService(self.root / 'inventory.json', self.root / 'settings.json')
        service.set_preview_balance(12)
        service.set_custom_robux_display(True, 1000000)
        self.assertEqual(service.preview_balance(), 12)
        restarted = XmodzLocalService(self.root / 'inventory.json', self.root / 'settings.json')
        self.assertEqual(restarted.custom_robux_display()['amount'], 1000000)
        restarted.reset_custom_robux_display()
        self.assertFalse(service.custom_robux_display()['enabled'])

    def test_relay_without_balance_argument_does_not_overwrite_settings(self):
        args = SimpleNamespace(keys=str(self.root/'keys'), output=str(self.root/'responses'), balance=None,
            edit=True, simulate_purchases=False, capture_purchases=False, simulate_inventory=False)
        with patch('local_robux_display.diagnostics_root', return_value=self.root):
            relay = Relay(args)
        self.assertEqual(relay.balance_display.settings.read()['amount'], 100000)
        self.assertTrue(relay.balance_display.settings.read()['enabled'])


class MockTransportTests(DisplayFixture):
    def session(self):
        return SimpleNamespace(host='economy.roblox.com', edit=True, simulate_purchases=False,
            capture_purchases=False, output=self.root/'responses', inventory=None, balance_display=self.display)

    def http1_read(self, http, path='/v1/user/currency', body=b'{"robux":0}', method='GET', extra=b''):
        request = method.encode() + b' ' + path.encode() + b' HTTP/1.1\r\nHost: economy.roblox.com\r\n\r\n'
        upstream = http.feed(request, True)
        self.assertEqual(upstream, request)
        response = b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: ' + str(len(body)).encode() + b'\r\n' + extra + b'\r\n' + body
        result = http.feed(response[:15], False) + http.feed(response[15:], False)
        return result

    def test_http1_apply_change_disable_on_same_connection(self):
        http = HTTP1(self.session())
        self.assertEqual(json.loads(self.http1_read(http).split(b'\r\n\r\n')[1])['robux'], 100000)
        self.settings.apply(True, 500000)
        self.assertEqual(json.loads(self.http1_read(http).split(b'\r\n\r\n')[1])['robux'], 500000)
        self.settings.reset()
        original = b'{ "robux": 81 }'
        self.assertEqual(self.http1_read(http, body=original).split(b'\r\n\r\n')[1], original)

    def test_http1_catalog_and_currency_post_are_untouched(self):
        for method, path in (('GET', '/v1/catalog/details'), ('POST', '/v1/user/currency')):
            http = HTTP1(self.session())
            source = b'{"robux":20,"price":88}'
            self.assertEqual(self.http1_read(http, path, source, method).split(b'\r\n\r\n')[1], source)

    def test_http1_gzip_length_and_cache_headers(self):
        source = gzip.compress(b'{"robux":0,"price":99}')
        response = self.http1_read(HTTP1(self.session()), body=source,
                                  extra=b'Content-Encoding: gzip\r\nETag: old\r\n')
        head, body = response.split(b'\r\n\r\n')
        self.assertEqual(json.loads(gzip.decompress(body)), {'robux': 100000, 'price': 99})
        self.assertIn(b'content-length: ' + str(len(body)).encode(), head.lower())
        self.assertNotIn(b'etag:', head.lower())
        self.assertIn(b'cache-control: no-store', head.lower())

    def test_http2_multiple_balance_routes_dynamic_settings_and_hpack(self):
        self.identify()
        http = HTTP2(self.session())
        client_encoder, server_encoder, response_decoder = Encoder(), Encoder(), Decoder()
        for stream, path, amount in ((1, '//v1/user/currency', 100000),
                                     (3, '/v1/users/42/currency', 500000),
                                     (5, '/v1/user/currency', None)):
            if amount is None:
                self.settings.reset()
            else:
                self.settings.apply(True, amount)
            request = (HTTP2.PREFACE if stream == 1 else b'') + frame(1,5,stream,client_encoder.encode([
                (':method','GET'),(':scheme','https'),(':authority','economy.roblox.com'),(':path',path)]))
            self.assertEqual(http.feed(request,True), request)
            source = b'{"robux":23,"price":19}'
            raw = frame(1,4,stream,server_encoder.encode([(':status','200'),('content-length',str(len(source))),
                ('content-type','application/json'),('etag','old')])) + frame(0,1,stream,source)
            output = frames(http.feed(raw[:12], False) + http.feed(raw[12:], False))
            headers = dict(response_decoder.decode(output[0][3]))
            payload = b''.join(p for kind,flags,s,p in output if kind == 0)
            self.assertEqual(json.loads(payload), {'robux':23 if amount is None else amount,'price':19})
            self.assertEqual(int(headers['content-length']), len(payload))
            self.assertEqual(headers['cache-control'], 'no-store')
            self.assertNotIn('etag', headers)

    def test_http2_identity_response_shared_across_host_sessions(self):
        auth_session = self.session()
        auth_session.host = 'users.roblox.com'
        http = HTTP2(auth_session)
        request = HTTP2.PREFACE + frame(1,5,1,Encoder().encode([
            (':method','GET'),(':scheme','https'),(':authority','users.roblox.com'),
            (':path','/v1/users/authenticated/app-launch-info')]))
        http.feed(request,True)
        source = b'{"id":42}'
        http.feed(frame(1,4,1,Encoder().encode([(':status','200')])) + frame(0,1,1,source),False)
        self.assertEqual(self.display.user_id,42)
        self.assertEqual(json.loads(self.process(path='/v1/users/42/currency'))['robux'],100000)


if __name__ == '__main__':
    unittest.main()
