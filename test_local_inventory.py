import json
import tempfile
import threading
import unittest
from pathlib import Path
from local_inventory import LocalInventory


class LocalInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'inventory.json'
        self.inventory = LocalInventory(self.path)
        self.inventory.data['previewBalance']=100
        self.inventory.observe('apis.roblox.com', '/marketplace-items/v1/items/details', {
            'items': [{'id': 123, 'name': 'Test Hat', 'assetType': 8,
                       'itemType': 'Asset', 'collectibleItemId': 'test-collectible',
                       'price': 25}]})
        self.inventory.record('/marketplace-sales/v1/item/test-collectible/purchase-item', {'expectedPurchaserId': 42})

    def test_purchase_appears_only_for_matching_account_and_category(self):
        original = {'data': [], 'nextPageCursor': None, 'previousPageCursor': None}
        result = self.inventory.merge('inventory.roblox.com', '/v2/users/42/inventory/8', original)
        self.assertEqual(result['data'][0]['assetId'], 123)
        self.assertIn('Local simulation', result['data'][0]['name'])
        self.assertEqual(original['data'], [])
        other_account = self.inventory.merge('inventory.roblox.com', '/v2/users/99/inventory/8', original)
        self.assertEqual(other_account, original)
        other_type = self.inventory.merge('inventory.roblox.com', '/v2/users/42/inventory/41', original)
        self.assertEqual(other_type, original)

    def test_existing_real_item_is_not_duplicated_and_later_pages_are_unchanged(self):
        original = {'data': [{'assetId': 123, 'name': 'Real Hat'}]}
        self.assertEqual(self.inventory.merge('inventory.roblox.com', '/v2/users/42/inventory/8', original), original)
        page = {'data': []}
        self.assertEqual(self.inventory.merge('inventory.roblox.com', '/v2/users/42/inventory/8?cursor=second', page), page)

    def test_records_persist_and_retries_do_not_duplicate(self):
        self.inventory.record('/marketplace-sales/v1/item/test-collectible/purchase-item', {'expectedPurchaserId': 42})
        restored = LocalInventory(self.path)
        self.assertEqual(len(restored.data['purchases']), 1)
        result = restored.merge('inventory.roblox.com', '/v2/users/42/inventory?assetTypes=8,41', {'data': []})
        self.assertEqual(len(result['data']), 1)

    def test_recommendations_are_not_treated_as_owned_inventory(self):
        original={'data':[{'id':999,'itemType':'Asset'}]}
        for host in ('avatar.roblox.com','catalog.roblox.com','apis.roblox.com'):
            result=self.inventory.merge(host,'//v2/recommendations/user-inventory?assetTypeId=61',original)
            self.assertIs(result,original)
        self.assertFalse(self.inventory.interested('avatar.roblox.com','//v2/recommendations/user-inventory'))

    def test_new_emote_is_first_and_clothes_are_excluded_from_emote_filter(self):
        self.inventory.observe('apis.roblox.com','/marketplace-items/v1/items/details',{'items':[
            {'id':456,'name':'New Emote','assetType':61,'collectibleItemId':'new-emote','price':10}]})
        self.inventory.record('/marketplace-sales/v1/item/new-emote/purchase-item',{})
        original={'avatarInventoryItems':[],'nextPageToken':None}
        unfiltered=self.inventory.merge('avatar.roblox.com','/v1/avatar-inventory',original)
        self.assertEqual([r['itemId'] for r in unfiltered['avatarInventoryItems']],[456,123])
        from urllib.parse import urlencode
        filters=[{'assetType':'61'},{'assetType':'EmoteAnimation'},
                 {'assetTypeId':'61'},{'itemSubType':'61'},
                 {'itemCategories[0].itemSubType':'61','itemCategories[0].itemType':'asset'},
                 {'itemCategory':json.dumps({'itemType':1,'itemSubType':61})},
                 {'itemCategories':json.dumps([{'itemType':1,'itemSubType':61}])}]
        for query in filters:
            with self.subTest(query=query):
                result=self.inventory.merge('avatar.roblox.com','/v1/avatar-inventory?'+urlencode(query),original)
                self.assertEqual([r['itemId'] for r in result['avatarInventoryItems']],[456])
                self.assertEqual(result['avatarInventoryItems'][0]['itemCategory']['itemSubType'],61)
        hats=self.inventory.merge('avatar.roblox.com','/v1/avatar-inventory?assetTypeId=8',original)
        self.assertEqual([r['itemId'] for r in hats['avatarInventoryItems']],[123])

    def test_purchase_without_account_identity_is_not_assigned_to_someone_else(self):
        state = LocalInventory(Path(self.temp.name) / 'empty.json')
        state.record('/marketplace-sales/v1/item/test-collectible/purchase-item', {})
        self.assertEqual(state.data['purchases'], [])

    def test_concurrent_saves_keep_inventory_json_valid(self):
        barrier=threading.Barrier(8)
        errors=[]
        def save_snapshot(index):
            barrier.wait()
            self.inventory.data['saveMarker']=index
            try:self.inventory.save()
            except OSError as error:errors.append(error)
        threads=[threading.Thread(target=save_snapshot,args=(index,)) for index in range(8)]
        for thread in threads:thread.start()
        for thread in threads:thread.join()
        self.assertEqual(errors,[])
        restored=LocalInventory(self.path)
        self.assertIn(restored.data['saveMarker'],range(8))
        self.assertEqual(list(self.path.parent.glob(f'.{self.path.name}.*.tmp')),[])

    def test_customize_uses_captured_avatar_inventory_schema(self):
        original = {'avatarInventoryItems': [], 'nextPageToken': 'preserve-this-token'}
        result = self.inventory.merge('avatar.roblox.com', '/v1/avatar-inventory?pageLimit=25&sortOption=recentAdded', original)
        row = result['avatarInventoryItems'][0]
        self.assertEqual(row['itemId'], 123)
        self.assertEqual(row['itemCategory'], {'itemType': 1, 'itemSubType': 8})
        self.assertEqual(row['availabilityStatus'], 'Available')
        self.assertEqual(result['nextPageToken'], 'preserve-this-token')
        self.assertEqual(original['avatarInventoryItems'], [])
        later = self.inventory.merge('avatar.roblox.com', '/v1/avatar-inventory?pageToken=another-page', original)
        self.assertEqual(later, original)

    def test_marketplace_type_two_is_not_misread_as_bundle(self):
        self.inventory.observe('apis.roblox.com', '/marketplace-items/v1/items/details', [
            {'itemTargetId': 123, 'itemType': 2, 'itemTargetType': 1,
             'collectibleItemId': 'test-collectible', 'name': 'Test Hat'}])
        metadata = self.inventory.data['metadata']['test-collectible']
        self.assertEqual(metadata['itemType'], 'Asset')
        self.assertEqual(metadata['assetTypeId'], 8)

    def test_local_equip_persists_and_replays_without_affecting_other_users(self):
        baseline = {'avatarModel': {'assets': [{'id': 999, 'name': 'Real Hat'}],
                                   'playerAvatarType': 'R15', 'scales': {'height': 1}}, 'avatarConfigurations': None}
        response = self.inventory.apply_avatar('/v4/avatar', {'avatarModel': {'assets': [{'id': 123}]}}, baseline)
        self.assertEqual(response['avatarModel']['assets'][0]['id'], 123)
        self.assertEqual(baseline['avatarModel']['assets'][0]['id'], 999)
        restored = LocalInventory(self.path)
        same_user = restored.merge('avatar.roblox.com', '/v4/avatar/users/42', baseline)
        self.assertEqual(same_user['avatarModel']['assets'][0]['id'], 123)
        other_user = restored.merge('avatar.roblox.com', '/v4/avatar/users/99', baseline)
        self.assertEqual(other_user, baseline)
        v2 = restored.merge('avatar.roblox.com', '/v2/avatar/avatar', {'assets': [{'id': 999}]})
        self.assertEqual(v2['assets'][0]['id'], 123)

    def test_partial_avatar_update_preserves_equipped_items_and_empty_list_removes_them(self):
        baseline = {'avatarModel': {'assets': [{'id': 123}], 'scales': {'height': 1}}}
        self.inventory.apply_avatar('/v4/avatar', {'avatarModel': {'scales': {'height': 0.9}}}, baseline)
        self.assertEqual(self.inventory.data['localAvatars']['42']['assets'][0]['id'], 123)
        response = self.inventory.apply_avatar('/v4/avatar', {'avatarModel': {'assets': []}}, baseline)
        self.assertEqual(response['avatarModel']['assets'], [])

    def test_profile_3d_uses_persisted_equipment_and_does_not_change_another_user(self):
        baseline = {'avatarModel': {'assets': [{'id': 999, 'assetType': {'id': 8}}]}}
        self.inventory.apply_avatar('/v4/avatar', {'avatarDefinition': {'updateAvatarModel': {
            'assets': [{'id': 123}, {'id': 555, 'assetType': {'id': 53}}],
            'scales': {'height': 0.9}, 'bodyColors': {'headColor': 'aabbcc'}}}}, baseline)
        restored = LocalInventory(self.path)
        original = {'assetAndAssetTypeIds': [{'assetId': 999, 'assetTypeId': 8}],
                    'animationAssetIds': {}, 'resolvedAvatarType': 'R15'}
        result = restored.merge('avatar.roblox.com', '/v2/avatar/avatar-fetch/?userId=42', original)
        self.assertEqual([a['assetId'] for a in result['assetAndAssetTypeIds']], [123])
        self.assertEqual(result['animationAssetIds']['run'], 555)
        self.assertEqual(result['bodyColor3s']['headColor3'], 'aabbcc')
        self.assertEqual(result['scales']['height'], 0.9)
        other = restored.merge('avatar.roblox.com', '/v2/avatar/avatar-fetch/?userId=99', original)
        self.assertEqual(other, original)

    def test_profile_currently_wearing_reflects_local_selection(self):
        self.inventory.data['avatarBaselines'] = {'42': {'avatarModel': {'assets': [{'id': 999}]}}}
        self.inventory.data['localAvatars'] = {'42': {'assets': [{'id': 123, 'assetType': {'id': 8}}]}}
        original = {'profileId': '42', 'components': {'CurrentlyWearing': {'assets': [
            {'assetId': 999, 'itemType': 'Asset'}, {'assetId': 80, 'itemType': 'Bundle'}]}}}
        result = self.inventory.merge('apis.roblox.com', '/profile-platform-api/v1/profiles/get', original)
        rows = result['components']['CurrentlyWearing']['assets']
        self.assertEqual({r['assetId'] for r in rows}, {123, 80})
        self.assertEqual(original['components']['CurrentlyWearing']['assets'][0]['assetId'], 999)
        original['profileId'] = '99'
        self.assertEqual(self.inventory.merge('apis.roblox.com', '/profile-platform-api/v1/profiles/get', original), original)


if __name__ == '__main__':
    unittest.main()
