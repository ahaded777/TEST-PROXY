import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from studio_avatar_fixture import description,fixture,place,ROOT,add_cached_body_cases
from test_body_assets import MODEL


class StudioAvatarFixtureTests(unittest.TestCase):
    def test_all_body_slots_and_both_head_formats_project_to_engine_properties(self):
        for head in (17,79):
            model={'assets':[{'id':1000+k,'assetType':{'id':k}} for k in (head,27,28,29,30,31)]}
            spec=description(model)
            self.assertEqual(spec['unsupported'],[])
            self.assertEqual(spec['properties'],{'Head':1000+head,'Torso':1027,'RightArm':1028,'LeftArm':1029,'LeftLeg':1030,'RightLeg':1031})
            data=fixture(model,'synthetic')
            self.assertEqual(len(data['cases']),7)
            self.assertTrue(all(c['rigs']==['R15','R6'] for c in data['cases']))

    def test_full_avatar_clothes_colors_scales_and_layer_order_are_preserved(self):
        model={'assets':[{'id':1,'assetType':{'id':31}},{'id':2,'assetType':{'id':11}},
            {'id':3,'assetType':{'id':12}},{'id':4,'assetType':{'id':41}},
            {'id':5,'assetType':{'id':66},'meta':{'order':4,'puffiness':.25}},
            {'id':6,'assetType':{'id':53}}],
            'bodyColors':{'rightLegColor':'#FFFFEF'},'scales':{'height':'.9','width':'.7','head':'.95','depth':'.85','bodyType':'0','proportion':'1'}}
        data=description(model)
        self.assertEqual(data['colors']['RightLegColor'],[255,255,239])
        self.assertEqual(data['properties']['HeightScale'],.9)
        self.assertEqual(data['properties']['RunAnimation'],6)
        self.assertEqual(data['accessories'],[{'AssetId':4,'AccessoryType':'Hair'},
            {'AssetId':5,'AccessoryType':'Pants','IsLayered':True,'Order':4,'Puffiness':.25}])
        self.assertEqual(data['unsupported'],[])

    def test_unknown_types_are_reported_and_known_adjustments_are_projected(self):
        spec=description({'assets':[{'id':1,'assetType':{'id':999}},
            {'id':2,'assetType':{'id':8},'meta':{'position':[1,2,3]}}]})
        self.assertEqual({r['asset_id'] for r in spec['unsupported']},{1})
        self.assertEqual(spec['accessories'][0]['Position'],[1.,2.,3.])
        for scales in ({'height':float('nan')},{'height':True}):
            with self.assertRaises(ValueError):description({'assets':[],'scales':scales})

    def test_accessory_adjustments_preserve_axes_and_reject_malformed_values(self):
        meta={'position':{'x':.1,'y':.2,'z':.3},'rotation':{'X':0,'Y':15,'Z':0},'scale':[1.1,1,1]}
        spec=description({'assets':[{'id':1,'assetType':{'id':8},'meta':meta}]})
        self.assertEqual(spec['unsupported'],[])
        self.assertEqual(spec['accessories'][0]['Position'],[.1,.2,.3])
        self.assertEqual(spec['accessories'][0]['Rotation'],[0.,15.,0.])
        self.assertEqual(spec['accessories'][0]['Scale'],[1.1,1.,1.])
        for field,value in [('scale',[0,1,1]),('scale',[float('nan'),1,1]),('position',[True,0,0]),
                            ('position',{'x':1,'y':2}),('rotation',[1,2])]:
            with self.subTest(field=field,value=value),self.assertRaises(ValueError):
                description({'assets':[{'id':1,'assetType':{'id':8},'meta':{field:value}}]})

    def test_meta_format_version_is_not_mistaken_for_transform_or_asset_revision(self):
        model={'assets':[{'id':1,'assetType':{'id':41},'meta':{'version':1}}]}
        self.assertEqual(description(model)['unsupported'],[])
        model['assets'][0]['meta']['version']=2
        self.assertTrue(description(model)['unsupported'])
        model={'assets':[{'id':1,'assetType':{'id':79},'meta':{'headShape':3}}]}
        self.assertEqual(description(model)['unsupported'][0]['fields'],['headShape'])

    def test_layered_metadata_is_preserved_for_accessories_outside_clothing_categories(self):
        model={'assets':[{'id':1,'assetType':{'id':41},'meta':{'version':1,'order':13,'puffiness':1}}]}
        spec=description(model,{1:True})
        self.assertEqual(spec['unsupported'],[])
        self.assertEqual(spec['accessories'][0],{'AssetId':1,'AccessoryType':'Hair','IsLayered':True,'Order':13,'Puffiness':1.0})
        rigid=description(model,{1:False})
        self.assertEqual(rigid['accessories'][0],{'AssetId':1,'AccessoryType':'Hair'})
        self.assertEqual(rigid['unsupported'],[]);self.assertTrue(rigid['metadata_notes'])
        self.assertTrue(description(model)['unsupported'])

    def test_cached_cases_are_separate_fixtures_and_keep_rig_limitations_explicit(self):
        original={'assets':[{'id':139607718,'assetType':{'id':31}}]}
        data=fixture(original,'observed_server_avatar')
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);metadata={}
            for kind in (27,28,29,30,31):
                identifier=1000+kind;(root/f'{identifier}.rbxm').write_bytes(b'fixture')
                metadata[str(kind)]={'id':identifier,'assetTypeId':kind}
            def describe(path,kind,rig):
                if rig=='R6' and kind==31:raise ValueError('No matching R6 model')
                return {'parts':[],'skinned':False,'slot':str(kind)}
            with patch('studio_avatar_fixture.describe',side_effect=describe):add_cached_body_cases(data,metadata,root)
        self.assertEqual(data['source_model'],original)
        self.assertEqual(len(data['cases']),8)
        selected=next(c for c in data['cases'] if c['name']=='CachedBody31')
        self.assertEqual(selected['rigs'],['R15']);self.assertIn('R6',selected['unsupported_rigs'])
        self.assertTrue(all(c.get('origin')=='cached_model_local_preview' for c in data['cases'][2:]))
        self.assertEqual(data['cases'][-1]['description']['properties']['RightLeg'],1031)

    def test_exported_place_only_runs_guarded_npc_script_and_contains_no_account_context(self):
        data=fixture({'assets':[{'id':139607718,'assetType':{'id':31}}]},'synthetic')
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'test.rbxlx';place(data,target)
            tree=ET.parse(target)
        source=tree.find('.//Item[@class="Script"]/Properties/ProtectedString').text
        self.assertLess(source.index('if not RunService:IsStudio()'),source.index('CreateHumanoidModelFromDescriptionAsync'))
        for forbidden in ('PromptSaveAvatar','LoadCharacterWith','PostAsync','RequestAsync','AssetTypeVerification.Always','MarketplaceService'):
            self.assertNotIn(forbidden,source)
        value=tree.find('.//Item[@class="StringValue"]/Properties/string[@name="Value"]').text
        self.assertEqual(json.loads(value),data)
        self.assertFalse(data['account_writes']);self.assertFalse(data['ownership_asserted'])
        self.assertNotIn('activeUserId',value);self.assertNotIn('TRAFFIC_SECRET',value)

    @unittest.skipUnless(MODEL.exists(),'Local Korblox model required')
    def test_korblox_studio_simulation_uses_artist_intent_and_preserves_invisible_parts(self):
        data=fixture({'assets':[{'id':139607718,'assetType':{'id':31}}]},'local_preview',MODEL.parent)
        self.assertEqual(data['unavailable_previews'],[])
        self.assertEqual([p['properties']['Transparency'] for p in data['body_previews'][0]['parts']],[0,1,1])
        self.assertEqual(data['npc_recreations'],2)

if __name__=='__main__':unittest.main()
