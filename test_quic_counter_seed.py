import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from aioquic.quic.crypto import CryptoPair
from aioquic.tls import CipherSuite
from quic_counter_seed import starting_counter
import game_skin_relay
from game_skin_relay import GameSkinRelay

class CounterSeedTests(unittest.TestCase):
    def test_late_session_counter_recovers_with_bounded_work_per_datagram(self):
        sender=CryptoPair();receiver=CryptoPair()
        for pair in (sender,receiver):
            for ctx in (pair.send,pair.recv):ctx.setup(cipher_suite=CipherSuite.AES_256_GCM_SHA384,secret=b'x'*48,version=1)
        relay=GameSkinRelay();relay.plan={'peer':['127.0.0.1',555],'server_cid_length':8}
        relay.contexts={False:receiver};relay.expected={False:10};relay.payloads=[b'\xea\0']
        flow=SimpleNamespace(server_conn=SimpleNamespace(address=('127.0.0.1',555)))
        with tempfile.TemporaryDirectory() as directory,patch.object(game_skin_relay,'_data_root',return_value=Path(directory)), \
             patch.object(relay,'load',return_value=True),patch.object(receiver,'decrypt_packet',wraps=receiver.decrypt_packet) as decrypt:
            for index in range(100):
                counter=10+1200*256+index
                packet=sender.send.encrypt_packet(b'\x40'+b'c'*8+bytes([counter&255]),b'\x01'+bytes(40),counter)
                previous=decrypt.call_count
                self.assertEqual(relay.process(flow,SimpleNamespace(content=packet,from_client=False)),packet)
                self.assertLessEqual(decrypt.call_count-previous,33)
                if relay.synced:break
            self.assertTrue(relay.synced)
            self.assertEqual(relay.expected[False],counter+1)
            self.assertLess(index,99)

    def test_full_width_random_counter_without_initial_authenticates(self):
        sender=CryptoPair();receiver=CryptoPair()
        for pair in (sender,receiver):
            for ctx in (pair.send,pair.recv):ctx.setup(cipher_suite=CipherSuite.AES_256_GCM_SHA384,secret=b'x'*48,version=1)
        counter=0xe1234567;cid=b'c'*20
        header=b'\x43'+cid+counter.to_bytes(4,'big')
        packet=sender.send.encrypt_packet(header,b'\x01'+b'\x00'*40,counter)
        seed=starting_counter(receiver,packet,21)
        self.assertEqual(seed,counter)
        self.assertEqual(receiver.decrypt_packet(packet,21,seed)[2],counter)
        self.assertEqual(starting_counter(receiver,packet,21,123),123)

if __name__=='__main__':unittest.main()
