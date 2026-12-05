"""Tests for universal character-architecture detection and route selection."""
import json
import unittest
from pathlib import Path

import universal_avatar_router as router

ROOT = Path(__file__).resolve().parent
R15_CAPTURE = ROOT / 'diagnostics/game-udp/20261204-190629_9f7ee95b'
BIKES_CAPTURE_1 = ROOT / 'diagnostics/game-udp/20261204-192538_123c8ae3'
BIKES_CAPTURE_2 = ROOT / 'diagnostics/game-udp/20261204-195307_48c5caf4'
CUSTOM_CAPTURE = ROOT / 'diagnostics/game-udp/20261204-022757_0f11c269'

SAMPLE_MODEL = {
    'playerAvatarType': 'R15',
    'assets': [
        {'id': 115599079492075, 'name': 'Black Rinnegan Wicked Gun Rifle', 'assetType': {'id': 46}},
        {'id': 107423192013588, 'name': 'Dynamic Head', 'assetType': {'id': 79}},
        {'id': 11001, 'name': 'Classic Shirt', 'assetType': {'id': 11}},
    ],
    'bodyColors': {'headColor': 'f6f6f6'},
}


class UniversalAvatarRouterTests(unittest.TestCase):
    def test_detects_r6_npc_and_slim_architectures_and_routes_honestly(self):
        r6_own = [
            {'reference': f'p:{i}', 'parent': 'p:0', 'class': 'Part', 'name': f"'{n}'"}
            for i, n in enumerate(('Head', 'Torso', 'Left Arm', 'Right Arm', 'Left Leg', 'Right Leg'), 1)
        ] + [{'reference': 'p:99', 'parent': 'p:2', 'class': 'Motor6D', 'name': "'Neck'"}]
        arch = router.detect_character_architecture(r6_own, r6_own, 'p:0')
        self.assertEqual(arch['architecture'], 'StandardR6')

        third_party = router.select_supported_route(SAMPLE_MODEL, arch, controlled_experience=False)
        self.assertFalse(third_party['supported_for_local_visual'])
        self.assertFalse(third_party['replicated_to_other_players'])
        self.assertTrue(third_party['cosmetic_preview_available'])
        self.assertEqual(third_party['r6_preview']['clothing']['shirt'], 11001)

        controlled = router.select_supported_route(SAMPLE_MODEL, arch, controlled_experience=True)
        self.assertTrue(controlled['supported_for_local_visual'])
        self.assertEqual(controlled['selected_method'], 'controlled_client_cosmetic_overlay')
        self.assertEqual(controlled['adapter_target'], 'r6')

        slim_only = router.detect_character_architecture(
            [{'reference': 'p:1', 'parent': 'p:0', 'class': 'Humanoid'}],
            [{'reference': 'p:1', 'parent': 'p:0', 'class': 'Humanoid'}],
            'p:0',
            stream_tags={'8d': 120},
        )
        self.assertEqual(slim_only['architecture'], 'SlimReplication')
        slim_tp = router.select_supported_route(SAMPLE_MODEL, slim_only, controlled_experience=False)
        self.assertFalse(slim_tp['supported_for_local_visual'])
        slim_ctrl = router.select_supported_route(SAMPLE_MODEL, slim_only, controlled_experience=True)
        self.assertEqual(slim_ctrl['adapter_target'], 'slim_lod')

    @unittest.skipUnless(
        R15_CAPTURE.exists() and BIKES_CAPTURE_1.exists() and BIKES_CAPTURE_2.exists() and CUSTOM_CAPTURE.exists(),
        'Recorded third-party game captures required',
    )
    def test_real_captured_third_party_games_classify_and_route_accurately(self):
        r15 = router.analyze_capture(R15_CAPTURE, SAMPLE_MODEL)
        self.assertEqual(r15['arch_info']['architecture'], 'StandardR15')
        self.assertTrue(r15['route']['supported_for_local_visual'])

        for bikes_cap in (BIKES_CAPTURE_1, BIKES_CAPTURE_2):
            bikes = router.analyze_capture(bikes_cap, SAMPLE_MODEL)
            self.assertEqual(bikes['arch_info']['architecture'], 'BotSkinsExternalRig')
            self.assertTrue(bikes['arch_info']['uses_0x8d_slim'])
            self.assertEqual(bikes['arch_info']['external_rig_models'][0]['joint_mode'], 'AnimationConstraint')
            self.assertFalse(bikes['route']['supported_for_local_visual'])

            bikes_ctrl = router.analyze_capture(bikes_cap, SAMPLE_MODEL, controlled_experience=True)
            self.assertTrue(bikes_ctrl['route']['supported_for_local_visual'])
            self.assertEqual(bikes_ctrl['route']['adapter_target'], 'custom_animation_constraint')

        custom = router.analyze_capture(CUSTOM_CAPTURE, SAMPLE_MODEL)
        self.assertEqual(custom['arch_info']['architecture'], 'AnimationConstraintCustomRig')
        self.assertFalse(custom['route']['supported_for_local_visual'])


if __name__ == '__main__':
    unittest.main()
