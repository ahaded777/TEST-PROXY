"""Tests for r6_avatar_builder.py and XMODZ R6 pipeline integration."""
import copy
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import prepare_owned_game_preview as owned_preview
import r6_avatar_builder as r6_builder
from xmodz_services import XmodzLocalService

ROOT = Path(__file__).resolve().parent
MODELS_DIR = ROOT / 'diagnostics/avatar-models'
IShowSpeed_ASSETS = [
    {'id': 132241549021858, 'name': 'IShowSpeed Egg - Korpus', 'assetType': {'id': 27}},
    {'id': 106428480850027, 'name': 'IShowSpeed Egg - Prawa ręka', 'assetType': {'id': 28}},
    {'id': 107423192013588, 'name': 'IShowSpeed Egg - Głowa dynamiczna', 'assetType': {'id': 79}},
    {'id': 105655606312055, 'name': 'IShowSpeed Egg - Lewa ręka', 'assetType': {'id': 29}},
    {'id': 88385984129539, 'name': 'IShowSpeed Egg - Lewa noga', 'assetType': {'id': 30}},
    {'id': 114441467506475, 'name': 'IShowSpeed Egg - Prawa noga', 'assetType': {'id': 31}},
    {'id': 115599079492075, 'name': 'Black Rinnegan Wicked Gun Rifle', 'assetType': {'id': 46}},
]


def _write_r6_mesh_rbxm(path, body_part, mesh_id, overlay_id='', base_id=''):
    path.write_text(
        '<roblox version="4">'
        '<Item class="Folder"><Properties><string name="Name">R6</string></Properties>'
        '<Item class="CharacterMesh"><Properties>'
        f'<token name="BodyPart">{body_part}</token>'
        f'<Content name="MeshId"><url>{mesh_id}</url></Content>'
        f'<Content name="BaseTextureId"><url>{base_id}</url></Content>'
        f'<Content name="OverlayTextureId"><url>{overlay_id}</url></Content>'
        '</Properties></Item></Item></roblox>',
        encoding='utf-8',
    )


class R6AvatarBuilderTests(unittest.TestCase):
    def test_normal_r6_outfit_builds_valid_six_part_rig_and_character_meshes(self):
        with tempfile.TemporaryDirectory() as directory:
            models = Path(directory)
            _write_r6_mesh_rbxm(models / '27001.rbxm', 1, 'rbxassetid://9001', overlay_id='rbxassetid://9002')
            _write_r6_mesh_rbxm(models / '31001.rbxm', 5, 'rbxassetid://101851696', overlay_id='rbxassetid://101851254')
            outfit = {
                'playerAvatarType': 'R6',
                'assets': [
                    {'id': 17001, 'name': 'Classic Head', 'assetType': {'id': 17}},
                    {'id': 18001, 'name': 'Smile Face', 'assetType': {'id': 18}},
                    {'id': 11001, 'name': 'Blue Shirt', 'assetType': {'id': 11}},
                    {'id': 12001, 'name': 'Black Pants', 'assetType': {'id': 12}},
                    {'id': 2001, 'name': 'Pizza TShirt', 'assetType': {'id': 2}},
                    {'id': 27001, 'name': 'R6 Torso', 'assetType': {'id': 27}},
                    {'id': 31001, 'name': 'R6 Right Leg', 'assetType': {'id': 31}},
                ],
                'bodyColors': {'headColor': 'f5cd30', 'torsoColor': '0d69ac'},
                'scales': {'height': 1.0, 'width': 1.0, 'head': 1.0},
            }
            snapshot = copy.deepcopy(outfit)
            res = r6_builder.build_r6_character(outfit, model_root=models)
            self.assertEqual(outfit, snapshot)
            self.assertTrue(res['valid_r6_rig'])
            self.assertEqual(res['rig_type'], 'R6')
            self.assertEqual([p['name'] for p in res['parts']], list(r6_builder.R6_ALL_PARTS))
            self.assertEqual(len(res['joints']), 6)
            self.assertEqual(res['incompatible_assets'], [])
            self.assertEqual(len(res['character_meshes']), 2)
            self.assertEqual(res['clothing'], {'shirt': 11001, 'pants': 12001, 'tshirt': 2001})
            self.assertEqual(res['face'], 18001)
            self.assertEqual(res['description']['properties']['Head'], 17001)
            self.assertEqual(res['description']['properties']['Face'], 18001)
            self.assertEqual(res['description']['properties']['Shirt'], 11001)
            self.assertEqual(res['description']['properties']['Pants'], 12001)
            self.assertEqual(res['description']['properties']['GraphicTShirt'], 2001)
            self.assertEqual(res['description']['colors']['HeadColor'], [245, 205, 48])
            self.assertTrue(res['ready_for_controlled_experience'])

    def test_compatible_accessories_preserve_adjustments_on_r6(self):
        outfit = {
            'playerAvatarType': 'R6',
            'assets': [
                {'id': 11001, 'name': 'Shirt', 'assetType': {'id': 11}},
                {'id': 12001, 'name': 'Pants', 'assetType': {'id': 12}},
                {'id': 8001, 'name': 'Red Beanie', 'assetType': {'id': 8}, 'meta': {'version': 1, 'position': [0, 0.1, 0], 'scale': [1.05, 1.05, 1.05]}},
                {'id': 46001, 'name': 'Back Sword', 'assetType': {'id': 46}},
            ],
        }
        res = r6_builder.build_r6_character(outfit)
        self.assertTrue(res['valid_r6_rig'])
        self.assertEqual(res['incompatible_assets'], [])
        self.assertEqual([a['AssetId'] for a in res['accessories']], [8001, 46001])
        self.assertEqual(res['accessories'][0]['Position'], [0.0, 0.1, 0.0])
        self.assertEqual(res['accessories'][0]['Scale'], [1.05, 1.05, 1.05])

    def test_r15_only_assets_are_filtered_cleanly_while_preserving_original_data(self):
        with tempfile.TemporaryDirectory() as directory:
            models = Path(directory)
            # R15-only limb with empty R6 folder, and a WrapLayer accessory
            (models / '28001.rbxm').write_text(
                '<roblox version="4"><Item class="Folder"><Properties><string name="Name">R6</string></Properties></Item></roblox>',
                encoding='utf-8',
            )
            (models / '41001.rbxm').write_text(
                '<roblox version="4"><Item class="Part"><Properties><string name="Name">Handle</string></Properties>'
                '<Item class="WrapLayer"><Properties><string name="Name">WrapLayer</string></Properties></Item>'
                '</Item></roblox>',
                encoding='utf-8',
            )
            outfit = {
                'playerAvatarType': 'R15',
                'assets': [
                    {'id': 79001, 'name': 'Dynamic Head', 'assetType': {'id': 79}},
                    {'id': 28001, 'name': 'R15 Arm', 'assetType': {'id': 28}},
                    {'id': 67001, 'name': 'Layered Jacket', 'assetType': {'id': 67}, 'meta': {'order': 1}},
                    {'id': 41001, 'name': 'Layered Hair', 'assetType': {'id': 41}},
                    {'id': 53001, 'name': 'R15 Run Pack', 'assetType': {'id': 53}},
                    {'id': 11001, 'name': 'Classic Shirt', 'assetType': {'id': 11}},
                    {'id': 8001, 'name': 'Rigid Hat', 'assetType': {'id': 8}},
                ],
                'scales': {'height': 1.0, 'bodyType': 0.5, 'proportion': 0.3},
            }
            original = copy.deepcopy(outfit)
            res = r6_builder.build_r6_character(outfit, model_root=models)
            self.assertEqual(outfit, original)
            self.assertTrue(res['valid_r6_rig'])
            self.assertTrue(res['ready_for_controlled_experience'])
            self.assertEqual({x['asset_id'] for x in res['applied_assets']}, {11001, 8001})
            self.assertEqual({x['asset_id'] for x in res['incompatible_assets']}, {79001, 28001, 67001, 41001, 53001})
            self.assertEqual(set(res['omitted_scales']), {'bodyType', 'proportion'})

    @unittest.skipUnless(all((MODELS_DIR / f"{a['id']}.rbxm").exists() for a in IShowSpeed_ASSETS[:6]), 'Cached IShowSpeed Egg models required')
    def test_ishowspeed_egg_outfit_filters_r15_only_body_and_keeps_rigid_rifle(self):
        outfit = {
            'playerAvatarType': 'R15',
            'assets': copy.deepcopy(IShowSpeed_ASSETS),
            'bodyColors': {'headColor': 'f6f6f6', 'torsoColor': 'f6f6f6'},
        }
        res = r6_builder.build_r6_character(outfit, model_root=MODELS_DIR)
        self.assertTrue(res['valid_r6_rig'])
        self.assertTrue(res['ready_for_controlled_experience'])
        self.assertEqual([a['asset_id'] for a in res['applied_assets']], [115599079492075])
        self.assertEqual(
            {a['asset_id'] for a in res['incompatible_assets']},
            {132241549021858, 106428480850027, 107423192013588, 105655606312055, 88385984129539, 114441467506475},
        )

    def test_controlled_experience_export_and_xmodz_pipeline_integration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inv_path = root / 'local-inventory.json'
            inv_path.write_text(json.dumps({
                'activeUserId': 7,
                'metadata': {},
                'purchases': [],
                'localAvatars': {
                    '7': {
                        'playerAvatarType': 'R6',
                        'assets': [
                            {'id': 11001, 'assetType': {'id': 11}},
                            {'id': 67001, 'assetType': {'id': 67}, 'meta': {'order': 1}},
                            {'id': 8001, 'assetType': {'id': 8}},
                        ],
                        'bodyColors': {'headColor': 'ffffff'},
                        'scales': {'height': 1.0, 'bodyType': 0.25},
                    }
                },
            }), encoding='utf-8')
            service = XmodzLocalService(inventory_path=inv_path)
            r6_summary = service.build_r6_avatar()
            self.assertTrue(r6_summary['valid_r6_rig'])
            self.assertEqual([x['asset_id'] for x in r6_summary['incompatible_assets']], [67001])

            place_path = root / 'R6LiveExperience.rbxlx'
            exported = service.export_r6_experience(place_path)
            self.assertTrue(exported['valid_r6_rig'])
            self.assertFalse(exported['account_writes'])
            tree = ET.parse(place_path)
            server_src = tree.find('.//Item[@class="Script"]/Properties/ProtectedString').text
            self.assertIn('CreateHumanoidModelFromDescriptionAsync', server_src)
            self.assertIn('Enum.HumanoidRigType.R6', server_src)
            cam_src = tree.find('.//Item[@class="LocalScript"]/Properties/ProtectedString').text
            self.assertIn('CameraSubject', cam_src)
            spec = json.loads(tree.find('.//Item[@class="StringValue"]/Properties/string[@name="Value"]').text)
            self.assertEqual(spec['rigType'], 'R6')
            self.assertEqual([a['AssetId'] for a in spec['description']['accessories']], [8001])

            # prepare_owned_game_preview automatically adapts R6 + layered selections
            state = json.loads(inv_path.read_text())
            cfg, _ = owned_preview.config_from_state(state, root)
            self.assertEqual(cfg['rig'], 'R6')
            self.assertEqual([a['AssetId'] for a in cfg['description']['accessories']], [8001])


if __name__ == '__main__':
    unittest.main()
