"""Keep optional rendering work out of normal purchase/inventory traffic."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import capture_avatar_assets as capture
from local_inventory import LocalInventory
from session_currency_proxy import configure_simulation_modes


class ProxyPerformanceTests(unittest.TestCase):
    def test_completed_portrait_stops_extra_asset_capture_work(self):
        with patch.object(capture,'PORTRAIT_ONLY',True), \
             patch('local_headshots.ready',return_value=True), \
             patch.object(capture,'refresh_targets') as refresh:
            session=SimpleNamespace(capture_avatar_assets=True,host='assetdelivery.roblox.com')
            capture.capture_request(session,'/v1/asset/?id=123',[])
            capture.capture(session,'/v1/asset/?id=123',200,[],b'model')
            refresh.assert_not_called()

    def test_native_simulation_keeps_asset_capture_opt_in(self):
        def options(**overrides):
            fields=dict(local_game_skins=False,local_clothing_preview=False,
                simulate_inventory=True,simulate_purchases=False,capture_game_udp=False,
                capture_avatar_assets=False,edit=False)
            fields.update(overrides)
            return SimpleNamespace(**fields)
        with patch('local_headshots.enabled',return_value=False):
            normal=configure_simulation_modes(options())
            self.assertFalse(normal.capture_avatar_assets)
            self.assertTrue(normal.simulate_purchases)
            self.assertTrue(normal.edit)
            self.assertTrue(configure_simulation_modes(options(capture_avatar_assets=True)).capture_avatar_assets)
            self.assertTrue(configure_simulation_modes(options(local_clothing_preview=True)).capture_avatar_assets)
            self.assertTrue(configure_simulation_modes(options(local_game_skins=True)).capture_avatar_assets)
        with patch('local_headshots.enabled',return_value=True),patch('local_headshots.bust_enabled',return_value=False):
            portraits=configure_simulation_modes(options())
            self.assertTrue(portraits.capture_avatar_assets)
            self.assertTrue(portraits.headshot_assets_only)
            self.assertFalse(configure_simulation_modes(options(capture_avatar_assets=True)).headshot_assets_only)
        with patch('local_headshots.enabled',return_value=True),patch('local_headshots.bust_enabled',return_value=True):
            self.assertFalse(configure_simulation_modes(options()).capture_avatar_assets)

    def test_portrait_collection_includes_neck_resources_but_excludes_body_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'avatar-models';root.mkdir()
            state={'activeUserId':42,'localAvatars':{'42':{'assets':[
                {'id':1,'assetType':{'id':79}}, {'id':2,'assetType':{'id':43}},
                {'id':3,'assetType':{'id':41}}, {'id':4,'assetType':{'id':12}},
                {'id':5,'assetType':{'id':27}}]}},'avatarBaselines':{'42':{
                'avatarModel':{'assets':[{'id':6,'assetType':{'id':41}}]}}}}
            (root.parent/'local-inventory.json').write_text(json.dumps(state))
            (root/'2.rbxm').write_bytes(b'neck')
            inputs=[{'properties':{'MeshId':'rbxassetid://999','TextureId':'rbxassetid://1000'}}]
            with patch.object(capture,'ROOT',root),patch.object(capture,'PORTRAIT_ONLY',True), \
                 patch.object(capture,'CURRENT_TARGETS',set()),patch.object(capture,'RENDER_TARGETS',set()), \
                 patch.object(capture,'TARGETS',set()),patch.object(capture,'ALIASES',{}), \
                 patch('read_avatar_model.read_model',return_value=inputs):
                capture._refresh_targets()
                self.assertEqual(capture.CURRENT_TARGETS,{1,2,3,5,999,1000})

    def test_model_cache_reuses_unchanged_inputs_and_invalidates_each_dependency(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'avatar-models';root.mkdir()
            state=root.parent/'local-inventory.json'
            body={'activeUserId':42,'localAvatars':{'42':{'assets':[
                {'id':123,'assetType':{'id':8}}]}}}
            state.write_text(json.dumps(body))
            model=root/'123.rbxm';model.write_bytes(b'model')
            resource=root.parent/'headshot-render/resources/999.bin'
            inputs=[{'properties':{'MeshId':'rbxassetid://999'}}]
            with patch.object(capture,'ROOT',root),patch.object(capture,'_TARGET_SIGNATURE',None), \
                 patch.object(capture,'TARGETS',set()),patch.object(capture,'ALIASES',{}), \
                 patch.object(capture,'CURRENT_TARGETS',set()),patch.object(capture,'RENDER_TARGETS',set()), \
                 patch.object(capture,'RESOLVED_LOCATIONS',{}), \
                 patch('read_avatar_model.read_model',return_value=inputs) as decode:
                capture.refresh_targets()
                self.assertIn(999,capture.CURRENT_TARGETS)
                for _ in range(10):capture.refresh_targets()
                self.assertEqual(decode.call_count,1)
                model.write_bytes(b'updated model')
                capture.refresh_targets()
                self.assertEqual(decode.call_count,2)
                resource.parent.mkdir(parents=True);resource.write_bytes(b'resource')
                capture.refresh_targets()
                self.assertNotIn(999,capture.CURRENT_TARGETS)
                body['localAvatars']['42']['assets'].append({'id':456,'assetType':{'id':8}})
                state.write_text(json.dumps(body))
                capture.refresh_targets()
                self.assertIn(456,capture.CURRENT_TARGETS)
                (root/'456.rbxm').write_bytes(b'new model')
                before=decode.call_count
                capture.refresh_targets()
                self.assertEqual(decode.call_count,before+2)

    def test_unchanged_catalog_and_avatar_reads_do_not_rewrite_inventory(self):
        with tempfile.TemporaryDirectory() as directory:
            inventory=LocalInventory(Path(directory)/'local-inventory.json')
            inventory.data['activeUserId']=42
            catalog={'id':123,'name':'Hat','assetTypeId':8,'itemType':'Asset',
                'collectibleItemId':'hat','price':44}
            avatar={'avatarModel':{'assets':[{'id':123,'assetType':{'id':8}}]}}
            for host,target,body in (
                ('catalog.roblox.com','/v1/catalog/items/123/details',catalog),
                ('avatar.roblox.com','/v4/avatar/users/42',avatar),
            ):
                inventory.observe(host,target,body)
                before=inventory.path.read_bytes()
                with patch.object(inventory,'save',wraps=inventory.save) as save:
                    inventory.observe(host,target,body)
                    save.assert_not_called()
                self.assertEqual(inventory.path.read_bytes(),before)

    def test_thumbnail_responses_are_not_buffered_for_disabled_headshots(self):
        with tempfile.TemporaryDirectory() as directory:
            inventory=LocalInventory(Path(directory)/'inventory.json')
            with patch('local_headshots.enabled',return_value=False):
                self.assertFalse(inventory.interested('thumbnails.roblox.com','/v1/batch'))
            with patch('local_headshots.enabled',return_value=True):
                self.assertTrue(inventory.interested('thumbnails.roblox.com','/v1/batch'))


if __name__=='__main__':unittest.main()
