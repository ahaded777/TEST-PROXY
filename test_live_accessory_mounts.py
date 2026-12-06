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
        reader.guid=lambda obj,*_ : ({200:14,300:99,400:90,500:10,600:12,700:13}[obj],777)
        reader.read=lambda address,length:struct.pack('<Q',uid) if address==1224 else struct.pack('<12f',*(IDENTITY['rotation']+[0,0,-.5]))
        return reader

    def test_snapshot_requires_account_three_server_anchors_and_stable_character(self):
        anchors={'Workspace':14,'Players':99,'Player':90}
        good=self.fake_reader().snapshot(123,anchors,{'FaceCenterAttachment'})
        self.assertEqual(good['mounts']['FaceCenterAttachment']['instance_id'],12)
        with self.assertRaises(Unavailable):self.fake_reader(uid=456).snapshot(123,anchors,{'FaceCenterAttachment'})
        with self.assertRaises(Unavailable):self.fake_reader().snapshot(123,{**anchors,'Player':91},{'FaceCenterAttachment'})
        with self.assertRaises(Unavailable):self.fake_reader(changed=True).snapshot(123,anchors,{'FaceCenterAttachment'})

    def test_client_gameplay_parts_and_unrelated_bad_attachments_do_not_block_avatar(self):
        reader=self.fake_reader();old_children=reader.children;old_kind=reader.kind;old_name=reader.name
        old_read=reader.read;old_guid=reader.guid
        reader.children=lambda obj,*args: {500:[600,800,900],600:[700,701]}.get(obj,old_children(obj,*args))
        reader.kind=lambda obj:{800:'.?AVPart@RBX@@',900:'.?AVAccessory@RBX@@',701:'.?AVAttachment@RBX@@'}.get(obj,old_kind(obj))
        reader.name=lambda obj:{800:'DashEffect',900:'GameplayEffect',701:'AimTarget'}.get(obj,old_name(obj))
        old_ptr=reader.ptr;reader.ptr=lambda address:600 if address==797 else 500 if address in (896,996) else old_ptr(address)
        reader.read=lambda address,size:struct.pack('<12f',*(IDENTITY['rotation']+[1000,0,0])) if address==949 else old_read(address,size)
        def guid(obj,*args):
            if obj in (800,900):raise Unavailable('Local gameplay instance has no server GUID')
            return old_guid(obj,*args)
        reader.guid=guid
        observed=reader.snapshot(123,{'Workspace':14,'Players':99,'Player':90},{'FaceCenterAttachment'})
        self.assertEqual(observed['parts'],{'Head':12})
        self.assertNotIn('AimTarget',observed['part_sockets']['Head'])
        self.assertEqual(observed['accessories'],{})
        with self.assertRaises(Unavailable):reader.snapshot(123,{'Workspace':14,'Players':99,'Player':90},{'FaceCenterAttachment','AimTarget'})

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

    def test_server_hat_is_removed_when_slim_wire_baseline_is_empty(self):
        snap=snapshot()
        snap['accessories'][80]={'name':'BoySpaceHair','instance_ids':{80,81}}
        plan,_=self.plan(snap)
        self.assertTrue(bytes.fromhex(plan['payloads_hex'][0]).startswith(b'\xea\x64\x01\x50\0\0\0'))
        self.assertEqual(len(plan['added_accessories']),1)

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

    def test_r15_visual_body_has_passive_compositor_and_its_own_clothes(self):
        from core.state import SchemaProperty
        schema=existing_tests.Synthetic0749BodyTests._schema()
        hum=next(c for c in schema.instances if c.name=='Humanoid')
        for name in ('EvaluateStateMachine','AutomaticScalingEnabled','RequiresNeck','BreakJointsOnDeath','AutoRotate'):
            prop=SchemaProperty(name=name,type_id=9,type_name='',enum_id=0,
                                network_id=len(schema.properties),instance_name='Humanoid')
            schema.properties.append(prop);hum.properties.append(prop)
        snap=snapshot();snap['parts']['UpperTorso']=30
        entry={'name':'UpperTorso','part_class':'MeshPart','attachments':{},
               'properties':{'size':[1,2,1],'InitialSize':[1,2,1],'MeshContent':'rbxassetid://100'}}
        details={'signature':'body-and-clothes','parts':[{'asset_id':27,'entry':entry,
                    'factors':[1,1,1],'alignment':IDENTITY}], 'r6':[], 'unsupported':[],
                 'clothing':[{'asset_id':12,'class':'Pants','property':'PantsTemplateContent','template':'rbxassetid://120'}]}
        for include_native in (False,True):
            with self.subTest(include_native=include_native):
                groups,meta,_=detail_records({},snap,{},schema,details,1000,include_native_clothing=include_native)
                rows={};errors=Counter();state=DecoderState(schema=schema)
                for i,batch in enumerate(builder.batch_records(groups,envelope=b'\xea')):
                    _decode_ea_packet(batch,i,state,rows,errors,None,None,None)
                self.assertEqual(dict(errors),{})
                compositor=next(r for r in rows.values() if r['class']=='Humanoid')
                props={p['name']:p for p in compositor['properties']}
                self.assertEqual(props['RigType']['value'].split('=')[-1],'1')
                for name in ('EvaluateStateMachine','AutomaticScalingEnabled','RequiresNeck','BreakJointsOnDeath','AutoRotate'):
                    self.assertEqual(bytes.fromhex(props[name]['encoded_hex']),b'\0')
                self.assertEqual(compositor['parent'],reference(meta['model_id']))
                clothes=[r for r in rows.values() if r['class']=='Pants']
                self.assertEqual({r['parent'] for r in clothes},
                                 {reference(meta['model_id']),reference(10)} if include_native else {reference(meta['model_id'])})
                model=next(r for r in rows.values() if r['class']=='Model')
                count=next(p for p in model['properties'] if p['name']=='numExpectedDirectChildren')
                self.assertEqual(int(count['value']),sum(r['parent']==model['reference'] for r in rows.values()))
                self.assertEqual(len(meta['clothing']),1+include_native)

    def test_r15_skeleton_uses_separate_sockets_and_restores_original_endpoints(self):
        from body_0749 import R15_JOINTS
        from core.state import SchemaProperty,SchemaInstance
        schema=existing_tests.Synthetic0749BodyTests._schema()
        def fields(cls,specs):
            for name,kind in specs:
                prop=SchemaProperty(name=name,type_id=kind,type_name='',enum_id=0,
                                    network_id=len(schema.properties),instance_name=cls.name)
                schema.properties.append(prop);cls.properties.append(prop)
        hum=next(c for c in schema.instances if c.name=='Humanoid')
        fields(hum,[(name,9) for name in ('EvaluateStateMachine','AutomaticScalingEnabled','RequiresNeck','BreakJointsOnDeath')])
        constraint=SchemaInstance(name='AnimationConstraint',network_id=len(schema.instances),unknown=0,properties=[])
        schema.instances.append(constraint);fields(constraint,[('Attachment0',28),('Attachment1',28)])
        snap=snapshot();names=['HumanoidRootPart']+[j[3] for j in R15_JOINTS]
        snap.update(parts={n:100+i for i,n in enumerate(names)},part_sockets={n:{} for n in names},
                    socket_ids={n:{} for n in names},joints={},appearance={},observed_ids=set())
        entries={n:{'name':n,'part_class':'MeshPart','attachments':{},
                    'properties':{'size':[1,1,1],'InitialSize':[1,1,1],'MeshContent':'rbxassetid://100'}}
                 for n in names if n!='HumanoidRootPart'}
        for index,(joint,host,p0,p1,att) in enumerate(R15_JOINTS):
            snap['joints'][joint]={'class':'AnimationConstraint','host':host,'instance_id':500+index}
            for side,part in enumerate((p0,p1)):
                frame={**IDENTITY,'position':[0,.5 if side==0 else -.5,0]}
                snap['part_sockets'][part][att]=frame;snap['socket_ids'][part][att]=1000+index*2+side
                if part in entries:
                    entries[part]['attachments'][att]={**frame,'position':[0,frame['position'][1]/2,0]}
            entries[p1]['primary_anchor']=att
        avatar={'assets':[{'id':27,'assetType':{'id':27}}]}
        with patch('body_assets.describe',return_value={'parts':list(entries.values())}):
            details=compile_details(avatar,Path('.'),snap)
        self.assertEqual(len(details['skeleton']),15)
        self.assertTrue(all(p['alignment']==IDENTITY for p in details['parts']))
        incomplete=copy.deepcopy(snap);incomplete['joints'].pop('Neck')
        rebound=copy.deepcopy(snap)
        rebound['part_sockets']['Head']['XmodzSocket_Neck1']=IDENTITY
        rebound['socket_ids']['Head']['XmodzSocket_Neck1']=9999
        changed=copy.deepcopy(snap);changed['joints']['Neck']['instance_id']+=100
        with patch('body_assets.describe',return_value={'parts':list(entries.values())}):
            self.assertIsNone(compile_details(avatar,Path('.'),incomplete)['skeleton'])
            self.assertEqual(compile_details(avatar,Path('.'),rebound)['signature'],details['signature'])
            self.assertNotEqual(compile_details(avatar,Path('.'),changed)['signature'],details['signature'])
        groups,meta,next_id=detail_records({},snap,avatar,schema,details,10000)
        state=DecoderState(schema=schema);rows={};errors=Counter()
        for joint in details['skeleton']:
            rows[reference(joint['instance_id'])]={'reference':reference(joint['instance_id']),
                'class':'AnimationConstraint','properties':[],'parent':reference(snap['parts']['Head'])}
        for i,batch in enumerate(builder.batch_records(groups,envelope=b'\xea')):
            _decode_ea_packet(batch,i,state,rows,errors,None,None,None)
        self.assertEqual(dict(errors),{})
        for joint in meta['skeleton']:
            props={p['name']:p for p in rows[reference(joint['instance_id'])]['properties']}
            for side,identifier in enumerate(joint['socket_ids']):
                self.assertEqual(props['Attachment'+str(side)]['value'].split()[0],reference(identifier))
                self.assertEqual(rows[reference(identifier)]['parent'],reference(joint['part'+str(side)]))
        # Original RigAttachments are never rewritten/deleted; switching away
        # restores every original endpoint before removing the cosmetic sockets.
        snap['observed_ids']=set(meta['instance_ids'])
        empty={'signature':'remove-body','parts':[],'r6':[],'clothing':[],'unsupported':[]}
        restore,_,_=detail_records({'character_reference':reference(10),'runtime_details':meta},snap,{},schema,empty,next_id)
        for i,batch in enumerate(builder.batch_records(restore,envelope=b'\xea')):
            _decode_ea_packet(batch,i,state,rows,errors,None,None,None)
        self.assertEqual(dict(errors),{})
        for joint in meta['skeleton']:
            props={p['name']:p for p in rows[reference(joint['instance_id'])]['properties']}
            for side in (0,1):self.assertEqual(props['Attachment'+str(side)]['value'].split()[0],reference(joint['original'+str(side)]))

    def test_native_skeleton_acceptance_requires_all_thirty_endpoint_pointers(self):
        reader=object.__new__(NativeReader);snap={'joints':{},'byid':{}};joints=[];memory={}
        for i in range(15):
            j={'name':str(i),'instance_id':100+i,'socket_ids':[200+i*2,201+i*2]};joints.append(j)
            snap['joints'][str(i)]={'instance_id':100+i}
            address=10000+i*1000;snap['byid'][100+i]=address
            data=bytearray(768)
            for side,identifier in enumerate(j['socket_ids']):
                pointer=50000+identifier*100;snap['byid'][identifier]=pointer
                for offset in ((232,248) if side==0 else (264,280)):
                    struct.pack_into('<Q',data,offset,pointer)
            memory[address]=data
        reader.read=lambda address,size:bytes(memory[address][:size])
        self.assertTrue(reader.verify_skeleton(snap,joints))
        self.assertFalse(reader.verify_skeleton(snap,joints[:-1]))
        struct.pack_into('<Q',memory[snap['byid'][114]],280,snap['byid'][228])
        self.assertFalse(reader.verify_skeleton(snap,joints))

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
