import copy
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import body_assets
import body_preview
import local_outfits
from read_avatar_model import read_model_bytes
from test_avatar_content import string
from local_inventory import LocalInventory
from session_currency_proxy import local_avatar_result

ROOT=Path(__file__).resolve().parent
MODEL=ROOT/'diagnostics/avatar-models/139607718.rbxm'
CAPTURE=ROOT/'diagnostics/game-udp/20261130-134651_b1e34e2d'


class BodyAssetTests(unittest.TestCase):
    def test_standalone_dynamic_head_preserves_wrap_and_face_graph(self):
        frame={'position':[0,0,0],'rotation':[1,0,0,0,1,0,0,0,1]}
        rows=[{'id':0,'class':'MeshPart','parent':-1,'properties':{'Name':'Head',
            'size':[1,1,1],'MeshId':'rbxassetid://123','HasSkinnedMesh':True}},
            {'id':1,'class':'Attachment','parent':0,'properties':{'Name':'NeckRigAttachment','CFrame':frame}},
            {'id':2,'class':'WrapTarget','parent':0,'properties':{'Name':'HeadWrapTarget',
                'CageMeshId':'rbxassetid://456','CageOrigin':frame}},
            {'id':3,'class':'FaceControls','parent':0,'properties':{'Name':'FaceControls'}},
            {'id':4,'class':'StringValue','parent':0,'properties':{'Name':'AvatarPartScaleType','Value':'ProportionsNormal'}}]
        original=copy.deepcopy(rows)
        with patch.object(body_assets,'read_model',return_value=rows):
            manifest=body_assets.describe('head.rbxm',79,'R15')
        self.assertEqual(manifest['variant'],'StandaloneHead');self.assertTrue(manifest['skinned'])
        head=manifest['parts'][0]
        self.assertEqual(head['properties']['MeshContent'],'rbxassetid://123')
        self.assertEqual(head['visual_descendants'],rows[1:]);self.assertEqual(rows,original)
        head['visual_descendants'][1]['properties']['CageMeshId']='changed'
        self.assertEqual(rows[2]['properties']['CageMeshId'],'rbxassetid://456')

    def test_standalone_special_mesh_head_preserves_mesh_texture_and_vector3_attachments(self):
        rows=[{'id':0,'class':'SpecialMesh','parent':-1,'properties':{
            'Name':'Mesh','MeshType':5,'MeshId':'rbxassetid://118323227038745',
            'TextureId':'rbxassetid://87404931446466','Scale':[1.0,1.0,1.0],
            'Offset':[0.0,0.0,0.0],'VertexColor':[1.0,1.0,1.0]}},
            {'id':1,'class':'Vector3Value','parent':0,'properties':{'Name':'NeckRigAttachment','Value':[0.0,-0.5,0.0]}},
            {'id':2,'class':'Vector3Value','parent':0,'properties':{'Name':'FaceFrontAttachment','Value':[0.0,0.0,-0.6]}}]
        with patch.object(body_assets,'read_model',return_value=rows):
            manifest=body_assets.describe('head.rbxm',79,'R15')
        self.assertEqual(manifest['variant'],'StandaloneSpecialMeshHead')
        self.assertEqual(manifest['head_kind'],'special_mesh')
        self.assertFalse(manifest['skinned'])
        head=manifest['parts'][0]
        self.assertEqual(head['special_mesh']['MeshContent'],'rbxassetid://118323227038745')
        self.assertEqual(head['special_mesh']['TextureContent'],'rbxassetid://87404931446466')
        self.assertEqual(head['attachments']['NeckRigAttachment']['position'],[0.0,-0.5,0.0])
        self.assertEqual(head['attachments']['FaceFrontAttachment']['position'],[0.0,0.0,-0.6])
        dup=[rows[0],{**rows[0],'id':9}]
        with patch.object(body_assets,'read_model',return_value=dup),self.assertRaises(ValueError):
            body_assets.describe('head.rbxm',79,'R15')
        head_model=ROOT/'diagnostics/avatar-models/101490994547910.rbxm'
        if head_model.exists():
            real=body_assets.describe(head_model,79,'R15')
            self.assertIn(real['variant'],('StandaloneSpecialMeshHead','StandaloneHead'))
            self.assertIn('NeckRigAttachment',real['parts'][0]['attachments'])

    def test_standalone_head_cannot_choose_an_ambiguous_or_wrong_variant(self):
        head={'id':0,'class':'MeshPart','parent':-1,'properties':{'Name':'Head','size':[1,1,1],'MeshId':'rbxassetid://123'}}
        for rows in ([head,{**head,'id':1}],
                     [head,{'id':1,'class':'Folder','properties':{'Name':'R15Fixed'}}],
                     [{**head,'parent':2},{'id':2,'class':'Accessory','parent':-1,'properties':{'Name':'NotABody'}}]):
            with self.subTest(rows=rows),patch.object(body_assets,'read_model',return_value=rows),self.assertRaises(ValueError):
                body_assets.describe('head.rbxm',79,'R15')

    def test_conflicting_body_update_cannot_partially_rename_a_saved_outfit(self):
        with tempfile.TemporaryDirectory() as directory:
            inv=LocalInventory(Path(directory)/'state.json');inv.data['activeUserId']=42
            inv.data['localAvatars']={'42':{'assets':[{'id':1,'assetType':{'id':31}},{'id':2,'assetType':{'id':31}}]}}
            inv.data['localOutfits']={'42':{'5':{'id':5,'name':'Original','avatarConfigurations':{},'avatarModel':{'assets':[]}}}}
            inv.save();before=copy.deepcopy(inv.data);saved=inv.path.read_bytes()
            with self.assertRaises(ValueError):local_outfits.handle(inv,'POST','/v4/outfits/5/update',{'name':'Changed'})
            self.assertEqual(inv.data,before);self.assertEqual(inv.path.read_bytes(),saved)

    def test_invalid_saved_outfit_cannot_replace_current_body_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            inv=LocalInventory(Path(directory)/'state.json');inv.data['activeUserId']=42
            previous={'assets':[{'id':1,'assetType':{'id':31}}]}
            inv.data['localAvatars']={'42':previous}
            inv.data['localOutfits']={'42':{'5':{'id':5,'name':'Invalid','avatarConfigurations':{},
                'avatarModel':{'assets':[{'id':2,'assetType':{'id':31}},{'id':3,'assetType':{'id':31}}]}}}}
            inv.save();before=inv.path.read_bytes()
            with self.assertRaises(ValueError):local_outfits.handle(inv,'POST','/v4/outfits/5/wear',{})
            self.assertEqual(inv.data['localAvatars']['42'],previous)
            self.assertEqual(inv.path.read_bytes(),before)

    def test_binary_r6_reader_keeps_slot_and_legacy_texture_fields(self):
        def chunk(tag,data):return tag+struct.pack('<III',0,len(data),0)+data
        def prop(name,kind,data):return chunk(b'PROP',bytes(4)+string(name)+bytes([kind])+data)
        header=b'<roblox!\x89\xff\r\n\x1a\n'+struct.pack('<HIIQ',0,1,1,0)
        instance=bytes(4)+string('CharacterMesh')+b'\0'+struct.pack('<I',1)+bytes(4)
        data=header+chunk(b'INST',instance)
        for key,value in [('BodyPart',5),('BaseTextureId',123),('OverlayTextureId',456)]:
            data+=prop(key,18 if key=='BodyPart' else 5,value.to_bytes(4,'big') if key=='BodyPart' else struct.pack('<d',value))
        data+=chunk(b'END\0',b'</roblox>')
        result=read_model_bytes(data)[0]['properties']
        self.assertEqual(result,{'BodyPart':5,'BaseTextureId':123,'OverlayTextureId':456})

    def test_conflicting_body_slots_reject_update_without_changing_saved_model(self):
        with tempfile.TemporaryDirectory() as directory:
            inv=LocalInventory(Path(directory)/'state.json')
            inv.data['activeUserId']=42
            previous={'assets':[{'id':1,'assetType':{'id':31}}],'playerAvatarType':'R15'}
            inv.data['localAvatars']={'42':previous}
            before=copy.deepcopy(inv.data)
            fields={'avatarModel':{'assets':[{'id':1,'assetType':{'id':31}},{'id':2,'assetType':{'id':31}}]}}
            status,_=local_avatar_result(inv,'/v4/avatar',fields,{'avatarModel':previous})
            self.assertEqual(status,400);self.assertEqual(inv.data,before)
        with self.assertRaises(ValueError):body_assets.validate_selection({'assets':[
            {'id':1,'assetType':{'id':17}},{'id':2,'assetType':{'id':79}}]})

    def test_all_body_categories_map_to_distinct_rig_segments(self):
        self.assertEqual(set(body_assets.BODY_TYPES),{17,27,28,29,30,31,79})
        for kind,expected in body_assets.R15_PARTS.items():
            folder={'id':0,'class':'Folder','properties':{'Name':'R15ArtistIntent'}}
            rows=[folder]
            for index,part in enumerate(expected,1):
                rows.append({'id':index,'class':'MeshPart','parent':0,'properties':{
                    'Name':part,'size':[1,1,1],'MeshId':'rbxassetid://123'}})
                rows.append({'id':100+index,'class':'Attachment','parent':index,'properties':{
                    'Name':body_assets.PRIMARY_ANCHOR[part]}})
            with self.subTest(kind=kind),patch.object(body_assets,'read_model',return_value=rows):
                result=body_assets.describe('unused',kind,'R15')
                self.assertEqual([p['name'] for p in result['parts']],list(expected))
                damaged=copy.deepcopy(rows);damaged.pop()
                with patch.object(body_assets,'read_model',return_value=damaged),self.assertRaises(ValueError):
                    body_assets.describe('unused',kind,'R15')

    @unittest.skipUnless(MODEL.exists(),'Local Korblox model required')
    def test_korblox_r6_slot_overlay_texture_and_r15_variant_are_preserved(self):
        r6=body_assets.describe(MODEL,31,'R6')
        self.assertEqual(r6['character_mesh'],{'BodyPart':5,'MeshContent':'rbxassetid://101851696',
            'BaseTextureContent':'','OverlayTextureContent':'rbxassetid://101851254'})
        artist=body_assets.describe(MODEL,31,'R15')
        fixed=body_assets.describe(MODEL,31,'R15','R15Fixed')
        self.assertEqual([p['properties']['Transparency'] for p in artist['parts']],[0,1,1])
        self.assertEqual([p['properties']['Transparency'] for p in fixed['parts']],[0,0,0])
        self.assertFalse(artist['skinned'])
        with self.assertRaises(ValueError):body_assets.describe(MODEL,30,'R15')

    @unittest.skipUnless((CAPTURE/'network-schema.json').exists() and MODEL.exists(),'Captured rig/model required')
    def test_rigid_korblox_candidate_keeps_rig_and_validates_property_records(self):
        from decode_game_instances import DecoderState,candidate,BuildReader
        from build_game_skin_plan import ref
        from packets.packet_83_03_property import decode as decode_property
        state=DecoderState();state.load_schema(CAPTURE/'network-schema.json')
        own=json.loads((CAPTURE/'own-character-candidates.json').read_text())
        report=json.loads((CAPTURE/'replication-report.json').read_text());original=copy.deepcopy(own)
        avatar={'assets':[{'id':139607718,'assetType':{'id':31}}],
                'scales':{'width':.7,'height':.9,'depth':.85},'playerAvatarType':'R15'}
        records,added,_,rollback=body_preview.construct(state.schema,own,report['own_character_reference'],
            avatar,MODEL.parent,9900000)
        self.assertEqual(own,original);self.assertEqual(len(added),3);self.assertEqual(len(rollback),6)
        self.assertEqual([p['transparency'] for p in added],[0,1,1])
        for record in records:
            if record[0]==0xc2:
                parsed=candidate(record,0,DecoderState(schema=state.schema))
                self.assertEqual(parsed['record_end'],len(record))
                self.assertNotIn(parsed['class'],('Accessory','AnimationConstraint','Motor6D','Humanoid'))
                if parsed['class']=='MeshPart':
                    fields={p['name']:p['value'] for p in parsed['properties']}
                    self.assertEqual(fields['CanCollide'],'False');self.assertEqual(fields['Massless'],'True')
            else:
                # The captured current C3 creation codec uses little-endian
                # primitives. The old upstream reader defaults to big-endian;
                # use the independently parsed current BuildReader adapter.
                # Native property-update acceptance remains a separate test.
                with patch('packets.packet_83_03_property.StreamReader',BuildReader):
                    view=decode_property(record[1:],state,direction='IN')
                self.assertEqual(view.consumed,len(record)-1)
                self.assertFalse(any('Trailing=' in line or 'Truncated=' in line for line in view.detail_lines))
                self.assertTrue(any('Value=1.000000' in line for line in view.detail_lines))
        for change in ({'playerAvatarType':'R6'},{'scales':{'height':float('nan')}},
                       {'scales':{'bodyType':1}}):
            bad={**avatar,**change}
            with self.subTest(change=change),self.assertRaises(ValueError):
                body_preview.construct(state.schema,own,report['own_character_reference'],bad,MODEL.parent,9900000)

if __name__=='__main__':unittest.main()
