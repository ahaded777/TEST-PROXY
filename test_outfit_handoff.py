import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import outfit_handoff as handoff
from xmodz_services import XmodzLocalService


def model(asset_id=101):
    return {'assets': [{'id': asset_id, 'name': 'Hat', 'assetType': {'id': 8}}],
            'playerAvatarType': 'R15', 'scales': {'height': 1},
            'bodyColors': {'headColor': 'aabbcc'}}


class OutfitHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'inventory.json'
        self.state = {'activeUserId': 42, 'localAvatars': {'42': model()},
            'avatarBaselines': {'42': {'avatarModel': model(202)}},
            'metadata': {}, 'purchases': [{'simulation': True, 'id': 101}],
            'privateCredential': 'DO_NOT_EXPORT'}
        self.path.write_text(json.dumps(self.state), encoding='utf-8')
        self.service = XmodzLocalService(self.path, Path(self.temp.name) / 'settings.json')

    def test_cached_report_is_not_live_or_current_platform_verification(self):
        before = self.path.read_bytes()
        report = self.service.outfit_handoff()
        self.assertEqual(report['comparison']['assets'], 'differs')
        self.assertEqual(report['selectedOnlyAssetIds'], [101])
        self.assertEqual(report['referenceOnlyAssetIds'], [202])
        self.assertIn('freshness_unknown', report['referenceSource'])
        self.assertIsNone(report['checkedUtc'])
        for flag in ('ownershipChecked', 'accountAvatarChanged', 'liveCharacterInspected',
                     'liveAppearanceVerified', 'universalLocalOverrideSupported'):
            self.assertFalse(report[flag])
        self.assertEqual(self.path.read_bytes(), before)

    def test_public_refresh_is_one_get_without_cookies_and_preserves_local_state(self):
        before = self.path.read_bytes()
        response = io.BytesIO(json.dumps({'avatarModel': model(303)}).encode())
        with patch('outfit_handoff.urllib.request.urlopen', return_value=response) as request:
            report = self.service.outfit_handoff(refresh_platform=True)
        args, kwargs = request.call_args
        self.assertEqual(request.call_count, 1)
        self.assertEqual(args[0].get_method(), 'GET')
        self.assertEqual(args[0].full_url,
                         'https://avatar.roblox.com/v4/avatar/users/42?selectionTypes=AvatarModel')
        self.assertIsNone(args[0].data)
        self.assertNotIn('Cookie', args[0].headers)
        self.assertEqual(kwargs['timeout'], 10)
        self.assertEqual(report['referenceSource'], 'public_platform_avatar')
        self.assertIsNotNone(report['checkedUtc'])
        self.assertEqual(report['referenceOnlyAssetIds'], [303])
        self.assertFalse(report['liveAppearanceVerified'])
        self.assertEqual(self.path.read_bytes(), before)

    def test_same_asset_ids_do_not_hide_different_scales_or_accessory_adjustments(self):
        reference = model()
        selected = self.state['localAvatars']['42']
        selected['scales']['height'] = 1.1
        selected['assets'][0]['meta'] = {'rotation': [0, 15, 0]}
        report = handoff.build_report(self.state, {'userId': 42,
            'avatarModel': reference, 'checkedUtc': 'test'})
        self.assertEqual(report['selectedOnlyAssetIds'], [])
        self.assertEqual(report['comparison']['assets'], 'differs')
        self.assertEqual(report['comparison']['scales'], 'differs')

    def test_cosmetic_match_ignores_labels_versions_order_and_rgb_hash_prefix(self):
        selected = self.state['localAvatars']['42']
        selected['assets'].append(model(303)['assets'][0])
        reference = copy.deepcopy(selected)
        reference['assets'].reverse()
        reference['assets'][0].update(name='Renamed', currentVersionId=999)
        reference['bodyColors']['headColor'] = '#AABBCC'
        report = handoff.build_report(self.state, {'userId': 42,
            'avatarModel': reference, 'checkedUtc': 'test'})
        self.assertTrue(all(value == 'matches' for value in report['comparison'].values()))
        self.assertFalse(report['liveAppearanceVerified'])

    def test_missing_reference_and_missing_fields_remain_unknown(self):
        self.state.pop('avatarBaselines')
        report = handoff.build_report(self.state)
        self.assertIsNone(report['selectedOnlyAssetIds'])
        self.assertTrue(all(value == 'unknown' for value in report['comparison'].values()))
        report = handoff.build_report(self.state, {'userId': 42,
            'avatarModel': {'assets': []}, 'checkedUtc': 'test'})
        self.assertEqual(report['comparison']['playerAvatarType'], 'unknown')

    def test_existing_lobby_decimal_string_scales_match_public_numeric_scales(self):
        self.state['localAvatars']['42']['scales'] = {'height': '1.0000'}
        report = handoff.build_report(self.state, {'userId': 42,
            'avatarModel': model(), 'checkedUtc': 'test'})
        self.assertEqual(report['comparison']['scales'], 'matches')
        for invalid in (True, 'NaN', 'Infinity', '-1', {}):
            with self.subTest(invalid=invalid):
                self.state['localAvatars']['42']['scales'] = {'height': invalid}
                with self.assertRaises(ValueError):
                    handoff.build_report(self.state)

    def test_account_switch_during_lookup_is_rejected(self):
        def fetch(uid):
            changed = copy.deepcopy(self.state)
            changed['activeUserId'] = 77
            changed['localAvatars']['77'] = model(404)
            self.path.write_text(json.dumps(changed), encoding='utf-8')
            return {'userId': uid, 'avatarModel': model(), 'checkedUtc': 'test'}
        with patch('outfit_handoff.fetch_platform_avatar', side_effect=fetch):
            with self.assertRaisesRegex(ValueError, 'account changed'):
                self.service.outfit_handoff(refresh_platform=True)

    def test_failed_lookup_does_not_relabel_cached_evidence_or_modify_inventory(self):
        before = self.path.read_bytes()
        error = HTTPError('https://avatar.roblox.com', 429, 'limited', {}, None)
        with patch('outfit_handoff.urllib.request.urlopen', side_effect=error):
            with self.assertRaisesRegex(ValueError, 'HTTP 429'):
                self.service.outfit_handoff(refresh_platform=True)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIsNone(self.service.outfit_handoff()['checkedUtc'])

    def test_invalid_or_oversized_response_is_rejected(self):
        for payload in (b'{bad', b'{}', b'[]', b' ' * (handoff.MAX_RESPONSE + 1)):
            with self.subTest(length=len(payload)):
                with patch('outfit_handoff.urllib.request.urlopen', return_value=io.BytesIO(payload)):
                    with self.assertRaises(ValueError):
                        handoff.fetch_platform_avatar(42)

    def test_export_allowlist_excludes_account_data_and_unknown_asset_metadata(self):
        selection = self.state['localAvatars']['42']
        selection['privateCredential'] = 'DO_NOT_EXPORT'
        selection['assets'][0]['cookie'] = 'DO_NOT_EXPORT'
        selection['assets'][0]['meta'] = {'privateCredential': 'DO_NOT_EXPORT',
                                        'rotation': [0, 15, 0], 'order': 2}
        report = handoff.build_report(self.state)
        destination = Path(self.temp.name) / 'handoff.json'
        handoff.write_report(destination, report, self.path)
        payload = destination.read_text(encoding='utf-8')
        self.assertNotIn('DO_NOT_EXPORT', payload)
        self.assertNotIn('purchases', payload)
        self.assertEqual(json.loads(payload)['selectedAvatar']['assets'][0]['meta']['rotation'], [0, 15, 0])
        text_path = destination.with_suffix('.txt')
        handoff.write_report(text_path, report, self.path)
        self.assertIn('does not apply an outfit', text_path.read_text(encoding='utf-8'))

    def test_invalid_account_and_overwriting_inventory_are_rejected(self):
        for identifier in (True, -1, '42/path', 0, 2**53):
            with self.subTest(identifier=identifier):
                with self.assertRaises(ValueError):
                    handoff._identifier(identifier)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'other than the local inventory'):
            handoff.write_report(self.path, handoff.build_report(self.state), self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_corrupt_inventory_is_rejected_before_a_network_lookup(self):
        for invalid in ([], {'activeUserId': 42, 'localAvatars': []}):
            with self.subTest(invalid=invalid):
                self.path.write_text(json.dumps(invalid), encoding='utf-8')
                with patch('outfit_handoff.fetch_platform_avatar') as fetch:
                    with self.assertRaises(ValueError):
                        self.service.outfit_handoff(refresh_platform=True)
                fetch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
