import unittest
from aioquic.quic.crypto import CryptoPair
from aioquic.tls import CipherSuite
from quic_counter_seed import starting_counter

class CounterSeedTests(unittest.TestCase):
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
