import unittest
import json
from pathlib import Path
import tempfile
from probe_quic_secrets import application_samples
from probe_quic_secrets import probe
from probe_quic_secrets import secret_authenticates, verified_cached_secrets
from aioquic.quic.crypto import CryptoPair
from aioquic.tls import CipherSuite


class ProbeSampleTests(unittest.TestCase):
    def test_cached_labels_require_packet_authentication_in_each_direction(self):
        random='ab'*32;client=bytes(range(32));server=bytes(range(48))
        samples={}
        for direction,secret,suite in ((True,client,CipherSuite.AES_128_GCM_SHA256),
                                       (False,server,CipherSuite.AES_256_GCM_SHA384)):
            sender=CryptoPair();sender.send.setup(cipher_suite=suite,secret=secret,version=1)
            pn=0xe1234567
            samples[direction]=sender.send.encrypt_packet(b'\x43'+b'c'*20+pn.to_bytes(4,'big'),b'\x01'+bytes(40),pn)
        valid=f'CLIENT_TRAFFIC_SECRET_0 {random} {client.hex()}\nSERVER_TRAFFIC_SECRET_0 {random} {server.hex()}\n'
        self.assertEqual(verified_cached_secrets(valid,random,samples,{},{}),{True:client,False:server})
        corrupt=valid.replace(server.hex(),bytes(reversed(server)).hex())
        self.assertEqual(verified_cached_secrets(corrupt,random,samples,{},{}),{True:client})
        self.assertEqual(verified_cached_secrets(valid,'cd'*32,samples,{},{}),{})
        self.assertFalse(secret_authenticates(server,samples[True],20))
        self.assertFalse(secret_authenticates(client,samples[True][:-1]+bytes([samples[True][-1]^1]),20))

    def test_malformed_cached_entries_cannot_count_as_verified_keys(self):
        text='comment\nCLIENT_TRAFFIC_SECRET_0 ab invalid-hex\nSERVER_TRAFFIC_SECRET_0 ab 00\n'
        self.assertEqual(verified_cached_secrets(text,'ab',{True:b'',False:b''},{},{}),{})

    def test_wrong_player_capture_is_rejected_before_process_access(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'quic-session.json').write_text(json.dumps({'client_random':'00'*32}))
            (root/'packets.hex').write_text('')
            (root/'metadata.jsonl').write_text(json.dumps({'player_pid':123})+'\n')
            with self.assertRaisesRegex(ValueError,'does not match'):
                probe(456,capture_dir=root)

    def test_direct_quic_synthetic_wrappers_are_valid_game_samples(self):
        body = b'\x40' + b'\x12' * 24
        rows = [(b'\x01\x00\x00\x04' + body).hex()] * 2
        metadata = [{'peer': ['127.0.0.1', 1234], 'from_client': direction,
                     'synthetic_wrapper': True} for direction in (True, False)]
        self.assertEqual(application_samples(rows, metadata), {True: body, False: body})

    def test_different_peers_do_not_supply_missing_direction(self):
        body = b'\x40' + b'\x12' * 24
        rows = [(b'\x01\x00\x00\x04' + body).hex()] * 3
        metadata = [{'peer': ['127.0.0.1', port], 'from_client': direction}
                    for port, direction in ((1234, True), (1234, True), (5678, False))]
        with self.assertRaisesRegex(ValueError, 'both directions'):
            application_samples(rows, metadata)
