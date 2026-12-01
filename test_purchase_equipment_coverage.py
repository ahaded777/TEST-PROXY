import json
import tempfile
import unittest
from pathlib import Path
from local_inventory import LocalInventory
from session_currency_proxy import is_purchase,mock_payload
from unittest.mock import patch
from types import SimpleNamespace
from session_currency_proxy import record_local_purchase


class PurchaseEquipmentCoverageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.inventory=LocalInventory(Path(self.temp.name)/'inventory.json')
        self.inventory.data['activeUserId']=42
        self.inventory.data['previewBalance']=1000
        self.inventory.data['metadata']={
            'hat':{'id':10,'name':'Hat','assetTypeId':8,'itemType':'Asset','productId':100,'price':25},
            'bundle':{'id':20,'name':'Bundle','itemType':'Bundle','bundleType':1,'price':25,'items':[
                {'id':30,'name':'Hair','type':'Asset','assetTypeId':41},
                {'id':31,'name':'Outfit','type':'UserOutfit'}]}}

    def test_cart_records_all_items_and_bundle_assets_once_across_retries(self):
        fields={'fulfillmentGroups':[{'lineItems':[{'assetId':10},{'bundleId':20}]}]}
        path='/cloud/v2/avatar-marketplace-orders'
        self.inventory.record(path,fields);self.inventory.record(path,fields)
        purchases=self.inventory.data['purchases']
        self.assertEqual({p['collectibleItemId'] for p in purchases},{'hat','bundle','local-bundle-asset-30'})
        self.assertEqual(len(purchases),3)
        restored=LocalInventory(self.inventory.path)
        hair=restored.merge('inventory.roblox.com','/v2/users/42/inventory/41',{'data':[]})
        self.assertEqual(hair['data'][0]['assetId'],30)
        self.assertEqual(restored.merge('inventory.roblox.com','/v2/users/99/inventory/41',{'data':[]}),{'data':[]})
        response=mock_payload(path,fields)
        rows=response['fulfillmentGroups'][0]['lineItems']
        self.assertTrue(all(row['status']=='SUCCEEDED' for row in rows))
        self.assertNotIn('status',fields['fulfillmentGroups'][0]['lineItems'][0])

    def test_single_bundle_and_legacy_product_purchase_record_inventory(self):
        self.inventory.record('/marketplace-sales/v1/item/bundle/purchase-item',{})
        self.inventory.record('/v1/purchases/products/100',{})
        self.assertEqual(len(self.inventory.data['purchases']),3)

    def test_bundle_details_without_collectible_id_are_recorded(self):
        path='/v1/bundles/25/details'
        self.assertTrue(self.inventory.interested('catalog.roblox.com',path))
        self.inventory.observe('catalog.roblox.com',path,{'id':25,'name':'Body bundle',
            'bundleType':'BodyParts','price':25,
            'items':[{'id':35,'name':'Head','type':'Asset','assetTypeId':17}]})
        self.inventory.record('/v1/bundles/25/purchase',{})
        self.assertIn('local-bundle-25',{p['collectibleItemId'] for p in self.inventory.data['purchases']})
        self.assertIn('local-bundle-asset-35',{p['collectibleItemId'] for p in self.inventory.data['purchases']})

    def test_looks_response_uses_client_status_maps_and_records_its_items(self):
        root=Path(self.temp.name)
        (root/'diagnostics').mkdir()
        (root/'diagnostics/look-123.json').write_text(json.dumps({'look':{'items':[
            {'id':10,'itemType':'Asset','collectibleItemId':'hat'},
            {'id':20,'itemType':'Bundle','collectibleItemId':'bundle'}]}}))
        route='/look-api/v2/looks/123/purchase'
        with patch('session_currency_proxy.diagnostics_root',return_value=root/'diagnostics'):
            result=mock_payload(route,{})
            self.assertEqual(result['purchaseLookStatus'],'Success')
            self.assertEqual(result['assetPurchaseStatus'],{'10':'Success'})
            self.assertEqual(result['bundlePurchaseStatus'],{'20':'Success'})
            record_local_purchase(SimpleNamespace(inventory=self.inventory),route,b'{}')
            self.assertEqual(len(self.inventory.data['purchases']),3)

    def test_pricing_is_not_a_purchase_and_legacy_equipment_preserves_selection(self):
        self.assertFalse(is_purchase('POST','/checkout/v1/offers'))
        self.assertFalse(is_purchase('POST','/checkout/v1/cart-pricing?test=1'))
        self.assertTrue(is_purchase('POST','/cloud/v2/avatar-marketplace-orders'))
        route='/v1/avatar/set-wearing-assets'
        self.assertTrue(self.inventory.avatar_write('avatar.roblox.com','POST',route))
        baseline={'avatarModel':{'assets':[],'scales':{'height':1}}}
        self.inventory.apply_avatar(route,{'assetIds':[10]},baseline)
        self.inventory.apply_avatar('/v1/avatar/set-scales',{'height':0.9},baseline)
        model=self.inventory.data['localAvatars']['42']
        self.assertEqual([a['id'] for a in model['assets']],[10])
        self.assertEqual(model['scales']['height'],0.9)

    def test_body_parts_without_collectible_ids_persist_and_reach_profile_preview(self):
        baseline={'avatarModel':{'assets':[],'scales':{'height':1},'playerAvatarType':'R15'}}
        self.inventory.apply_avatar('/v4/avatar',{'avatarDefinition':{'updateAvatarModel':{
            'assets':[{'id':101},{'id':102}],'bodyColors':{'headColor':'abcdef'},
            'scales':{'height':0.9}}}},baseline)
        self.inventory.observe('catalog.roblox.com','/v1/catalog/items/details',{'data':[
            {'id':101,'name':'Body Torso','assetType':27,'itemType':'Asset'},
            {'id':102,'name':'Body Head','assetType':79,'itemType':'Asset'}]})
        restored=LocalInventory(self.inventory.path)
        saved=restored.data['localAvatars']['42']
        self.assertEqual([a['assetType']['id'] for a in saved['assets']],[27,79])
        restored.apply_avatar('/v1/avatar/set-wearing-assets',{'assetIds':[101,102]},baseline)
        self.assertEqual(restored.data['localAvatars']['42']['assets'][0]['assetType']['id'],27)
        self.assertEqual(restored.data['localAvatars']['42']['bodyColors']['headColor'],'abcdef')
        profile=restored.merge('avatar.roblox.com','/v2/avatar/avatar-fetch/',{
            'assetAndAssetTypeIds':[],'resolvedAvatarType':'R15'})
        self.assertEqual([a['assetTypeId'] for a in profile['assetAndAssetTypeIds']],[27,79])
        self.assertEqual(restored.data['localAvatars']['42']['scales']['height'],0.9)

    def test_bundle_categories_do_not_collide_with_asset_categories(self):
        self.inventory.record('/marketplace-sales/v1/item/bundle/purchase-item',{})
        self.inventory.record('/marketplace-sales/v1/item/hat/purchase-item',{})
        route='/v1/avatar-inventory?itemCategories[0].itemType=2&itemCategories[0].itemSubType=1'
        result=self.inventory.merge('avatar.roblox.com',route,{'avatarInventoryItems':[]})
        self.assertEqual([r['itemId'] for r in result['avatarInventoryItems']],[20])
        self.assertEqual(result['avatarInventoryItems'][0]['itemCategory'],{'itemType':2,'itemSubType':1})
        route='/v1/avatar-inventory?itemCategories[0].itemType=1&itemCategories[0].itemSubType=41'
        result=self.inventory.merge('avatar.roblox.com',route,{'avatarInventoryItems':[]})
        self.assertEqual([r['itemId'] for r in result['avatarInventoryItems']],[30])


if __name__=='__main__':unittest.main()
