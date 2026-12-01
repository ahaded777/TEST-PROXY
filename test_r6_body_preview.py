import copy
import unittest
from unittest.mock import patch
from pathlib import Path
from body_preview import construct_r6
from body_assets import R6_ENUM,BODY_TYPES
from test_body_assets import CAPTURE,MODEL
from decode_game_instances import DecoderState,candidate


@unittest.skipUnless((CAPTURE/'network-schema.json').exists(),'Captured common schema required')
class R6BodyPreviewTests(unittest.TestCase):
    def setUp(self):
        self.state=DecoderState();self.state.load_schema(CAPTURE/'network-schema.json')
        self.root='p:0x00000001'
        self.own=[{'class':'Part','name':repr(name),'reference':f'p:0x{i:08X}','parent':self.root,
            'instance_id':i,'properties':[]} for i,name in enumerate(('Head','Torso','Right Arm','Left Arm','Right Leg','Left Leg'),2)]

    def test_every_r6_body_slot_uses_character_mesh_with_preserved_content_and_parent(self):
        original=copy.deepcopy(self.own)
        def manifest(path,kind,rig):
            return {'slot':BODY_TYPES[kind],'character_mesh':{'BodyPart':R6_ENUM[kind],
                'MeshContent':f'rbxassetid://{1000+kind}','BaseTextureContent':'',
                'OverlayTextureContent':f'rbxassetid://{2000+kind}'}}
        for kinds in ((27,),(28,),(29,),(30,),(31,),(27,28,29,30,31)):
            avatar={'playerAvatarType':'R6','assets':[{'id':1000+k,'assetType':{'id':k}} for k in kinds]}
            with self.subTest(kinds=kinds),patch('body_preview.describe',side_effect=manifest):
                records,added,_,rollback=construct_r6(self.state.schema,self.own,self.root,avatar,MODEL.parent,9900000)
                self.assertEqual(len(records),len(kinds));self.assertEqual(rollback,[])
                self.assertTrue(all(p['rollback_requires_character_recreation'] for p in added))
                for record,kind in zip(records,kinds):
                    result=candidate(record,0,DecoderState(schema=self.state.schema))
                    self.assertEqual(result['class'],'CharacterMesh');self.assertEqual(result['parent'],self.root)
                    self.assertEqual(result['record_end'],len(record))
                    props={p['name']:p for p in result['properties']}
                    self.assertEqual(props['BodyPart']['encoded_hex'],bytes([R6_ENUM[kind]]).hex())
                    self.assertEqual(props['MeshContent']['value']['uri'],f'rbxassetid://{1000+kind}')
                    self.assertEqual(props['OverlayTextureContent']['value']['uri'],f'rbxassetid://{2000+kind}')
        self.assertEqual(self.own,original)

    @unittest.skipUnless(MODEL.exists(),'Cached Korblox model required')
    def test_korblox_r6_constructor_preserves_real_overlay_and_rejects_existing_slot(self):
        avatar={'playerAvatarType':'R6','assets':[{'id':139607718,'assetType':{'id':31}}]}
        records,_,_,_=construct_r6(self.state.schema,self.own,self.root,avatar,MODEL.parent,9900000)
        result=candidate(records[0],0,DecoderState(schema=self.state.schema))
        props={p['name']:p['value'] for p in result['properties']}
        self.assertEqual(props['MeshContent']['uri'],'rbxassetid://101851696')
        self.assertEqual(props['OverlayTextureContent']['uri'],'rbxassetid://101851254')
        self.own.append({'class':'CharacterMesh','parent':self.root,'properties':[{'name':'BodyPart','value':'BodyPart=5'}]})
        with self.assertRaisesRegex(ValueError,'replacement/deletion'):
            construct_r6(self.state.schema,self.own,self.root,avatar,MODEL.parent,9900000)

    def test_wrong_rig_and_unsupported_layers_are_rejected_before_construction(self):
        for avatar in ({'playerAvatarType':'R15','assets':[]},
                       {'playerAvatarType':'R6','assets':[{'id':1,'assetType':{'id':66}}]}):
            with self.subTest(avatar=avatar),self.assertRaises(ValueError):
                construct_r6(self.state.schema,self.own,self.root,avatar,MODEL.parent,9900000)

if __name__=='__main__':unittest.main()
