import os
import json
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from pathlib import Path

import local_headshots
from local_inventory import LocalInventory
from xmodz_services import XmodzLocalService


class XmodzLocalServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'inventory.json'
        self.settings_path=Path(self.temp.name)/'settings.json'
        inventory=LocalInventory(self.path)
        inventory.data.update(activeUserId=42,previewBalance=100,
            avatarBaselines={'42':{'avatarModel':{'assets':[],'playerAvatarType':'R15',
                'scales':{'height':1},'bodyColors':{}}}},
            metadata={
                'hat':{'id':101,'name':'Test Hat','itemType':'Asset','assetTypeId':8,
                    'collectibleItemId':'hat','price':25},
                'emote':{'id':202,'name':'Test Emote','itemType':'Asset','assetTypeId':61,
                    'collectibleItemId':'emote','price':10},
            })
        inventory.save()
        self.service=XmodzLocalService(self.path, self.settings_path)

    def test_catalog_search_filters_cached_items(self):
        rows=self.service.catalog_items('hat')
        self.assertEqual([row['id'] for row in rows],[101])
        self.assertEqual(self.service.catalog_items(category='EmoteAnimation')[0]['id'],202)

    def test_local_purchase_updates_only_simulated_balance_and_history(self):
        result=self.service.purchase_local('hat')
        self.assertTrue(result['simulation'])
        self.assertEqual(result['price'],25)
        self.assertEqual(self.service.preview_balance(),75)
        self.assertTrue(self.service.purchase_history()[0]['simulation'])

    def test_purchase_without_known_price_is_rejected_without_balance_change(self):
        self.service.inventory.data['metadata']['hat'].pop('price')
        self.service.inventory.save()
        self.service.refresh()
        with self.assertRaisesRegex(ValueError, 'no verified local price'):
            self.service.purchase_local('hat')
        self.assertEqual(self.service.preview_balance(), 100)
        self.assertEqual(self.service.purchase_history(), [])

    def test_profile_scoped_actions_require_an_observed_user(self):
        self.service.inventory.data['activeUserId'] = None
        self.service.inventory.save()
        self.service.refresh()
        with self.assertRaisesRegex(ValueError, 'wait for authenticated account traffic'):
            self.service.purchase_local('hat')
        with self.assertRaisesRegex(ValueError, 'wait for authenticated account traffic'):
            self.service.save_outfit('No account')

    def test_avatar_edit_and_outfit_snapshot_restore(self):
        self.service.equip_item('hat')
        outfit=self.service.save_outfit('Test Look')
        outfit_id=outfit['outfitId']
        self.service.remove_item(101)
        self.assertEqual(self.service.avatar()['assets'],[])
        self.service.wear_outfit(outfit_id)
        self.assertEqual(self.service.avatar()['assets'][0]['id'],101)
        self.service.rename_outfit(outfit_id,'Renamed Look')
        self.assertEqual(self.service.outfits()[0]['name'],'Renamed Look')
        self.service.delete_outfit(outfit_id)
        self.assertEqual(self.service.outfits(),[])

    def test_emote_slot_and_body_color_validation(self):
        self.service.set_emote_slot(2,202)
        self.assertEqual(self.service.emotes()[0]['position'],2)
        with self.assertRaisesRegex(ValueError,'six hexadecimal'):
            self.service.set_body_color('oops')
        self.service.set_body_color('#AABBCC')
        self.assertEqual(self.service.avatar()['bodyColors']['headColor'],'aabbcc')

    def test_avatar_configuration_export_import_round_trip_is_model_only(self):
        self.service.equip_item('hat')
        exported = Path(self.temp.name) / 'avatar.json'
        self.service.export_avatar(exported)
        self.service.remove_item(101)
        original_balance = self.service.preview_balance()
        self.service.import_avatar(exported)
        self.assertEqual(self.service.avatar()['assets'][0]['id'], 101)
        self.assertEqual(self.service.preview_balance(), original_balance)
        payload = exported.read_text(encoding='utf-8')
        self.assertNotIn('activeUserId', payload)
        self.assertNotIn('previewBalance', payload)

    def test_avatar_import_rejects_unsupported_or_malformed_files(self):
        malformed = Path(self.temp.name) / 'bad.json'
        malformed.write_text('{bad json', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'not valid UTF-8 JSON'):
            self.service.import_avatar(malformed)
        malformed.write_text('{"format":"other","version":1}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Unsupported XMODZ'):
            self.service.import_avatar(malformed)

    def test_studio_preview_export_is_guarded_and_contains_no_account_state(self):
        self.service.equip_item('hat')
        avatar = self.service.inventory.data['localAvatars']['42']
        avatar['privateField'] = 'must not leave the local app'
        avatar['assets'][0]['debugCredential'] = 'must not leave the local app'
        avatar['assets'][0]['meta'] = {'version': 1, 'privateMeta': 'must not leave the local app'}
        self.service.inventory.save()
        target = Path(self.temp.name) / 'studio-preview.rbxlx'
        result = self.service.export_studio_preview(target)
        tree = ET.parse(target)
        source = tree.find('.//Item[@class="Script"]/Properties/ProtectedString').text
        value = tree.find('.//Item[@class="StringValue"]/Properties/string[@name="Value"]').text
        fixture = json.loads(value)
        self.assertEqual(result['cases'], 1)
        self.assertEqual(fixture['npc_recreations'], 1)
        self.assertEqual(fixture['cases'][0]['rigs'], ['R15'])
        self.assertFalse(fixture['account_writes'])
        self.assertFalse(fixture['proxy_transport_tested'])
        self.assertFalse(result['account_writes'])
        self.assertIn('if not RunService:IsStudio()', source)
        self.assertNotIn('MarketplaceService', source)
        self.assertNotIn('activeUserId', value)
        self.assertNotIn('previewBalance', value)
        self.assertNotIn('privateField', value)
        self.assertNotIn('debugCredential', value)
        self.assertNotIn('privateMeta', value)
        self.assertNotIn('Test Hat', value)

    def test_studio_preview_export_uses_selected_r6_rig(self):
        self.service.inventory.data.setdefault('localAvatars', {})['42'] = {
            'playerAvatarType': 'R6', 'assets': [{'id': 101, 'assetType': {'id': 8}}],
            'bodyColors': {'headColor': 'ffffff'}, 'scales': {}}
        self.service.inventory.save()
        self.service.refresh()
        target = Path(self.temp.name) / 'studio-r6-preview.rbxlx'
        self.service.export_studio_preview(target)
        tree = ET.parse(target)
        value = tree.find('.//Item[@class="StringValue"]/Properties/string[@name="Value"]').text
        self.assertEqual(json.loads(value)['cases'][0]['rigs'], ['R6'])

    def test_player_installation_setting_persists_and_can_return_to_auto_detection(self):
        with patch.dict('os.environ', {'LOCALAPPDATA': self.temp.name}, clear=True):
            install = Path(self.temp.name) / 'Roblox version'
            install.mkdir()
            executable = install / 'RobloxPlayerBeta.exe'
            executable.write_bytes(b'player fixture')
            saved = self.service.set_player_installation(str(install))
            self.assertEqual(Path(saved['path']), executable.resolve())
            self.assertEqual(saved['source'], 'Saved setting')
            reloaded = XmodzLocalService(self.path, self.settings_path)
            self.assertEqual(reloaded.player_installation()['path'], str(executable.resolve()))
            self.assertEqual(Path(os.environ['XMODZ_ROBLOX_PLAYER']), executable.resolve())
            reset = self.service.set_player_installation('')
            self.assertEqual(reset['source'], 'Auto-detect')
            self.assertFalse(reset['valid'])

    def test_invalid_player_installation_does_not_overwrite_settings(self):
        with patch.dict('os.environ', {'LOCALAPPDATA': self.temp.name}, clear=True):
            self.settings_path.write_text('{"version":1,"robloxPlayerPath":"keep"}', encoding='utf-8')
            before = self.settings_path.read_text(encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'existing RobloxPlayerBeta.exe'):
                self.service.set_player_installation(str(Path(self.temp.name) / 'missing.exe'))
            self.assertEqual(self.settings_path.read_text(encoding='utf-8'), before)

    def test_local_headshot_preview_setting_persists_and_wakes_renderer(self):
        root = Path(self.temp.name) / 'diagnostics'
        config = root / 'local-headshots.json'
        inventory_before = self.path.read_bytes()
        root.mkdir(parents=True)
        config.write_text('{"customNote":"keep","enabled":false}', encoding='utf-8')
        with patch.object(local_headshots, 'ROOT', root), \
             patch.object(local_headshots, 'selection_changed') as wake, \
             patch.object(local_headshots, 'start_worker') as start:
            self.assertFalse(self.service.local_headshot_preview_enabled())
            self.assertTrue(self.service.set_local_headshot_preview(True))
            self.assertEqual(json.loads(config.read_text(encoding='utf-8')),
                {'customNote':'keep','enabled':True,'framing':'bust'})
            wake.assert_called_once_with()
            start.assert_called_once_with()
            self.assertFalse(self.service.set_local_headshot_preview(False))
            self.assertEqual(json.loads(config.read_text(encoding='utf-8'))['enabled'], False)
            self.assertEqual(wake.call_count, 2)
            start.assert_called_once_with()
            self.assertEqual(self.path.read_bytes(), inventory_before)

    def test_local_headshot_preview_setting_rejects_non_boolean(self):
        with self.assertRaisesRegex(ValueError, 'Choose whether'):
            self.service.set_local_headshot_preview(1)


if __name__=='__main__':unittest.main()
