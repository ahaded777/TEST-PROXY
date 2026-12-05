import sys
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import game_skin_relay as relay


class PlanReloadTests(unittest.TestCase):
    def test_new_appearance_keeps_live_connection_counter_and_crypto(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);capture=root/'diagnostics/game-udp/session';capture.mkdir(parents=True)
            keyfile=capture/'quic-session.keys'
            keyfile.write_text('SERVER_TRAFFIC_SECRET_0 '+'aa'*32+' '+'11'*48+'\n')
            planpath=root/'diagnostics/game-skin-plan.json'
            plan={'enabled':True,'client_random':'aa'*32,'keys_file':str(keyfile),
                  'payload_hex':'ea00','added_accessories':[],'peer':['127.0.0.1',1234],
                  'expected_packet_numbers':{'False':100}}
            planpath.write_text(json.dumps(plan))
            with patch.object(relay,'ROOT',root):
                instance=relay.GameSkinRelay();self.assertTrue(instance.load())
                pair=instance.contexts[False];instance.expected[False]=80000;instance.synced=True
                plan['payload_hex']='ea0100';planpath.write_text(json.dumps(plan));instance.mtime=None
                self.assertTrue(instance.load())
                self.assertIs(instance.contexts[False],pair)
                self.assertEqual(instance.expected[False],80000)
                self.assertTrue(instance.synced)
                plan['peer']=['127.0.0.2',1234]
                planpath.write_text(json.dumps(plan));instance.mtime=None;instance.load()
                self.assertIsNot(instance.contexts[False],pair)
                self.assertEqual(instance.expected[False],100)

    def test_send_timing_is_distinct_from_visible_frame_measurement(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'diagnostics').mkdir()
            with patch.object(relay,'ROOT',root),patch.object(relay.time,'monotonic',return_value=10):
                instance=relay.GameSkinRelay();instance.plan={'preparation_armed_monotonic':8.5}
                instance.status('sending',sent_batches=1)
                result=json.loads((root/'diagnostics/game-skin-status.json').read_text())
                self.assertEqual(result['seconds_since_plan_armed'],1.5)
                self.assertFalse(result['first_visible_frame_measured'])

    def test_transient_read_failure_is_retried_with_unchanged_mtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);capture=root/'diagnostics/game-udp/session';capture.mkdir(parents=True)
            keyfile=capture/'quic-session.keys'
            # Public synthetic test key, unrelated to any captured session.
            keyfile.write_text('SERVER_TRAFFIC_SECRET_0 '+'aa'*32+' '+'11'*48+'\n')
            planpath=root/'diagnostics/game-skin-plan.json'
            planpath.write_text(json.dumps({'enabled':True,'client_random':'aa'*32,
                'keys_file':str(keyfile),'payload_hex':'c300','added_accessories':[],
                'expected_packet_numbers':{'False':1}}))
            original=Path.read_text;failed=[False]
            def read(path,*args,**kwargs):
                if path==planpath and not failed[0]:
                    failed[0]=True;raise PermissionError('Synthetic sharing violation')
                return original(path,*args,**kwargs)
            with patch.object(relay,'ROOT',root),patch.object(Path,'read_text',read):
                instance=relay.GameSkinRelay()
                with self.assertRaises(PermissionError):instance.load()
                self.assertIsNone(instance.mtime)
                self.assertTrue(instance.load())
                self.assertEqual(instance.mtime,planpath.stat().st_mtime_ns)


if __name__=='__main__':unittest.main()
