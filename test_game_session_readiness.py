"""Synthetic macOS game-session capture through authenticated relay loading."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from unittest.mock import Mock

from aioquic.quic.crypto import CryptoPair
from aioquic.quic.packet import QuicFrameType,QuicPacketType
from aioquic.quic.packet_builder import QuicPacketBuilder
from aioquic.tls import CipherSuite,ClientHello,push_client_hello
from aioquic.buffer import Buffer

import auto_game_skins
import decode_game_quic as decoder
import game_skin_relay
import prepare_game_skin_test as preparation
from udp_capture import GameCapture,dominant_peer

RANDOM='ab'*32
SECRET=b's'*48


def initial(client,hello=None,offset=0,number=0):
    crypto=CryptoPair();crypto.setup_initial(cid=b'd'*8,is_client=client,version=1)
    builder=QuicPacketBuilder(host_cid=(b's' if client else b'd')*8,
        peer_cid=(b'd' if client else b's')*8,version=1,is_client=client,
        max_datagram_size=1200,packet_number=number)
    builder.start_packet(QuicPacketType.INITIAL,crypto)
    if hello is None:builder.start_frame(QuicFrameType.PING)
    else:
        frame=builder.start_frame(QuicFrameType.CRYPTO,capacity=len(hello)+20)
        frame.push_uint_var(offset);frame.push_uint_var(len(hello));frame.push_bytes(hello)
    return builder.flush()[0][0]


def capture_session(root,secret=SECRET,fragments=False):
    capture=GameCapture(root/'diagnostics/game-udp')
    flow=SimpleNamespace(client_conn=SimpleNamespace(id='direct-test'),
        server_conn=SimpleNamespace(address=('127.0.0.1',53640)))
    hello=b'\x01'+(34).to_bytes(3,'big')+b'\x03\x03'+bytes.fromhex(RANDOM)
    chunks=[initial(True,hello)] if not fragments else [
        initial(True,hello[16:],16,1),initial(True,hello[:26],0,0)]
    packets=[(True,p) for p in chunks]+[(False,initial(False))]
    sender=CryptoPair();sender.send.setup(cipher_suite=CipherSuite.AES_256_GCM_SHA384,secret=secret,version=1)
    packets.append((False,sender.send.encrypt_packet(b'\x43'+b's'*8+bytes(4),b'\x01'+bytes(40),0)))
    for client,content in packets:
        capture.record(flow,SimpleNamespace(content=content,from_client=client,timestamp=1))
    return capture.sessions['direct-test'].root


class GameReadinessTests(unittest.TestCase):
    def test_game_alpn_is_recognized_without_claiming_replication_or_keys(self):
        buffer=Buffer(capacity=2048)
        push_client_hello(buffer,ClientHello(random=bytes.fromhex(RANDOM),legacy_session_id=b'',
            cipher_suites=[CipherSuite.AES_128_GCM_SHA256],legacy_compression_methods=[0],
            alpn_protocols=['rbx-rtcio'],server_name='127.0.0.1',key_share=[],
            supported_versions=[0x0304],signature_algorithms=[],supported_groups=[]))
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            recorder=GameCapture(root/'diagnostics/game-udp')
            flow=SimpleNamespace(client_conn=SimpleNamespace(id='game'),
                server_conn=SimpleNamespace(address=('127.0.0.1',53640)))
            recorder.record(flow,SimpleNamespace(content=initial(True,buffer.data),from_client=True,timestamp=1),process_id=123)
            capture=recorder.sessions['game'].root
            with patch.object(decoder,'ROOT',root):report=decoder.decode(capture,server_only=True)
            self.assertEqual(report['application_protocol_kind'],'roblox_rtcio')
            self.assertTrue(report['client_hello_reassembled'])
            self.assertEqual(report['matching_keylog_labels'],[])
            self.assertEqual(report['authenticated_application_packets'],0)
            marker=json.loads((capture/'game-session-marker.json').read_text())
            self.assertFalse(marker['game_session'])
            self.assertFalse(marker['replication_verified'])
            self.assertEqual(marker['player_pid'],123)
            metadata=json.loads((capture/'metadata.jsonl').read_text().splitlines()[0])
            self.assertEqual(metadata['player_pid'],123)

    def test_http3_handshake_is_classified_without_claiming_game_replication(self):
        buffer=Buffer(capacity=2048)
        push_client_hello(buffer,ClientHello(random=bytes.fromhex(RANDOM),legacy_session_id=b'',
            cipher_suites=[CipherSuite.AES_128_GCM_SHA256],legacy_compression_methods=[0],
            alpn_protocols=['h3','h3-29'],server_name='fts.rbxcdn.com',key_share=[],
            supported_versions=[0x0304],signature_algorithms=[],supported_groups=[]))
        report=decoder.hello_metadata(buffer.data)
        self.assertEqual(report['application_protocol_kind'],'http3')
        self.assertEqual(report['server_name'],'fts.rbxcdn.com')
        self.assertEqual(decoder.hello_metadata(b'')['application_protocol_kind'],'unclassified_quic')

    def test_http3_candidate_does_not_trigger_key_probe_or_build(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);capture=root/'capture';capture.mkdir()
            for name in ('packets.hex','metadata.jsonl'):(capture/name).write_text('')
            with patch.object(preparation,'ROOT',root), \
                 patch.object(preparation,'decode_transport',return_value={'application_protocol_kind':'http3'}), \
                 patch.object(preparation,'probe') as probe,patch.object(preparation,'build') as build:
                with self.assertRaisesRegex(preparation.UnsupportedSession,'HTTP/3'):
                    preparation.prepare(123,arm=False,expected_capture=capture)
                probe.assert_not_called();build.assert_not_called()

    def test_watcher_does_not_discard_other_candidates_when_one_is_http3(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);base=root/'diagnostics/game-udp'
            markers=[]
            for name in ('a','b'):
                path=base/name/'game-session-marker.json';path.parent.mkdir(parents=True)
                path.write_text('{}');markers.append(path)
            player=Mock();player.create_time.return_value=100;player.status.return_value='running'
            player.is_running.side_effect=[True,True,False]
            with patch.object(auto_game_skins,'ROOT',root), \
                 patch.object(auto_game_skins.psutil,'Process',return_value=player), \
                 patch.object(auto_game_skins.time,'sleep'), \
                 patch.object(auto_game_skins,'prepare',side_effect=[
                    preparation.UnsupportedSession('HTTP/3'),{'armed':False}]) as prepare:
                auto_game_skins.watch(123)
                self.assertEqual(prepare.call_count,2)
                self.assertEqual([c.kwargs['expected_capture'] for c in prepare.call_args_list],
                    [p.parent for p in markers])
            first=json.loads((markers[0].parent/'auto-skin-result.json').read_text())
            self.assertEqual(first['reason'],'unsupported_application_protocol')
            self.assertFalse(first['armed'])

    def test_large_unrelated_quic_session_does_not_supersede_verified_game(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);base=root/'diagnostics/game-udp'
            for name in ('a','b'):
                p=base/name;p.mkdir(parents=True);(p/'game-session-marker.json').write_text('{}')
                (p/'packets.hex').write_text('x'*40000 if name=='b' else '')
                (p/'metadata.jsonl').write_text('')
            capture=base/'a';newer=base/'b'/'replication-report.json'
            transport={'client_hello_reassembled':True,'matching_keylog_labels':['SERVER_TRAFFIC_SECRET_0'],
                'authenticated_application_packets':1}
            with patch.object(preparation,'ROOT',root), \
                 patch.object(preparation,'decode_transport',return_value=transport), \
                 patch.object(preparation,'extract'), \
                 patch.object(preparation,'decode_instances',return_value={'own_character_reference':'p:0x123'}), \
                 patch.object(preparation,'build',return_value={'prepared_plan':{'enabled':False},'added_accessories':[]}):
                self.assertFalse(preparation.prepare(123,arm=False,expected_capture=capture)['armed'])
                newer.write_text(json.dumps({'own_character_reference':'p:0x456'}))
                with self.assertRaises(preparation.SupersededSession):
                    preparation.prepare(123,arm=False,expected_capture=capture)

    def test_older_game_retries_when_keys_arrive_after_newer_http3_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);base=root/'diagnostics/game-udp'
            markers=[]
            for name in ('a-game','b-http3'):
                marker=base/name/'game-session-marker.json';marker.parent.mkdir(parents=True)
                marker.write_text('{}');markers.append(marker)
            player=Mock();player.create_time.return_value=100;player.status.return_value='running'
            player.is_running.side_effect=[True,True,True,False]
            with patch.object(auto_game_skins,'ROOT',root), \
                 patch.object(auto_game_skins.psutil,'Process',return_value=player), \
                 patch.object(auto_game_skins.time,'sleep'), \
                 patch.object(auto_game_skins.time,'monotonic',side_effect=iter(range(0,100,3))), \
                 patch.object(auto_game_skins,'retry_snapshot',side_effect=[('no keys',),('new keys',)]), \
                 patch.object(auto_game_skins,'prepare',side_effect=[
                    RuntimeError('Waiting for game keys'),preparation.UnsupportedSession('HTTP/3'),
                    {'armed':False}]) as prepare:
                auto_game_skins.watch(123)
            self.assertEqual([c.kwargs['expected_capture'] for c in prepare.call_args_list],
                [markers[0].parent,markers[1].parent,markers[0].parent])

    def test_direct_capture_keys_flow_from_normal_log_to_relay_without_client_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);capture=capture_session(root)
            global_log=root/'diagnostics/roblox-tls.keys'
            global_log.write_text('# normal local log\nSERVER_TRAFFIC_SECRET_0 '+RANDOM+' '+SECRET.hex()+'\n')
            with patch.object(decoder,'ROOT',root):report=decoder.decode(capture,server_only=True)
            self.assertTrue(report['client_hello_reassembled'])
            self.assertEqual(report['authenticated_application_packets'],1)
            self.assertEqual(report['authenticated_keylog_labels'],['SERVER_TRAFFIC_SECRET_0'])
            keyfile=capture/'quic-session.keys'
            self.assertTrue(keyfile.is_file())
            if os.name!='nt':self.assertEqual(keyfile.stat().st_mode&0o777,0o600)
            # Subsequent preparation no longer reparses an unrelated global log.
            global_log.unlink()
            with patch.object(decoder,'ROOT',root):replayed=decoder.decode(capture,server_only=True)
            self.assertEqual(replayed['keylog_source'],'session_file')
            self.assertEqual(replayed['authenticated_application_packets'],1)
            metadata=[json.loads(s) for s in (capture/'metadata.jsonl').read_text().splitlines()]
            self.assertTrue(all(s['synthetic_wrapper'] for s in metadata))
            peer=dominant_peer(metadata)
            plan={'enabled':True,'client_random':RANDOM,'keys_file':str(keyfile),
                'payload_hex':'c300','added_accessories':[],'expected_packet_numbers':{'False':1},
                'server_cid_length':report['connection_id_lengths']['False'],'peer':peer}
            (root/'diagnostics/game-skin-plan.json').write_text(json.dumps(plan))
            with patch.object(game_skin_relay,'ROOT',root):
                self.assertTrue(game_skin_relay.GameSkinRelay().load())

    def test_incorrect_logged_key_is_not_exported_as_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);capture=capture_session(root,secret=b'x'*48)
            (root/'diagnostics/roblox-tls.keys').write_text('SERVER_TRAFFIC_SECRET_0 '+RANDOM+' '+SECRET.hex()+'\n')
            with patch.object(decoder,'ROOT',root):report=decoder.decode(capture,server_only=True)
            self.assertEqual(report['authenticated_application_packets'],0)
            self.assertEqual(report['authenticated_keylog_labels'],[])
            self.assertFalse((capture/'quic-session.keys').exists())

    def test_out_of_order_overlapping_client_hello_fragments_are_reassembled(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);capture=capture_session(root,fragments=True)
            (root/'diagnostics/roblox-tls.keys').write_text('SERVER_TRAFFIC_SECRET_0 '+RANDOM+' '+SECRET.hex()+'\n')
            with patch.object(decoder,'ROOT',root):report=decoder.decode(capture,server_only=True)
            self.assertTrue(report['client_hello_reassembled'])
            self.assertEqual(report['authenticated_application_packets'],1)

    def test_corrupt_partial_and_unrelated_log_lines_are_ignored(self):
        good='SERVER_TRAFFIC_SECRET_0 '+RANDOM+' '+SECRET.hex()
        text='\0\0SERVER_TRAFFIC_SECRET_0 invalid ff\n'+good+'\n'+good[:-5]+'\n'
        self.assertEqual(list(decoder.keylog_entries(text)),[('SERVER_TRAFFIC_SECRET_0',RANDOM,SECRET)])

    def test_failed_session_retries_only_after_new_evidence_and_backoff(self):
        previous=(10,('old packets','old log'))
        self.assertFalse(auto_game_skins.retry_ready(previous,previous[1],11))
        self.assertFalse(auto_game_skins.retry_ready(previous,('old packets','new log'),9))
        self.assertTrue(auto_game_skins.retry_ready(previous,('old packets','new log'),11))

    def test_receive_only_preparation_accepts_authenticated_server_key(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);capture=root/'capture';capture.mkdir()
            for name in ('packets.hex','metadata.jsonl'):(capture/name).write_text('')
            transport={'client_hello_reassembled':True,'matching_keylog_labels':['SERVER_TRAFFIC_SECRET_0'],
                'authenticated_application_packets':1}
            with patch.object(preparation,'ROOT',root), \
                 patch.object(preparation,'decode_transport',return_value=transport), \
                 patch.object(preparation,'extract'), \
                 patch.object(preparation,'decode_instances',return_value={'own_character_reference':'p:0x123'}), \
                 patch.object(preparation,'build',return_value={'prepared_plan':{'enabled':False},'added_accessories':[]}), \
                 patch.object(preparation,'probe') as probe:
                result=preparation.prepare(123,arm=False,expected_capture=capture)
                self.assertFalse(result['armed']);probe.assert_not_called()
                self.assertIn('session_keys_available',result['readiness_timeline_seconds'])

    def test_watcher_adopts_replacement_roblox_player_pid_and_passes_new_pid(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);base=root/'diagnostics/game-udp'
            marker=base/'sess-1/game-session-marker.json';marker.parent.mkdir(parents=True)
            marker.write_text('{}')
            exe=r'C:\Roblox\RobloxPlayerBeta.exe'
            old_player=Mock(pid=101);old_player.create_time.return_value=100.0;old_player.status.return_value='running'
            old_player.exe.return_value=exe
            old_player.is_running.side_effect=[False]
            tray_player=Mock(pid=303,info={'pid':303,'exe':exe,'create_time':105.0,'status':'running','cmdline':[exe,'--launch-to-tray']})
            new_player=Mock(pid=202,info={'pid':202,'exe':exe,'create_time':102.0,'status':'running','cmdline':[exe,'--app']})
            new_player.create_time.return_value=102.0;new_player.status.return_value='running'
            new_player.is_running.side_effect=[True,False]
            with patch.object(auto_game_skins,'ROOT',root), \
                 patch.object(auto_game_skins.psutil,'Process',return_value=old_player), \
                 patch.object(auto_game_skins.psutil,'process_iter',side_effect=[[tray_player,new_player],[]]), \
                 patch.object(auto_game_skins.time,'sleep'), \
                 patch.object(auto_game_skins,'prepare',return_value={'armed':False}) as prepare:
                auto_game_skins.watch(101,handoff_grace=0.0)
            prepare.assert_called_once()
            self.assertEqual(prepare.call_args.args[0],202)


if __name__=='__main__':unittest.main()
