"""Tests for cross-rig classification, conversion, and Studio multi-rig fixtures."""
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import avatar_rig_adapter as adapter
import body_assets
import studio_avatar_fixture as fixture_mod
from xmodz_services import XmodzLocalService

ROOT = Path(__file__).resolve().parent
R15_CAPTURE = ROOT / 'diagnostics/game-udp/20261204-190629_9f7ee95b'
SLIM_CAPTURE = ROOT / 'diagnostics/game-udp/20261204-192538_123c8ae3'
CUSTOM_CAPTURE = ROOT / 'diagnostics/game-udp/20261204-022757_0f11c269'
KORBLOX_MODEL = ROOT / 'diagnostics/avatar-models/139607718.rbxm'


class AvatarRigAdapterTests(unittest.TestCase):
    def test_classify_rig_distinguishes_r15_r6_custom_and_slim_shell(self):
        r15_names = [
            'Head', 'UpperTorso', 'LowerTorso', 'LeftUpperArm', 'LeftLowerArm', 'LeftHand',
            'RightUpperArm', 'RightLowerArm', 'RightHand', 'LeftUpperLeg', 'LeftLowerLeg',
            'LeftFoot', 'RightUpperLeg', 'RightLowerLeg', 'RightFoot',
        ]
        r15_rows = [{'reference': f'p:{i}', 'parent': 'p:0', 'class': 'MeshPart', 'name': f"'{n}'"}
                    for i, n in enumerate(r15_names, 1)]
        r15_rows.append({'reference': 'p:99', 'parent': 'p:1', 'class': 'Motor6D', 'name': "'Neck'"})
        r15 = body_assets.classify_rig(r15_rows, 'p:0')
        self.assertEqual(r15['rig_type'], 'R15')
        self.assertEqual(r15['joint_mode'], 'Motor6D')
        self.assertTrue(r15['live_proxy_supported'])

        r6_rows = [{'reference': f'p:{i}', 'parent': 'p:0', 'class': 'Part', 'name': f"'{n}'"}
                   for i, n in enumerate(('Head', 'Torso', 'Left Arm', 'Right Arm', 'Left Leg', 'Right Leg'), 1)]
        r6_rows.append({'reference': 'p:99', 'parent': 'p:2', 'class': 'Motor6D', 'name': "'Neck'"})
        r6 = body_assets.classify_rig(r6_rows, 'p:0')
        self.assertEqual(r6['rig_type'], 'R6')
        self.assertFalse(r6['live_proxy_supported'])

        slim = body_assets.classify_rig([{'reference': 'p:1', 'parent': 'p:0', 'class': 'Humanoid'}], 'p:0')
        self.assertEqual(slim['rig_type'], 'SlimShell')
        self.assertFalse(slim['live_proxy_supported'])

        custom_rows = r15_rows[:13] + [{'reference': 'p:98', 'parent': 'p:1', 'class': 'AnimationConstraint', 'name': "'Neck'"}]
        custom = body_assets.classify_rig(custom_rows, 'p:0')
        self.assertEqual(custom['rig_type'], 'CustomRig')
        self.assertEqual(custom['joint_mode'], 'AnimationConstraint')
        self.assertFalse(custom['live_proxy_supported'])

    @unittest.skipUnless(R15_CAPTURE.exists() and SLIM_CAPTURE.exists() and CUSTOM_CAPTURE.exists(), 'Captured sessions required')
    def test_classify_rig_matches_recorded_captures(self):
        for path, expected_rig, expected_joint, expected_live in (
            (R15_CAPTURE, 'R15', 'Motor6D', True),
            (SLIM_CAPTURE, 'SlimShell', 'None', False),
            (CUSTOM_CAPTURE, 'CustomRig', 'AnimationConstraint', False),
        ):
            own = json.loads((path / 'own-character-candidates.json').read_text())
            root_ref = json.loads((path / 'replication-report.json').read_text())['own_character_reference']
            info = body_assets.classify_rig(own, root_ref)
            self.assertEqual(info['rig_type'], expected_rig)
            self.assertEqual(info['joint_mode'], expected_joint)
            self.assertEqual(info['live_proxy_supported'], expected_live)

    def test_compatibility_matrix_adapts_r15_outfit_to_r6_custom_and_slim(self):
        model = {
            'playerAvatarType': 'R15',
            'assets': [
                {'id': 111301797716236, 'name': 'Dynamic Head', 'assetType': {'id': 79}},
                {'id': 15329581894, 'name': 'Classic Shirt', 'assetType': {'id': 11}},
                {'id': 6913613757, 'name': 'Classic Pants', 'assetType': {'id': 12}},
                {'id': 115599079492075, 'name': 'Back Rifle', 'assetType': {'id': 46}},
                {'id': 80586485332422, 'name': 'Layered Jacket', 'assetType': {'id': 67}, 'meta': {'order': 2}},
            ],
            'bodyColors': {'headColor': 'ffcc99', 'torsoColor': '224466'},
            'scales': {'height': 1.05, 'width': 0.9, 'bodyType': 0.5, 'proportion': 0.25},
        }
        matrix = adapter.build_compatibility_matrix(model)
        self.assertEqual(set(matrix['targets']), {'standard_r15', 'r6', 'custom_animation_constraint', 'slim_lod'})

        r15 = matrix['targets']['standard_r15']
        self.assertEqual(r15['engine_rig'], 'R15')
        self.assertEqual(r15['omitted_assets'], [])
        self.assertTrue(r15['ready_for_engine_description'])
        self.assertEqual(len(r15['description']['accessories']), 2)

        r6 = matrix['targets']['r6']
        self.assertEqual(r6['engine_rig'], 'R6')
        self.assertTrue(r6['ready_for_engine_description'])
        omitted_ids = {item['asset_id'] for item in r6['omitted_assets']}
        self.assertEqual(omitted_ids, {111301797716236, 80586485332422})
        self.assertEqual(set(r6['omitted_scales']), {'bodyType', 'proportion'})
        self.assertEqual([a['AssetId'] for a in r6['description']['accessories']], [115599079492075])
        self.assertEqual(r6['description']['properties']['Shirt'], 15329581894)
        self.assertEqual(r6['description']['properties']['Pants'], 6913613757)

        custom = matrix['targets']['custom_animation_constraint']
        self.assertEqual(custom['joint_mode'], 'AnimationConstraint')
        self.assertTrue(custom['ready_for_engine_description'])

        slim = matrix['targets']['slim_lod']
        self.assertTrue(slim['requires_initial_spawn_only'])
        self.assertTrue(slim['ready_for_engine_description'])

    def test_r6_conversion_resolves_cached_character_mesh_and_omits_r15_only_mesh(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            # Synthetic RBXM XML with both R6 CharacterMesh (RightLeg=5) and an R15-only limb lacking R6
            (root / '3101.rbxm').write_text(
                '<roblox version="4">'
                '<Item class="Folder"><Properties><string name="Name">R6</string></Properties>'
                '<Item class="CharacterMesh"><Properties>'
                '<token name="BodyPart">5</token>'
                '<Content name="MeshId"><url>rbxassetid://101851696</url></Content>'
                '<Content name="BaseTextureId"><url></url></Content>'
                '<Content name="OverlayTextureId"><url>rbxassetid://101851254</url></Content>'
                '</Properties></Item></Item>'
                '</roblox>',
                encoding='utf-8',
            )
            (root / '2801.rbxm').write_text(
                '<roblox version="4"><Item class="Folder"><Properties><string name="Name">R6</string></Properties></Item></roblox>',
                encoding='utf-8',
            )
            model = {
                'playerAvatarType': 'R15',
                'assets': [
                    {'id': 3101, 'name': 'R6-Compatible Right Leg', 'assetType': {'id': 31}},
                    {'id': 2801, 'name': 'R15-Only Right Arm', 'assetType': {'id': 28}},
                ],
            }
            r6 = adapter.adapt_avatar_for_target(model, 'r6', model_root=root)
            self.assertIn(3101, r6['r6_manifests'])
            self.assertEqual(r6['description']['properties']['RightLeg'], 3101)
            self.assertEqual([x['asset_id'] for x in r6['omitted_assets']], [2801])

    def test_multi_rig_studio_fixture_exports_all_four_rig_cases_without_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inv_path = root / 'local-inventory.json'
            inv_path.write_text(json.dumps({
                'activeUserId': 42,
                'metadata': {},
                'purchases': [],
                'localAvatars': {
                    '42': {
                        'playerAvatarType': 'R15',
                        'assets': [
                            {'id': 101, 'assetType': {'id': 8}},
                            {'id': 102, 'assetType': {'id': 67}, 'meta': {'order': 1}},
                        ],
                        'bodyColors': {'headColor': 'ffffff'},
                        'scales': {'height': 1.0},
                    }
                },
            }), encoding='utf-8')
            service = XmodzLocalService(inventory_path=inv_path)
            matrix = service.rig_compatibility_matrix()
            self.assertEqual(len(matrix['targets']), 4)

            place_path = root / 'multi-rig.rbxlx'
            summary = service.export_multi_rig_studio_preview(place_path)
            self.assertEqual(summary['rig_adapter_cases'], 4)
            self.assertFalse(summary['account_writes'])
            tree = ET.parse(place_path)
            source = tree.find('.//Item[@class="Script"]/Properties/ProtectedString').text
            self.assertIn('convertRigToAnimationConstraints', source)
            self.assertIn('rig_adapter_cases', source)
            payload = json.loads(tree.find('.//Item[@class="StringValue"]/Properties/string[@name="Value"]').text)
            self.assertEqual(payload['cases'], [])
            self.assertEqual(len(payload['rig_adapter_cases']), 4)
            self.assertNotIn('activeUserId', json.dumps(payload))


if __name__ == '__main__':
    unittest.main()
