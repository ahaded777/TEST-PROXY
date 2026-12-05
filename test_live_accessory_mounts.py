"""Validate animated-limb bindings, session guards and respawn repair payloads."""
import copy
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import build_game_skin_plan as builder
from decode_game_instances import DecoderState, candidate,_decode_ea_packet
from live_accessory_mounts import (NativeReader, Unavailable, frame_from_native, make_mount_plan,
                                  reference, socket_rows,compile_details,detail_records)
from auto_game_skins import current_verified_capture
from test_0749_replication_and_relay import synthetic_schema
import test_0749_replication_and_relay as existing_tests
from collections import Counter


IDENTITY={'position':[0,0,0], 'rotation':[1,0,0,0,1,0,0,0,1]}
ASSET={'id':5001,'assetType':{'id':42}}
MODEL=[{'id':0,'class':'Accessory','properties':{'Name':'Mask'}},
       {'id':1,'class':'Part','parent':0,'properties':{'Name':'Handle','size':[1,1,1]}},
       {'id':2,'class':'Attachment','parent':1,'properties':{'Name':'FaceCenterAttachment','CFrame':IDENTITY}}]


def snapshot(character=10, head=12):
    return {'character_id':character,'character':1000,'player':2000,'scope':3000,
            'parts':{'HumanoidRootPart':11,'Head':head},'byid':{11:1100,head:1200},'accessories':{},
            'mounts':{'FaceCenterAttachment':{'instance_id':head,'part_name':'Head',
                                            'frame':{**IDENTITY,'position':[0,0,-.5]}}}}


class LiveMountTests(unittest.TestCase):
    def fake_reader(self, uid=123, changed=False):
        reader=object.__new__(NativeReader);reader.base=100000;reader.worlds=[100]
        children={100:[200,300],300:[400],500:[600],600:[700]}
        names={200:'Workspace',300:'Players',600:'Head',700:'FaceCenterAttachment'}
        kinds={500:'.?AVModelInstance@RBX@@',600:'.?AVPart@RBX@@',700:'.?AVAttachment@RBX@@'}
        from live_accessory_mounts import DATAMODEL_INSTANCE_VTABLE_RVA
        pointers={100:reader.base+DATAMODEL_INSTANCE_VTABLE_RVA,1104:500,696:500,796:600}
        calls=[0]
        def pointer(address):
            if address==1104:
                calls[0]+=1
                if changed and calls[0]>1:return 501
            return pointers.get(address,0)
        reader.ptr=pointer;reader.children=lambda obj,*_:children.get(obj,[])
        reader.name=lambda obj:names.get(obj);reader.kind=lambda obj:kinds.get(obj)
        reader.guid=lambda obj,*_ : ({200:14,300:99,400:90,500:10,600:12}[obj],777)
        reader.read=lambda address,length:struct.pack('<Q',uid) if address==1224 else struct.pack('<12f',*(IDENTITY['rotation']+[0,0,-.5]))
        return reader

    def test_snapshot_requires_account_three_server_anchors_and_stable_character(self):
        anchors={'Workspace':14,'Players':99,'Player':90}
        good=self.fake_reader().snapshot(123,anchors,{'FaceCenterAttachment'})
        self.assertEqual(good['mounts']['FaceCenterAttachment']['instance_id'],12)
        with self.assertRaises(Unavailable):self.fake_reader(uid=456).snapshot(123,anchors,{'FaceCenterAttachment'})
        with self.assertRaises(Unavailable):self.fake_reader().snapshot(123,{**anchors,'Player':91},{'FaceCenterAttachment'})
        with self.assertRaises(Unavailable):self.fake_reader(changed=True).snapshot(123,anchors,{'FaceCenterAttachment'})

    def plan(self,snap=None,previous=None):
        schema=synthetic_schema();snap=snap or snapshot()
        previous=previous or {'client_random':'aa'*32,'character_reference':reference(1),
                              'added_accessories':[],'expected_packet_numbers':{'False':100}}
        with patch.object(builder,'read_model',return_value=MODEL):
            plan=make_mount_plan(previous,snap,{},[ASSET],schema,[],set(),{5001:'Mask'})
        return plan,schema

    def test_weld_targets_real_head_and_native_socket(self):
        plan,schema=self.plan()
        raw=bytes.fromhex(plan['payloads_hex'][0])
        # Decode the wire records independently, through the normal EA parser.
        found=[];offset=1
        while offset<len(raw)-1:
            record=candidate(raw,offset,DecoderState(schema=schema),protocol='ea')
            self.assertIsNotNone(record)
            found.append(record);offset=record['record_end']
        weld=next(r for r in found if r['class']=='Weld')
        props={p['name']:p for p in weld['properties']}
        self.assertEqual(props['Part1']['value'].split()[0],reference(12))
        self.assertEqual(bytes.fromhex(props['C1']['encoded_hex']),builder.cframe(snapshot()['mounts']['FaceCenterAttachment']['frame']))
        self.assertEqual(plan['added_accessories'][0]['mount_mode'],'runtime_limb_socket')
        self.assertEqual([r['class'] for r in found],['Accessory','Part','Attachment','Weld'])

    def test_rotating_head_moves_accessory_with_root_stationary(self):
        plan,schema=self.plan();raw=bytes.fromhex(plan['payloads_hex'][0]);offset=1;records=[]
        while offset<len(raw)-1:
            record=candidate(raw,offset,DecoderState(schema=schema),protocol='ea');records.append(record);offset=record['record_end']
        weld=next(r for r in records if r['class']=='Weld');props={p['name']:p for p in weld['properties']}
        target=int(props['Part1']['value'].split()[0].split('0x')[1],16)
        c1=np.array(struct.unpack('<3f',bytes.fromhex(props['C1']['encoded_hex'])[:12]))
        root=np.eye(4);head=np.eye(4);head[:3,:3]=[[0,0,1],[0,1,0],[-1,0,0]];head[:3,3]=[0,2,0]
        part={11:root,12:head}[target]
        np.testing.assert_allclose((part@np.r_[c1,1])[:3],[-.5,2,0])

    def test_respawn_allocates_new_ids_and_uses_new_character_and_head(self):
        first,_=self.plan();second,_=self.plan(snapshot(20,22),first)
        self.assertEqual(second['character_reference'],reference(20))
        self.assertEqual(second['added_accessories'][0]['mount_reference'],reference(22))
        self.assertFalse(set(first['added_accessories'][0]['instance_ids']) & set(second['added_accessories'][0]['instance_ids']))

    def test_existing_complete_accessory_is_repaired_without_creation(self):
        first,_=self.plan();snap=snapshot();a=first['added_accessories'][0]
        snap['accessories'][a['instance_ids'][0]]={'name':'Mask','instance_ids':set(a['instance_ids'])}
        second,_=self.plan(snap,first)
        self.assertEqual(second['created_instances'],0)
        self.assertEqual(second['added_accessories'][0]['instance_ids'],a['instance_ids'])

    def test_partial_accessory_is_deleted_and_recreated_with_fresh_ids(self):
        first,_=self.plan();snap=snapshot();a=first['added_accessories'][0]
        snap['accessories'][a['instance_ids'][0]]={'name':'Mask','instance_ids':set(a['instance_ids'][:2])}
        second,_=self.plan(snap,first)
        self.assertTrue(bytes.fromhex(second['payloads_hex'][0]).startswith(b'\xea\x64'))
        self.assertGreater(second['created_instances'],0)
        self.assertNotEqual(second['added_accessories'][0]['instance_ids'],a['instance_ids'])

    def test_missing_socket_and_wrong_server_scope_are_rejected(self):
        reader=object.__new__(NativeReader)
        for peer,pointer,identifier in [(2,3000,12),(1,4000,12),(1,3000,0)]:
            reader.read=lambda *_:struct.pack('<QII',pointer,peer,identifier)
            with self.assertRaises(Unavailable):reader.guid(1000,3000)
        snap=snapshot();snap['mounts']={}
        with self.assertRaisesRegex(ValueError,'Character attachment missing'):self.plan(snap)

    def test_frames_reject_nan_shear_and_reflection(self):
        vals=IDENTITY['rotation']+[0,0,0]
        self.assertEqual(frame_from_native(struct.pack('<12f',*vals)),IDENTITY)
        for changed in [(0,float('nan')),(1,.3),(0,-1),(9,100)]:
            bad=vals[:];bad[changed[0]]=changed[1]
            with self.assertRaises(Unavailable):frame_from_native(struct.pack('<12f',*bad))

    def test_head_geometry_and_hair_share_the_same_alignment_and_respawn_lifecycle(self):
        head_entry={'name':'Head','part_class':'SpecialMeshPart','properties':{'size':[1.2,1.2,1.2]},
                    'special_mesh':{'Name':'Mesh','MeshType':5,'MeshContent':'rbxassetid://100','TextureContent':'rbxassetid://101',
                                    'Scale':[1,1,1],'Offset':[0,0,0],'VertexColor':[1,1,1]},
                    'attachments':{'NeckRigAttachment':{**IDENTITY,'position':[.1,-.4,0]},
                                   'HairAttachment':{**IDENTITY,'position':[.2,.7,0]}},'primary_anchor':'NeckRigAttachment'}
        avatar={'assets':[{'id':79,'assetType':{'id':79}}]};snap=snapshot()
        snap.update(part_sockets={'Head':{'NeckRigAttachment':{**IDENTITY,'position':[0,-.5,0]}}},
                    part_classes={'Head':'Part'},observed_ids=set(),appearance={})
        with patch('body_assets.describe',return_value={'parts':[head_entry]}):details=compile_details(avatar,Path('.'),snap)
        changed=copy.deepcopy(snap)
        changed['part_sockets']['Head']['NeckRigAttachment']['position']=[0,-.6,0]
        with patch('body_assets.describe',return_value={'parts':[head_entry]}):realigned=compile_details(avatar,Path('.'),changed)
        self.assertNotEqual(details['signature'],realigned['signature'])
        np.testing.assert_allclose(details['parts'][0]['alignment']['position'],[-.1,-.1,0])
        np.testing.assert_allclose(details['sockets']['Head']['HairAttachment']['position'],[.1,.6,0])
        schema=existing_tests.Synthetic0749BodyTests._schema()
        groups,meta,next_id=detail_records({},snap,avatar,schema,details,1000)
        state=DecoderState(schema=schema);replayed={};errors=Counter()
        for i,batch in enumerate(builder.batch_records(groups,envelope=b'\xea')):
            _decode_ea_packet(batch,i,state,replayed,errors,None,None,None)
        self.assertEqual(dict(errors),{})
        weld=next(r for r in replayed.values() if r['class']=='Weld')
        props={p['name']:p for p in weld['properties']}
        self.assertEqual(props['Part0']['value'].split()[0],reference(12))
        np.testing.assert_allclose(struct.unpack('<3f',bytes.fromhex(props['C0']['encoded_hex'])[:12]),[-.1,-.1,0])
        snap['observed_ids']=set(meta['instance_ids'])
        previous={'character_reference':reference(10),'runtime_details':meta}
        self.assertEqual(detail_records(previous,snap,avatar,schema,details,next_id)[0],[])
        snap['character_id']=20;snap['parts']['Head']=22;snap['observed_ids']=set()
        new_groups,new_meta,_=detail_records(previous,snap,avatar,schema,details,next_id)
        self.assertTrue(new_groups)
        self.assertFalse(set(meta['instance_ids']) & set(new_meta['instance_ids']))

    def test_incomplete_body_slot_is_not_partially_hidden(self):
        good={'name':'UpperTorso','attachments':{'WaistRigAttachment':IDENTITY},'primary_anchor':'WaistRigAttachment'}
        bad={'name':'LowerTorso','attachments':{'RootRigAttachment':IDENTITY},'primary_anchor':'RootRigAttachment'}
        snap=snapshot();snap['parts'].update(UpperTorso=30,LowerTorso=31)
        snap['part_sockets']={'UpperTorso':{'WaistRigAttachment':IDENTITY}}
        with patch('body_assets.describe',return_value={'parts':[good,bad]}):
            details=compile_details({'assets':[{'id':27,'assetType':{'id':27}}]},Path('.'),snap)
        self.assertEqual(details['parts'],[])
        self.assertEqual(details['sockets'],{})
        self.assertEqual(len(details['unsupported']),1)

    def test_hair_handle_keeps_asset_tint_and_head_scale_applies_to_face(self):
        schema=synthetic_schema();model=copy.deepcopy(MODEL)
        from core.state import SchemaProperty
        part=next(x for x in schema.instances if x.name=='Part')
        for name,kind in [('Material',7),('Transparency',11),('Reflectance',11)]:
            prop=SchemaProperty(name=name,type_id=kind,type_name='',enum_id=0,network_id=len(schema.properties),instance_name='Part')
            schema.properties.append(prop);part.properties.append(prop)
        model[1]['properties'].update(Color3uint8=[163,162,165],Material=288,Transparency=.25,Reflectance=.5)
        payload=builder.RecordPayload(b'\xea')
        with patch.object(builder,'read_model',return_value=model):
            builder._append_physical_accessories(schema,socket_rows(snapshot()),reference(10),10,
                {'scales':{'head':1.5}},[ASSET],{},set(),100,0xe1,'ea',payload)
        handle=candidate(payload.records[1],0,DecoderState(schema=schema),protocol='ea')
        props={p['name']:p for p in handle['properties']}
        self.assertEqual(bytes.fromhex(props['Color3uint8']['encoded_hex']),bytes([163,162,165]))
        np.testing.assert_allclose(struct.unpack('<3f',bytes.fromhex(props['size']['encoded_hex'])),[1.5,1.5,1.5])
        self.assertEqual(struct.unpack('<f',bytes.fromhex(props['Transparency']['encoded_hex']))[0],.25)
        self.assertEqual(struct.unpack('<f',bytes.fromhex(props['Reflectance']['encoded_hex']))[0],.5)
        self.assertEqual(props['Material']['value'].split('=')[-1],'288')

    def test_unavailable_surface_schema_does_not_leave_phantom_children(self):
        schema=synthetic_schema();model=copy.deepcopy(MODEL)
        model.append({'id':3,'class':'SurfaceAppearance','parent':1,'properties':{'Name':'SurfaceAppearance','ColorMap':'rbxassetid://100'}})
        payload=builder.RecordPayload(b'\xea')
        with patch.object(builder,'read_model',return_value=model):
            _,added=builder._append_physical_accessories(schema,socket_rows(snapshot()),reference(10),10,{},[ASSET],{},set(),100,0xe1,'ea',payload)
        self.assertEqual(len(payload.records),4)
        self.assertEqual(len(added[0]['instance_ids']),4)
        handle=candidate(payload.records[1],0,DecoderState(schema=schema),protocol='ea')
        count=next(p for p in handle['properties'] if p['name']=='numExpectedDirectChildren')
        self.assertEqual(count['value'],'2')

    def test_respawn_restores_selected_clothes_as_new_instances(self):
        details={'signature':'clothes','parts':[],'r6':[],'unsupported':[],
                 'clothing':[{'asset_id':12,'class':'Pants','property':'PantsTemplateContent','template':'rbxassetid://120'}]}
        snap=snapshot();snap['appearance']={'Pants':[55]};snap['observed_ids']={55}
        groups,meta,_=detail_records({},snap,{},synthetic_schema(),details,1000)
        self.assertTrue(groups[0].startswith(builder.make_delete_instance(55)))
        self.assertEqual(meta['clothing'][0]['asset_id'],12)
        self.assertNotEqual(meta['clothing'][0]['instance_id'],55)

    def test_outfit_without_accessories_can_complete_native_verification(self):
        reader=object.__new__(NativeReader);reader.ptr=lambda address:1000
        self.assertTrue(reader.verify(snapshot(),[]))

    def test_appearance_revision_recreates_handle_instead_of_only_updating_weld(self):
        first,_=self.plan();snap=snapshot();a=first['added_accessories'][0]
        snap['accessories'][a['instance_ids'][0]]={'name':'Mask','instance_ids':set(a['instance_ids'])}
        details={'signature':'new-colour','parts':[],'r6':[],'unsupported':[],'clothing':[],'sockets':{}}
        with patch.object(builder,'read_model',return_value=MODEL):
            updated=make_mount_plan(first,snap,{},[ASSET],synthetic_schema(),[],set(),{5001:'Mask'},details)
        self.assertGreater(updated['created_instances'],0)
        self.assertNotEqual(updated['added_accessories'][0]['instance_ids'],a['instance_ids'])

    def test_newer_http3_and_other_player_do_not_retire_current_game(self):
        with tempfile.TemporaryDirectory() as directory:
            markers=[]
            for name,verified,pid in [('01',True,123),('02',False,123),('03',True,456)]:
                folder=Path(directory)/name;folder.mkdir();marker=folder/'game-session-marker.json'
                marker.write_text(json.dumps({'replication_verified':verified,'player_pid':pid}))
                (folder/'replication-report.json').write_text(json.dumps({'own_character_reference':reference(10),'own_player_reference':reference(5)}))
                markers.append(marker)
            self.assertEqual(current_verified_capture(markers,123),markers[0])


if __name__=='__main__':unittest.main()
