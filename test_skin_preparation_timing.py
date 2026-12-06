import sys
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import prepare_game_skin_test as preparation
from probe_quic_secrets import probe


class PreparationTimingTests(unittest.TestCase):
    def run_preparation(self,new_packets,emotes_only=False,locked=False):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);capture=root/'capture';capture.mkdir()
            (root/'diagnostics').mkdir()
            (root/'diagnostics/game-skin-plan.json').write_text('{"enabled":false}')
            for name in ('packets.hex','metadata.jsonl'):(capture/name).write_text('')
            clock=[0.0];sleeps=[]
            original_replace=os.replace;lock_hits=[0]
            def replace(source,target):
                if locked and Path(target)==root/'diagnostics/game-skin-plan.json' and not lock_hits[0]:
                    lock_hits[0]+=1;raise PermissionError('Synthetic transient sharing violation')
                return original_replace(source,target)
            def sleep(seconds):
                sleeps.append(seconds);clock[0]+=seconds
                if new_packets:
                    path=capture/'packets.hex'
                    timestamp=path.stat().st_mtime_ns+1000000
                    os.utime(path,ns=(timestamp,timestamp))
            transport={'client_hello_reassembled':True,'matching_keylog_labels':[
                'CLIENT_TRAFFIC_SECRET_0','SERVER_TRAFFIC_SECRET_0'],
                'authenticated_application_packets':1}
            with patch.object(preparation,'ROOT',root), \
                 patch.object(preparation.time,'monotonic',side_effect=lambda:clock[0]), \
                 patch.object(preparation.time,'sleep',side_effect=sleep), \
                 patch('atomic_game_plan.os.replace',side_effect=replace), \
                 patch.object(preparation,'decode_transport',return_value=transport) as decode, \
                 patch.object(preparation,'extract'), \
                 patch.object(preparation,'decode_instances',side_effect=[
                     {'own_character_reference':None},{'own_character_reference':'p:0x123'}]), \
                 patch.object(preparation,'build',return_value={'prepared_plan':{'enabled':False},'added_accessories':[] if emotes_only else [{}],
                                                               'emote_update_count':2 if emotes_only else 0}) as builder, \
                 patch.object(preparation,'probe') as verify:
                result=preparation.prepare(123,arm=True,timeout=3,expected_capture=capture)
            self.assertTrue(result['armed'])
            self.assertTrue(json.loads((root/'diagnostics/game-skin-plan.json').read_text())['enabled'])
            self.assertEqual(decode.call_count,2)
            builder.assert_called_once_with(capture.resolve(),defer_missing_models=True,write_output=False,return_plan=True)
            self.assertTrue(all(call.kwargs.get('server_only') is True for call in decode.call_args_list))
            timeline=result['readiness_timeline_seconds']
            self.assertLessEqual(timeline['handshake_available'],timeline['own_character_identified'])
            self.assertLessEqual(timeline['own_character_identified'],timeline['appearance_plan_built'])
            self.assertFalse(result['first_visible_frame_measured'])
            self.assertTrue(any('own character' in entry['reason'] for entry in result['wait_history']))
            plan=json.loads((root/'diagnostics/game-skin-plan.json').read_text())
            self.assertGreaterEqual(plan['preparation_armed_monotonic'],plan['preparation_started_monotonic'])
            verify.assert_not_called()
            self.assertTrue(all(s<=0.1 for s in sleeps))
            return result

    def test_new_character_packets_trigger_prompt_retry(self):
        result=self.run_preparation(new_packets=True)
        self.assertLess(result['preparation_seconds'],0.2)

    def test_unchanged_capture_does_not_busy_decode(self):
        result=self.run_preparation(new_packets=False)
        self.assertGreaterEqual(result['preparation_seconds'],1)
        self.assertLess(result['preparation_seconds'],1.2)

    def test_emotes_only_plan_is_armed_without_accessories(self):
        self.assertTrue(self.run_preparation(new_packets=True,emotes_only=True)['armed'])

    def test_transient_plan_lock_does_not_repeat_decoding_or_building(self):
        result=self.run_preparation(new_packets=True,locked=True)
        self.assertEqual(result['plan_publication']['attempts'],2)
        self.assertFalse(any('PermissionError' in row['reason'] for row in result['wait_history']))

    def test_no_memory_scan_before_both_directions_have_samples(self):
        with tempfile.TemporaryDirectory() as directory:
            capture=Path(directory)
            (capture/'quic-session.json').write_text(json.dumps({'client_random':'00'*32}))
            (capture/'packets.hex').write_text('010000044001\n')
            (capture/'metadata.jsonl').write_text(json.dumps({
                'peer':['127.0.0.1',1234],'from_client':True})+'\n')
            with patch('probe_quic_secrets.ctypes.WinDLL',create=True) as library:
                with self.assertRaisesRegex(ValueError,'both directions'):
                    probe(123,capture_dir=capture)
                library.assert_not_called()

    def test_waiting_for_native_character_does_not_redecode_the_whole_scene(self):
        from live_accessory_mounts import Unavailable
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cap=root/'capture';cap.mkdir()
            for name in ('packets.hex','metadata.jsonl'):(cap/name).write_text('')
            clock=[0.0]
            def sleep(seconds):
                clock[0]+=seconds
                path=cap/'packets.hex';stamp=path.stat().st_mtime_ns+1000000;os.utime(path,ns=(stamp,stamp))
            transport={'client_hello_reassembled':True,'matching_keylog_labels':['SERVER_TRAFFIC_SECRET_0'],'authenticated_application_packets':1}
            replication={'own_character_reference':'p:0x123','own_character_classes':{'Part':3}}
            with patch.object(preparation,'ROOT',root),patch.object(preparation.sys,'platform','win32'), \
                 patch.object(preparation.time,'monotonic',side_effect=lambda:clock[0]),patch.object(preparation.time,'sleep',side_effect=sleep), \
                 patch.object(preparation,'decode_transport',return_value=transport) as decode, \
                 patch.object(preparation,'extract') as extract,patch.object(preparation,'decode_instances',return_value=replication) as scene, \
                 patch('live_accessory_mounts.capture_socket_snapshot',side_effect=Unavailable('No active character')) as native, \
                 patch.object(preparation,'build') as build:
                with self.assertRaises(RuntimeError):
                    preparation.prepare(123,arm=True,timeout=2.5,expected_capture=cap,live_body_mode='r15-0749')
            decode.assert_called_once();extract.assert_called_once();scene.assert_called_once();build.assert_not_called()
            self.assertGreater(native.call_count,1)


if __name__=='__main__':unittest.main()
