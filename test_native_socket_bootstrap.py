"""Initial R6 plans must not depend on a previously enabled repair plan."""
import json
import tempfile
import unittest
import threading
import ctypes
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import Mock, patch

from live_accessory_mounts import (capture_socket_snapshot, merge_native_parts, scan_chunks,
                                  current_character_rows,compile_details,detail_records,Unavailable,NativeReader,
                                  newer_verified_capture,SCAN_BYTES_PER_PASS,executable_digest)
import prepare_game_skin_test as preparation


class NativeSocketBootstrapTests(unittest.TestCase):
    def test_native_repair_keeps_only_the_scene_id_bound(self):
        from live_accessory_mounts import compact_capture_rows
        with tempfile.TemporaryDirectory() as directory:
            cap=Path(directory)
            self.assertEqual(compact_capture_rows(cap,{'maximum_instance_id':9000000}),[{'instance_id':9000000}])
            (cap/'instances-candidates.json').write_text(json.dumps([
                {'instance_id':1,'class':'Workspace'},{'instance_id':2,'class':'Players'},
                {'instance_id':9000050,'class':'Part','properties':[{'name':'Name','value':'World geometry'}]}]))
            # Older reports and invalid bounds still derive the exact maximum.
            for maximum in (None,True,'9000000',0):
                self.assertEqual(compact_capture_rows(cap,{'maximum_instance_id':maximum}),[{'instance_id':9000050}])

    def test_discovery_keeps_a_loading_world_but_snapshot_still_requires_anchors(self):
        import struct
        from live_accessory_mounts import DATAMODEL_INSTANCE_VTABLE_RVA
        reader=object.__new__(NativeReader);reader.base=100000;reader.handle=1
        reader.worlds=[];reader.scan_after=None;reader.next_scan=0;reader.cache_path=None
        def query(handle,cursor,buffer,length):
            if cursor!=65536:return 0
            m=buffer._obj;m.base=65536;m.size=1048576;m.state=0x1000;m.type=0x20000;m.protect=4
            return ctypes.sizeof(m)
        reader.kernel=SimpleNamespace(VirtualQueryEx=query)
        pattern=struct.pack('<Q',reader.base+DATAMODEL_INSTANCE_VTABLE_RVA)
        reader.read=lambda address,size:bytes(40)+pattern+bytes(size-48)
        reader.kind=lambda address:'.?AVDataModel@RBX@@' if address==65576 else None
        reader.children=Mock(side_effect=AssertionError('Discovery must not require services to have loaded'))
        with patch('live_accessory_mounts.time.monotonic',return_value=0):reader.discover_worlds()
        self.assertEqual(reader.worlds,[65576]);reader.children.assert_not_called()
        reader.ptr=lambda address:reader.base+DATAMODEL_INSTANCE_VTABLE_RVA if address==65576 else 0
        reader.children=lambda address,*args:[]
        def guid(*args):raise Unavailable('Not an authenticated service')
        reader.guid=guid
        with self.assertRaises(Unavailable):reader.snapshot(123,{'Workspace':1,'Players':2,'Player':3},set())

    def test_discovery_is_byte_bounded_and_resumes_after_cooldown(self):
        reader=object.__new__(NativeReader);reader.base=100000;reader.handle=1
        reader.worlds=[];reader.scan_after=None;reader.next_scan=0;reader.cache_path=None
        def query(handle,cursor,buffer,length):
            if cursor!=65536:return 0
            m=buffer._obj;m.base=65536;m.size=SCAN_BYTES_PER_PASS*2;m.state=0x1000;m.type=0x20000;m.protect=4
            return ctypes.sizeof(m)
        reader.kernel=SimpleNamespace(VirtualQueryEx=query);reads=[];clock=[0.]
        def read(address,size):reads.append((address,size));return bytes(size)
        reader.read=read
        with patch('live_accessory_mounts.time.monotonic',side_effect=lambda:clock[0]):
            reader.discover_worlds();count=len(reads);cursor=reader.scan_after
            self.assertEqual(sum(size for _,size in reads),SCAN_BYTES_PER_PASS)
            reader.discover_worlds();self.assertEqual(len(reads),count)
            clock[0]=3;reader.discover_worlds()
        self.assertNotEqual(reader.scan_after,cursor)
        self.assertEqual(sum(size for _,size in reads[count:]),SCAN_BYTES_PER_PASS)

    def test_executable_digest_cache_rechecks_a_changed_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'build.bin';path.write_bytes(b'first');stat=path.stat()
            original=Path.read_bytes
            with patch.object(Path,'read_bytes',autospec=True,side_effect=original) as read:
                one=executable_digest(str(path),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
                self.assertEqual(executable_digest(str(path),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns),one)
                read.assert_called_once()
                path.write_bytes(b'second build');stat=path.stat()
                self.assertNotEqual(executable_digest(str(path),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns),one)
                self.assertEqual(read.call_count,2)

    def test_new_game_retires_old_native_scans_but_http3_does_not(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);old=root/'game-udp/01';old.mkdir(parents=True)
            for name,verified,pid in [('02',True,123),('03',False,123),('04',True,456)]:
                folder=root/'game-udp'/name;folder.mkdir()
                (folder/'game-session-marker.json').write_text(json.dumps({'replication_verified':verified,'player_pid':pid}))
                (folder/'replication-report.json').write_text(json.dumps({'own_player_reference':'p:0x1','own_character_reference':'p:0x2'}))
            self.assertEqual(newer_verified_capture(root,old,123),root/'game-udp/02')
            self.assertIsNone(newer_verified_capture(root,root/'game-udp/02',123))
    def test_new_player_does_not_inherit_a_previous_verified_status(self):
        from live_accessory_mounts import monitor
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);path=root/'live-accessory-status.json'
            path.write_text(json.dumps({'phase':'verified_limb_welds','player_pid':456}))
            stopped=Mock();stopped.is_set.return_value=False;stopped.wait.return_value=True
            monitor(123,stopped,root)
            self.assertEqual(json.loads(path.read_text())['phase'],'waiting_for_verified_capture')
            self.assertEqual(json.loads(path.read_text())['player_pid'],123)

    def test_monitor_uses_the_watchers_isolated_diagnostic_directory(self):
        from live_accessory_mounts import start_monitor
        with tempfile.TemporaryDirectory() as directory,patch('live_accessory_mounts.threading.Thread') as thread:
            _,worker=start_monitor(123,Path(directory))
            self.assertEqual(thread.call_args.kwargs['args'][2],Path(directory))
            worker.start.assert_called_once()

    def test_respawn_view_contains_only_current_character_references(self):
        snap=self.snap();snap.update(character_id=20,parts={'Head':22,'Torso':23},
                                    appearance={'Shirt':[24]},accessories={25:{'name':'Old hat'}})
        rows=current_character_rows(snap)
        self.assertEqual({r['instance_id'] for r in rows},{20,22,23,24,25})
        self.assertTrue(all(r.get('parent')=='p:0x00000014' for r in rows[1:]))

    def test_r6_blocky_default_clears_server_mesh_and_counts_selected_asset(self):
        from test_0749_replication_and_relay import Synthetic0749BodyTests
        snap=self.snap();snap.update(observed_ids={55},appearance={'CharacterMesh':[55]})
        avatar={'assets':[{'id':27,'assetType':{'id':27}}]}
        with patch('body_assets.describe',return_value={'slot':'Torso','character_mesh':None}):
            details=compile_details(avatar,Path('.'),snap)
        groups,meta,_=detail_records({},snap,avatar,Synthetic0749BodyTests._schema(),details,100)
        self.assertEqual(details['unsupported'],[])
        self.assertEqual(groups,[b'\x64\x01\x37\0\0\0'])
        self.assertEqual(meta['items'],[{'asset_id':27,'kind':'BlockyR6Default','part_name':'Torso'}])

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
                observed=capture_socket_snapshot(123,cap,root)
                self.assertEqual({k:observed[k] for k in self.snap()},self.snap())
                reader.snapshot.assert_called_once_with(456,{'Workspace':1,'Players':2,'Player':3},set())
                reader.close.assert_called_once()
                with self.assertRaises(Unavailable):capture_socket_snapshot(789,cap,root)
                reader.snapshot.return_value={**self.snap(),'character_id':11}
                current=capture_socket_snapshot(123,cap,root)
                self.assertEqual(current['character_id'],11)
                self.assertEqual(current['capture_character_reference'],'p:0x0000000A')
                self.assertTrue(current['scope_verified'])

    def test_retries_cache_only_service_anchors_and_recheck_a_changed_capture(self):
        from live_accessory_mounts import captured_service_anchors
        with tempfile.TemporaryDirectory() as directory:
            graph=Path(directory)/'instances-candidates.json'
            graph.write_text(json.dumps([{'class':'Workspace','instance_id':1},{'class':'Players','instance_id':2}]))
            def anchors():
                stat=graph.stat()
                return captured_service_anchors(str(graph),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
            original=Path.read_text
            with patch.object(Path,'read_text',autospec=True,side_effect=original) as read:
                self.assertEqual(anchors(),(1,2));self.assertEqual(anchors(),(1,2))
                read.assert_called_once()
                graph.write_text(json.dumps([{'class':'Workspace','instance_id':1},{'class':'Players','instance_id':2},
                                            {'class':'Workspace','instance_id':3}]))
                with self.assertRaises(Unavailable):anchors()
                self.assertEqual(read.call_count,2)

    def test_new_report_avoids_loading_the_whole_scene_and_rejects_ambiguous_anchors(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cap=root/'game-udp/current';cap.mkdir(parents=True)
            (cap/'game-session-marker.json').write_text(json.dumps({'player_pid':123,'replication_verified':True}))
            report={'own_player_reference':'p:0x00000003','own_character_reference':'p:0x0000000A',
                    'service_instance_ids':{'Workspace':[1],'Players':[2]}}
            path=cap/'replication-report.json';path.write_text(json.dumps(report))
            (root/'local-inventory.json').write_text(json.dumps({'activeUserId':456}))
            reader=Mock();reader.snapshot.return_value=self.snap()
            with patch('live_accessory_mounts.NativeReader',return_value=reader):
                # No instances-candidates file is needed on this path.
                self.assertTrue(capture_socket_snapshot(123,cap,root)['scope_verified'])
                reader.snapshot.assert_called_once_with(456,{'Workspace':1,'Players':2,'Player':3},set())
                for ids in ([],[1,9],[True],['1'],[0]):
                    report['service_instance_ids']['Workspace']=ids;path.write_text(json.dumps(report))
                    with self.subTest(ids=ids),self.assertRaises(Unavailable):capture_socket_snapshot(123,cap,root)
                self.assertEqual(reader.snapshot.call_count,1)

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

    def test_partial_rig_is_bootstrapped_even_when_accessory_build_did_not_raise(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cap=root/'capture';cap.mkdir()
            for name in ('packets.hex','metadata.jsonl'):(cap/name).write_text('')
            partial={'prepared_plan':{},'server_rig_classification':{'rig_type':'CustomRig'}}
            complete={'prepared_plan':{},'added_accessories':[{'asset_id':1}]}
            transport={'client_hello_reassembled':True,'matching_keylog_labels':['SERVER_TRAFFIC_SECRET_0'],'authenticated_application_packets':1}
            with patch.object(preparation,'ROOT',root),patch.object(preparation,'decode_transport',return_value=transport), \
                 patch.object(preparation,'extract'),patch.object(preparation,'decode_instances',return_value={'own_character_reference':'p:0x0000000A'}), \
                 patch.object(preparation,'build',side_effect=[partial,complete]) as build, \
                 patch('live_accessory_mounts.capture_socket_snapshot',return_value=self.snap()),patch.object(preparation,'publish'):
                self.assertTrue(preparation.prepare(123,arm=True,expected_capture=cap,live_body_mode='r15-0749')['armed'])
                self.assertEqual(build.call_count,2)

    def test_layered_root_fallback_failure_also_bootstraps_actual_limbs(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cap=root/'capture';cap.mkdir()
            for name in ('packets.hex','metadata.jsonl'):(cap/name).write_text('')
            result={'prepared_plan':{},'added_accessories':[{'asset_id':1}]}
            transport={'client_hello_reassembled':True,'matching_keylog_labels':['SERVER_TRAFFIC_SECRET_0'],'authenticated_application_packets':1}
            with patch.object(preparation,'ROOT',root),patch.object(preparation,'decode_transport',return_value=transport), \
                 patch.object(preparation,'extract'),patch.object(preparation,'decode_instances',return_value={'own_character_reference':'p:0x0000000A'}), \
                 patch.object(preparation,'build',side_effect=[ValueError('Layered accessories require a limb socket; PrimaryPart fallback is rigid-only'),result]) as build, \
                 patch('live_accessory_mounts.capture_socket_snapshot',return_value=self.snap()) as bootstrap,patch.object(preparation,'publish'):
                self.assertTrue(preparation.prepare(123,arm=True,expected_capture=cap)['armed'])
                bootstrap.assert_called_once_with(123,cap,root/'diagnostics')
                self.assertEqual(build.call_args.kwargs['live_socket_snapshot'],self.snap())

    def test_sparse_r15_resolves_native_rig_before_first_outfit_build(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cap=root/'capture';cap.mkdir()
            for name in ('packets.hex','metadata.jsonl'):(cap/name).write_text('')
            result={'prepared_plan':{},'added_accessories':[{'asset_id':1}]}
            replication={'own_character_reference':'p:0x0000000A','own_character_classes':{'Model':1,'Humanoid':1}}
            transport={'client_hello_reassembled':True,'matching_keylog_labels':['SERVER_TRAFFIC_SECRET_0'],'authenticated_application_packets':1}
            with patch.object(preparation,'ROOT',root),patch.object(preparation.sys,'platform','win32'), \
                 patch.object(preparation,'decode_transport',return_value=transport),patch.object(preparation,'extract'), \
                 patch.object(preparation,'decode_instances',return_value=replication),patch.object(preparation,'build',return_value=result) as build, \
                 patch('live_accessory_mounts.capture_socket_snapshot',return_value=self.snap()),patch.object(preparation,'publish'):
                self.assertTrue(preparation.prepare(123,arm=True,expected_capture=cap,live_body_mode='r15-0749')['armed'])
                build.assert_called_once()
                self.assertEqual(build.call_args.kwargs['live_socket_snapshot'],self.snap())


if __name__=='__main__':unittest.main()
