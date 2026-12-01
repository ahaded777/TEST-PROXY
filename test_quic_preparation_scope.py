import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from aioquic.quic.crypto import CryptoPair
from aioquic.tls import CipherSuite
import decode_game_quic as decoder

class PreparationScopeTests(unittest.TestCase):
    def test_complete_local_session_avoids_global_log_and_partial_session_does_not(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);local=root/'session.keys';global_log=root/'global.keys'
            random='ab'*32
            client='CLIENT_TRAFFIC_SECRET_0 '+random+' '+'11'*48+'\n'
            server='SERVER_TRAFFIC_SECRET_0 '+random+' '+'22'*48+'\n'
            local.write_text(client+server)
            text,source=decoder.keylog_for_session(random,local,global_log)
            self.assertEqual(source,'session_file');self.assertEqual(text,client+server)
            local.write_text(client);global_log.write_text(server)
            text,source=decoder.keylog_for_session(random,local,global_log)
            self.assertEqual(source,'global_and_session_files');self.assertIn(server.strip(),text)
            # A different handshake cannot reuse this session's fast path.
            _,source=decoder.keylog_for_session('cd'*32,local,global_log)
            self.assertEqual(source,'global_and_session_files')

    def test_server_only_output_matches_authenticated_server_subset(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);capture=root/'diagnostics/game-udp/test';capture.mkdir(parents=True)
            (root/'diagnostics/roblox-tls.keys').write_text('')
            packets=[];metadata=[];keys=[]
            for client,secret in ((True,b'c'*48),(False,b's'*48)):
                sender=CryptoPair();sender.send.setup(cipher_suite=CipherSuite.AES_256_GCM_SHA384,secret=secret,version=1)
                header=b'\x43'+b'd'*20+bytes(4)
                packet=sender.send.encrypt_packet(header,b'\x01'+bytes(40),0)
                packets.append((b'\x01\0\0\x04'+packet).hex())
                metadata.append(json.dumps({'from_client':client,'peer':['127.0.0.1',443]}))
                keys.append(('CLIENT' if client else 'SERVER')+'_TRAFFIC_SECRET_0 '+'aa'*32+' '+secret.hex())
            (capture/'packets.hex').write_text('\n'.join(packets))
            (capture/'metadata.jsonl').write_text('\n'.join(metadata))
            (capture/'quic-session.keys').write_text('\n'.join(keys))
            with patch.object(decoder,'ROOT',root):
                full=decoder.decode(capture)
                server=[json.loads(s) for s in (capture/'quic-decrypted.jsonl').read_text().splitlines() if not json.loads(s)['from_client']]
                scoped=decoder.decode(capture,server_only=True)
            selected=[json.loads(s) for s in (capture/'quic-decrypted.jsonl').read_text().splitlines()]
            self.assertEqual(full['authenticated_application_packets'],2)
            self.assertEqual(scoped['authenticated_application_packets'],1)
            self.assertEqual(scoped['application_packet_scope'],'server_only')
            self.assertEqual(scoped['failed_application_packets'],0)
            self.assertEqual(selected,server)
            self.assertEqual((capture/'packets.hex').read_text(),'\n'.join(packets))

if __name__=='__main__':unittest.main()
