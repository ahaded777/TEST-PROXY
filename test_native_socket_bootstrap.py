"""Initial R6 plans must not depend on a previously enabled repair plan."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from live_accessory_mounts import capture_socket_snapshot, merge_native_parts, scan_chunks, Unavailable
import prepare_game_skin_test as preparation


class NativeSocketBootstrapTests(unittest.TestCase):
    def test_bounded_scan_resumes_past_the_same_small_regions_and_wraps(self):
        regions=[(1048576,10),(3*1048576,20)]
        first=scan_chunks(regions)
        self.assertEqual(len(first),4)
        self.assertEqual(scan_chunks(regions,first[1])[0],first[2])
        self.assertEqual(scan_chunks(regions,first[-1]),first)
        # Even if an earlier mapping disappears, the cursor still advances.
        self.assertEqual(scan_chunks(regions[1:],first[0])[0],first[1])

    def snap(self):
        return {'character_id':10, 'parts':{'Head':12,'Torso':13},
                'part_classes':{'Head':'MeshPart','Torso':'Part'}, 'part_sockets':{}}

    def test_missing_head_and_torso_recover_actual_classes_and_ids(self):
        rows=[{'reference':'p:0x0000000A','class':'Model','properties':[]}]
        merged=merge_native_parts(rows,'p:0x0000000A',self.snap())
        self.assertEqual([(r['instance_id'],r['class']) for r in merged[1:]],[(12,'MeshPart'),(13,'Part')])
        self.assertEqual(len(rows),1)
        self.assertEqual(merge_native_parts(merged,'p:0x0000000A',self.snap()),merged)

    def test_generation_and_existing_wire_part_disagreement_are_rejected(self):
        with self.assertRaises(Unavailable):merge_native_parts([],'p:0x0000000B',self.snap())
        for key,value in [('reference','p:0x00000063'),('class','Part'),('parent','p:0x00000063')]:
            row={'reference':'p:0x0000000C','parent':'p:0x0000000A','class':'MeshPart','name':"'Head'"}
            row[key]=value
            with self.subTest(key=key),self.assertRaises(Unavailable):
                merge_native_parts([row],'p:0x0000000A',self.snap())

    def test_bootstrap_uses_capture_anchors_without_any_plan_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cap=root/'game-udp/current';cap.mkdir(parents=True)
            (cap/'game-session-marker.json').write_text(json.dumps({'player_pid':123,'replication_verified':True}))
            (cap/'instances-candidates.json').write_text(json.dumps([
                {'class':'Workspace','instance_id':1},{'class':'Players','instance_id':2}]))
            (cap/'replication-report.json').write_text(json.dumps({'own_player_reference':'p:0x00000003','own_character_reference':'p:0x0000000A'}))
            (root/'local-inventory.json').write_text(json.dumps({'activeUserId':456}))
            reader=Mock();reader.snapshot.return_value=self.snap()
            with patch('live_accessory_mounts.NativeReader',return_value=reader):
                self.assertEqual(capture_socket_snapshot(123,cap,root),self.snap())
                reader.snapshot.assert_called_once_with(456,{'Workspace':1,'Players':2,'Player':3},set())
                reader.close.assert_called_once()
                with self.assertRaises(Unavailable):capture_socket_snapshot(789,cap,root)
                reader.snapshot.return_value={**self.snap(),'character_id':11}
                with self.assertRaises(Unavailable):capture_socket_snapshot(123,cap,root)

    def test_first_build_missing_socket_retries_with_current_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cap=root/'capture';cap.mkdir()
            for name in ('packets.hex','metadata.jsonl'):(cap/name).write_text('')
            result={'prepared_plan':{'enabled':False},'added_accessories':[{'asset_id':1}]}
            transport={'client_hello_reassembled':True,'matching_keylog_labels':['SERVER_TRAFFIC_SECRET_0'],'authenticated_application_packets':1}
            with patch.object(preparation,'ROOT',root),patch.object(preparation,'decode_transport',return_value=transport), \
                 patch.object(preparation,'extract'),patch.object(preparation,'decode_instances',return_value={'own_character_reference':'p:0x0000000A'}), \
                 patch.object(preparation,'build',side_effect=[ValueError('Character attachment missing: HatAttachment'),result]) as build, \
                 patch('live_accessory_mounts.capture_socket_snapshot',return_value=self.snap()) as bootstrap,patch.object(preparation,'publish'):
                self.assertTrue(preparation.prepare(123,arm=True,expected_capture=cap)['armed'])
                bootstrap.assert_called_once_with(123,cap,root/'diagnostics')
                self.assertEqual(build.call_args.kwargs['live_socket_snapshot'],self.snap())


if __name__=='__main__':unittest.main()
