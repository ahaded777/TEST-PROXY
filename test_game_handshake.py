import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aioquic.buffer import Buffer
from aioquic.tls import ClientHello,ServerHello,push_client_hello,push_server_hello
from inspect_game_handshake import negotiation,certificate_types,reassemble,inspect


def messages():
    client=ClientHello(random=b'c'*32,legacy_session_id=b'',cipher_suites=[0x1302,0x1303],
        legacy_compression_methods=[0],alpn_protocols=['rbx-rtcio'],supported_versions=[0x304],
        supported_groups=[29],signature_algorithms=[0x807],key_share=[(29,b'x'*32)],
        other_extensions=[(20,b'\x01\x02')])
    server=ServerHello(random=b's'*32,legacy_session_id=b'',cipher_suite=0x1302,
        compression_method=0,supported_version=0x304,key_share=(29,b'y'*32))
    output=[]
    for value,writer in ((client,push_client_hello),(server,push_server_hello)):
        buf=Buffer(capacity=4096);writer(buf,value);output.append(buf.data)
    return output


class GameHandshakeTests(unittest.TestCase):
    def test_public_negotiation_exposes_authentication_type_without_keys_or_payloads(self):
        client,server=messages();result=negotiation(client,server)
        self.assertTrue(result['client_hello_complete']);self.assertTrue(result['server_hello_complete'])
        self.assertEqual(result['offered_certificate_types'],{'server':['raw_public_key']})
        self.assertEqual(result['selected_cipher_suite'],'AES_256_GCM_SHA384')
        self.assertEqual(result['selected_key_share_group'],29)
        self.assertNotIn('random',result);self.assertNotIn('key_share',result)

    def test_incomplete_stream_is_reported_without_claiming_complete_negotiation(self):
        client,server=messages()
        self.assertFalse(negotiation(client[:-1],b'')['client_hello_complete'])
        self.assertFalse(negotiation(b'',server[:3])['server_hello_complete'])
        with self.assertRaisesRegex(ValueError,'Unexpected'):negotiation(b'\xff\x00\x00\x00',b'')

    def test_fragment_overlap_is_checked_and_gaps_do_not_fabricate_hello_bytes(self):
        self.assertEqual(reassemble([(2,b'cdef'),(0,b'abcd'),(6,b'g')]),b'abcdefg')
        self.assertEqual(reassemble([(0,b'ab'),(4,b'ef')]),b'ab')
        with self.assertRaisesRegex(ValueError,'Conflicting'):reassemble([(0,b'abcd'),(2,b'XX')])
        with self.assertRaisesRegex(ValueError,'bounded'):reassemble([(0,b'x'*(1024*1024+1))])

    def test_certificate_types_are_length_checked_and_x509_is_distinct(self):
        self.assertEqual(certificate_types([(19,b'\x02\x00\x02')]),{'client':['x509','raw_public_key']})
        for malformed in (b'',b'\x03\x02'):
            with self.subTest(value=malformed),self.assertRaises(ValueError):certificate_types([(20,malformed)])

    def test_empty_capture_never_reads_a_traffic_key_log(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'metadata.jsonl').write_text(json.dumps({'peer':['127.0.0.1',123],'from_client':True})+'\n')
            (root/'packets.hex').write_text('')
            with patch('inspect_game_handshake.CryptoPair') as crypto:
                result=inspect(root)
            crypto.assert_not_called();self.assertFalse(result['traffic_keys_read'])
            self.assertFalse(result['application_data_decrypted']);self.assertFalse(result['packets_sent'])


if __name__=='__main__':unittest.main()
