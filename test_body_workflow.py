import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import build_game_skin_plan as builder
import body_assets
import body_preview
import game_skin_relay
import prepare_game_skin_test
from test_body_assets import CAPTURE,MODEL


class BodyWorkflowTests(unittest.TestCase):
    @unittest.skipUnless(Path('diagnostics/game-udp/20261129-143756_df3c96d5/network-schema.json').exists() and MODEL.exists(),'Native Korblox reference capture/model required')
    def test_body_already_in_native_description_does_not_get_a_duplicate_preview(self):
        result=builder.build(Path('diagnostics/game-udp/20261129-143756_df3c96d5'),
            {'assets':[{'id':139607718,'assetType':{'id':31}}],'playerAvatarType':'R15'},
            write_output=False,return_plan=True,body_preview_mode='rigid-r15')
        self.assertEqual(result['added_body_parts'],[])
        self.assertEqual(result['body_preview']['already_in_captured_description'],[139607718])
        self.assertEqual(result['unsupported_selected_assets'],[])
        # A supported clone inherits native texture state automatically. Check
        # the offline candidate's catalog content separately against a native
        # capture so the clone comparison cannot hide a different raw texture.
        native=json.loads(Path('diagnostics/game-udp/20261129-143756_df3c96d5/own-character-candidates.json').read_text())
        manifest=body_assets.describe(MODEL,31,'R15')
        for part in manifest['parts']:
            rows=[r for r in native if r['class']=='MeshPart' and body_preview.name(r)==part['name']]
            self.assertEqual(len(rows),1)
            props={p['name']:p['value'] for p in rows[0]['properties']}
            for field in ('MeshContent','TextureContent'):
                self.assertEqual(props[field]['uri'],part['properties'][field])

    @unittest.skipUnless((CAPTURE/'network-schema.json').exists(),'Captured schema required')
    def test_account_without_local_selection_uses_real_baseline_without_saving_or_cross_account_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'diagnostics').mkdir()
            model={'assets':[{'id':139607718,'assetType':{'id':31}}],'playerAvatarType':'R15'}
            state={'activeUserId':42,'localAvatars':{'99':{'assets':[]}},'avatarBaselines':{'42':{'avatarModel':model}}}
            path=root/'diagnostics/local-inventory.json';path.write_text(json.dumps(state));before=path.read_bytes()
            with patch.object(builder,'ROOT',root):
                result=builder.build(CAPTURE,write_output=False)
                self.assertEqual(result['avatar_source'],'observed_server_avatar')
                self.assertTrue(any(x['asset_id']==139607718 for x in result['unsupported_selected_assets']))
                self.assertEqual(path.read_bytes(),before)
                state['avatarBaselines']={};path.write_text(json.dumps(state))
                with self.assertRaisesRegex(ValueError,'complete selected or observed'):
                    builder.build(CAPTURE,write_output=False)

    def test_offline_body_mode_cannot_publish_or_arm(self):
        with patch.object(builder,'DecoderState') as decoder:
            with self.assertRaisesRegex(ValueError,'offline only'):
                builder.build('missing',body_preview_mode='rigid-r15')
            decoder.assert_not_called()
        with patch.object(prepare_game_skin_test,'decode_transport') as transport:
            with self.assertRaisesRegex(ValueError,'explicit approval'):
                prepare_game_skin_test.prepare(123,arm=True,body_preview_mode='rigid-r15')
            transport.assert_not_called()

    def test_relay_refuses_body_plan_even_if_enabled_is_changed(self):
        for marker in ({'execution_scope':'offline_body_preview'},
                       {'added_body_parts':[{'asset_id':139607718}]},
                       {'body_preview':{'mode':'rigid-r15'}}):
            with self.subTest(marker=marker),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);(root/'diagnostics').mkdir()
                (root/'diagnostics/game-skin-plan.json').write_text(json.dumps({'enabled':True,**marker}))
                with patch.object(game_skin_relay,'ROOT',root), \
                     patch.object(game_skin_relay,'diagnostics_root',return_value=root/'diagnostics'):
                    relay=game_skin_relay.GameSkinRelay()
                    message=SimpleNamespace(content=b'original packet',from_client=False)
                    self.assertEqual(relay.process(SimpleNamespace(),message),b'original packet')
                    report=json.loads((root/'diagnostics/game-skin-status.json').read_text())
                    self.assertEqual(report['phase'],'body_preview_blocked')
                    self.assertFalse(report['sent']);self.assertFalse(relay.contexts)
                    self.assertFalse(relay.load())

    @unittest.skipUnless((CAPTURE/'network-schema.json').exists() and MODEL.exists(),'Captured schema/model required')
    def test_korblox_workflow_is_offline_and_leaves_live_plan_unchanged(self):
        live=builder.ROOT/'diagnostics/game-skin-plan.json';before=live.read_bytes()
        avatar={'assets':[{'id':139607718,'assetType':{'id':31}}],
                'scales':{'width':.7,'height':.9,'depth':.85},'playerAvatarType':'R15'}
        result=builder.build(CAPTURE,avatar,write_output=False,return_plan=True,body_preview_mode='rigid-r15')
        plan=result['prepared_plan']
        self.assertEqual(len(result['added_body_parts']),3)
        self.assertEqual([p['transparency'] for p in result['added_body_parts']],[0,1,1])
        self.assertEqual(result['unsupported_selected_assets'],[])
        self.assertEqual(result['body_constructor_round_trips_passed'],7)
        self.assertTrue(plan['rollback_payloads_hex'])
        self.assertFalse(plan['enabled']);self.assertEqual(plan['execution_scope'],'offline_body_preview')
        self.assertTrue(result['body_preview']['requires_live_approval'])
        self.assertEqual(live.read_bytes(),before)

    @unittest.skipUnless((CAPTURE/'network-schema.json').exists(),'Captured schema required')
    def test_rigid_torso_arms_and_both_legs_preserve_complete_groups(self):
        from decode_game_instances import DecoderState,candidate
        state=DecoderState();state.load_schema(CAPTURE/'network-schema.json')
        own=json.loads((CAPTURE/'own-character-candidates.json').read_text())
        root=json.loads((CAPTURE/'replication-report.json').read_text())['own_character_reference']
        # Synthetic valid neutral skeleton, with coincident matching joints.
        # Tests the constructor and bindings, not the quality of a catalog mesh.
        original=copy.deepcopy(own)
        for r in own:
            if r['class']=='Attachment':r['properties']=[p for p in r['properties'] if p['name']!='CFrame']
        models={}
        for kind in (27,28,29,30,31):
            parts=[]
            for part_name in body_assets.R15_PARTS[kind]:
                live=next(r for r in own if r['class']=='MeshPart' and body_preview.name(r)==part_name and r['parent']==root)
                attachments={body_preview.name(r):{'position':[0,0,0],'rotation':[1,0,0,0,1,0,0,0,1]}
                    for r in own if r['class']=='Attachment' and r['parent']==live['reference']}
                parts.append({'name':part_name,'primary_anchor':body_assets.PRIMARY_ANCHOR[part_name],
                    'attachments':attachments,'child_classes':['Attachment'],
                    'properties':{'size':[1,1,1],'InitialSize':[1,1,1],'JointOffset':[0,0,0],
                        'MeshContent':'rbxassetid://123','TextureContent':'','Transparency':0}})
            models[kind]={'slot':body_assets.BODY_TYPES[kind],'variant':'R15ArtistIntent','skinned':False,'parts':parts}
        for kinds in ((27,),(28,),(29,),(30,),(31,),(27,28,29,30,31)):
            avatar={'assets':[{'id':1000+k,'assetType':{'id':k}} for k in kinds],'playerAvatarType':'R15'}
            with self.subTest(kinds=kinds),patch.object(body_preview,'describe',side_effect=lambda p,k,r:copy.deepcopy(models[k])):
                records,parts,_,rollback=body_preview.construct(state.schema,own,root,avatar,MODEL.parent,9900000)
                self.assertEqual(len(parts),sum(len(body_assets.R15_PARTS[k]) for k in kinds))
                self.assertEqual(len(rollback),len(parts)*2)
                ids=[]
                for record in records:
                    if record[0]!=0xc2:continue
                    parsed=candidate(record,0,DecoderState(schema=state.schema))
                    self.assertEqual(parsed['record_end'],len(record));ids.append(parsed['instance_id'])
                self.assertEqual(len(set(ids)),len(ids))
        bad=copy.deepcopy(models[27]);bad['parts'][0]['attachments']['RightShoulderRigAttachment']['position']=[5,0,0]
        with patch.object(body_preview,'describe',return_value=bad),self.assertRaisesRegex(ValueError,'skeleton'):
            body_preview.construct(state.schema,own,root,{'assets':[{'id':1,'assetType':{'id':27}}]},MODEL.parent,9900000)
        for variant in ('skinned','surface'):
            bad=copy.deepcopy(models[31])
            if variant=='skinned':bad['skinned']=True
            else:bad['parts'][0]['child_classes'].append('SurfaceAppearance')
            with self.subTest(variant=variant),patch.object(body_preview,'describe',return_value=bad),self.assertRaises(ValueError):
                body_preview.construct(state.schema,own,root,{'assets':[{'id':1,'assetType':{'id':31}}]},MODEL.parent,9900000)
        self.assertEqual(json.loads((CAPTURE/'own-character-candidates.json').read_text()),original)

    def test_rig_detection_rejects_missing_limbs(self):
        names=set().union(*body_assets.R15_PARTS.values())
        rows=[{'parent':'root','class':'MeshPart','name':repr(name)} for name in names]
        self.assertEqual(body_assets.live_rig(rows,'root'),'R15')
        with self.assertRaises(ValueError):body_assets.live_rig([r for r in rows if r['name']!=repr('RightHand')],'root')
        rows=[{'parent':'root','class':'Part','name':repr(n)} for n in ('Head','Torso','Right Arm','Left Arm','Right Leg','Left Leg')]
        self.assertEqual(body_assets.live_rig(rows,'root'),'R6')

if __name__=='__main__':unittest.main()
