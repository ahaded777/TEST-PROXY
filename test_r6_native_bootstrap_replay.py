"""Offline regression of the R6 capture that omitted Head and Torso."""
import json
import unittest
import copy
from pathlib import Path
from unittest.mock import patch

import build_game_skin_plan as builder
from decode_game_instances import DecoderState,_decode_ea_packet
from live_accessory_mounts import reference
from r6_avatar_builder import R6_ATTACHMENTS
from collections import Counter

ROOT=Path(__file__).resolve().parent
CAPTURE=ROOT/'diagnostics/game-udp/20261205-162650_4ad71770'
PAIRS=((96849800222415,27),(99893444151857,28),(11646931085,11),(8851462135,8),
       (11646936104,12),(106349182437848,30),(79674049117635,79),(138265875197605,31),
       (119615240551922,29),(77674999891730,42),(88233216369931,43),(117189606399258,46),
       (83425125092836,8),(76906466042026,41),(139363937183522,8),(101162820358805,44))
IDENTITY={'position':[0,0,0],'rotation':[1,0,0,0,1,0,0,0,1]}


@unittest.skipUnless((CAPTURE/'network-schema.json').exists() and
                    all((ROOT/f'diagnostics/avatar-models/{i}.rbxm').exists() for i,_ in PAIRS),
                    'Local authenticated R6 capture and cached problem outfit required')
class R6NativeBootstrapReplayTests(unittest.TestCase):
    def replay(self,respawn=False):
        report=json.loads((CAPTURE/'replication-report.json').read_text())
        rows=json.loads((CAPTURE/'own-character-candidates.json').read_text())
        root=report['own_character_reference']
        parts={r['name'].strip("'\""):r['instance_id'] for r in rows
               if r['class'] in ('Part','MeshPart') and r.get('parent')==root}
        self.assertNotIn('Head',parts);self.assertNotIn('Torso',parts)
        # Missing references are recorded by RootJoint and the server hat weld.
        for cls,joint,part in [('Motor6D',"'RootJoint'",'Torso'),('Weld',"'AccessoryWeld'",'Head')]:
            row=next(r for r in rows if r['class']==cls and r.get('name')==joint)
            parts[part]=int(next(p['value'] for p in row['properties'] if p['name']=='Part1').split('0x')[1],16)
        char=int(root.split('0x')[1],16)
        if respawn:char+=100000;parts={name:identifier+100000 for name,identifier in parts.items()}
        snap={'character_id':char,'parts':parts,'part_classes':{name:'Part' for name in parts},
              'part_sockets':{part:{name:dict(IDENTITY) for name in names} for part,names in R6_ATTACHMENTS.items()},
              'observed_ids':set(parts.values()),'appearance':{},'accessories':{}}
        if respawn:snap.update(scope_verified=True,source_capture=str(CAPTURE.resolve()),capture_character_reference=root)
        avatar={'assets':[{'id':i,'assetType':{'id':kind}} for i,kind in PAIRS],
                'playerAvatarType':'R15','scales':{'head':1,'height':1.05,'width':1,'depth':1}}
        result=builder.build(CAPTURE,avatar,write_output=False,return_plan=True,
                             live_body_mode='r15-0749',clothing_mode='isolated-new-instances',live_socket_snapshot=snap)
        self.assertEqual(result['server_rig_classification']['rig_type'],'R6')
        self.assertEqual(result['unsupported_selected_assets'],[])
        self.assertEqual(len(result['added_accessories']),8)
        self.assertEqual(len(result['replaced_body_parts']),6)
        self.assertEqual(len(result['added_clothing']),2)
        plan=result['prepared_plan'];self.assertFalse(plan['enabled'])
        self.assertEqual(plan['character_reference'],reference(char))
        state=DecoderState();state.load_schema(CAPTURE/'network-schema.json')
        decoded={};errors=Counter()
        for index,payload in enumerate(plan['payloads_hex']):
            _decode_ea_packet(bytes.fromhex(payload),index,state,decoded,errors,None,None,None)
        self.assertEqual(dict(errors),{})
        for accessory in plan['added_accessories']:
            weld=decoded[reference(accessory['instance_ids'][3])]
            target=next(p['value'].split()[0] for p in weld['properties'] if p['name']=='Part1')
            self.assertIn(target,{reference(parts[name]) for name in ('Head','Torso','Right Arm')})
            self.assertNotEqual(target,reference(parts['HumanoidRootPart']))
            # Each accessory arrives together with its Handle and Weld.
            containing=[bytes.fromhex(payload) for payload in plan['payloads_hex']
                        if b'\xe1\x01'+accessory['instance_ids'][0].to_bytes(4,'little') in bytes.fromhex(payload)]
            self.assertEqual(len(containing),1)
            self.assertIn(b'\xe1\x01'+accessory['instance_ids'][3].to_bytes(4,'little'),containing[0])
        return result,snap,avatar

    def test_missing_head_torso_full_problem_outfit(self):self.replay()
    def test_respawn_uses_only_new_body_references(self):self.replay(respawn=True)

    def test_repreparing_same_character_reuses_body_and_avoids_native_id_collisions(self):
        first,snap,avatar=self.replay();previous=first['prepared_plan']
        snap['observed_ids'].update(previous['runtime_details']['instance_ids'])
        snap['observed_ids'].add(9000000)
        plan_path=builder._data_root()/'game-skin-plan.json';original=Path.read_text
        def read(path,*args,**kwargs):
            return json.dumps(previous) if path==plan_path else original(path,*args,**kwargs)
        with patch.object(Path,'read_text',read):
            repeated=builder.build(CAPTURE,avatar,write_output=False,return_plan=True,
                live_body_mode='r15-0749',clothing_mode='isolated-new-instances',live_socket_snapshot=snap)['prepared_plan']
            self.assertEqual(repeated['runtime_details']['instance_ids'],previous['runtime_details']['instance_ids'])
            self.assertEqual(len(repeated['runtime_details']['clothing']),2)
            self.assertTrue(all(min(a['instance_ids'])>9000000 for a in repeated['added_accessories']))
            changed=copy.deepcopy(avatar);changed['scales']['head']=1.2
            rebuilt=builder.build(CAPTURE,changed,write_output=False,return_plan=True,
                live_body_mode='r15-0749',clothing_mode='isolated-new-instances',live_socket_snapshot=snap)['prepared_plan']
            # An old corpse may retain private receive-side instances after a
            # respawn; the new snapshot alone cannot enumerate that namespace.
            previous['runtime_details']['instance_ids'].append(9000050)
            respawn=copy.deepcopy(snap);respawn['character_id']+=100000
            respawn['parts']={name:identifier+100000 for name,identifier in snap['parts'].items()}
            respawn.update(observed_ids=set(respawn['parts'].values()),scope_verified=True,
                           capture_character_reference=previous['character_reference'],source_capture=str(CAPTURE.resolve()))
            fresh=builder.build(CAPTURE,avatar,write_output=False,return_plan=True,
                live_body_mode='r15-0749',clothing_mode='isolated-new-instances',live_socket_snapshot=respawn)['prepared_plan']
            self.assertGreater(fresh['runtime_details']['model_id'],9000050)
        self.assertGreater(rebuilt['runtime_details']['model_id'],9000000)
        deletion=builder.make_delete_instance(previous['runtime_details']['model_id'])
        self.assertTrue(any(deletion in bytes.fromhex(raw) for raw in rebuilt['payloads_hex']))


if __name__=='__main__':unittest.main()
