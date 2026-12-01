import gzip
import json
from pathlib import Path
from types import SimpleNamespace as NS
import tempfile
import unittest

import game_join_metadata as observer
from session_currency_proxy import HTTP1


class JoinMetadataTests(unittest.TestCase):
    def test_nested_join_configuration_records_field_names_but_no_values(self):
        secret='private-ticket-value'
        data={'joinScript':json.dumps({'ServerPublicKey':secret,'UserId':12345,'Token':secret}),
            'gameId':secret,'connections':[{'address':secret}]}
        report=observer.shape(data);text=json.dumps(report)
        self.assertIn('ServerPublicKey',text);self.assertIn('UserId',text)
        self.assertNotIn(secret,text);self.assertNotIn('12345',text)

    def test_only_expected_origin_route_and_enabled_capture_are_observed(self):
        with tempfile.TemporaryDirectory() as folder:
            session=NS(host='gamejoin.roblox.com',output=Path(folder),capture_avatar_assets=True)
            observer.observe(session,'/v1/join-game?private=secret',200,[('content-encoding','gzip')],gzip.compress(b'{"serverKey":"secret"}'))
            path=Path(folder)/'game-join-response-shape.json';report=json.loads(path.read_text())
            self.assertEqual(report['route'],'/v1/join-game');self.assertNotIn('secret',path.read_text())
            before=path.read_bytes();session.host='gamejoin.roblox.com.attacker.invalid'
            observer.observe(session,'/v1/join-game',200,[],b'{}');self.assertEqual(path.read_bytes(),before)
            session.host='gamejoin.roblox.com';session.capture_avatar_assets=False
            observer.observe(session,'/v1/join-game',200,[],b'{}');self.assertEqual(path.read_bytes(),before)

    def test_http1_join_observation_preserves_the_response_body(self):
        with tempfile.TemporaryDirectory() as folder:
            session=NS(host='gamejoin.roblox.com',output=Path(folder),capture_avatar_assets=True,
                edit=False,inventory=None,simulate_purchases=False,capture_purchases=False)
            layer=HTTP1(session)
            request=b'POST /v1/join-game HTTP/1.1\r\nHost: gamejoin.roblox.com\r\nContent-Length: 2\r\n\r\n{}'
            layer.feed(request,True)
            body=b'{"ServerPublicKey":"private-example","status":2}'
            response=b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body
            forwarded=layer.feed(response,False)
            self.assertEqual(forwarded.split(b'\r\n\r\n',1)[1],body)
            report=(Path(folder)/'game-join-response-shape.json').read_text()
            self.assertIn('ServerPublicKey',report);self.assertNotIn('private-example',report)


if __name__=='__main__':unittest.main()
