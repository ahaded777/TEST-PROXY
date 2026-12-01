import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import owned_outfit_sync as sync


class OwnedOutfitSyncTests(unittest.TestCase):
    def fixture(self, root):
        folder=root/'diagnostics/owned-game-preview';folder.mkdir(parents=True)
        (folder/'target-private.json').write_text(json.dumps({'userId':7,'placeId':11,'universeId':13}))
        state={'activeUserId':7,'localAvatars':{'7':{'assets':[{'id':111,'assetType':{'id':41}}],
            'playerAvatarType':'R15'},'8':{'assets':[{'id':222,'assetType':{'id':41}}],'playerAvatarType':'R15'}}}
        (root/'diagnostics/local-inventory.json').write_text(json.dumps(state))
        return state

    def test_only_active_owner_selection_is_projected_without_inventory_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);self.fixture(root)
            path=root/'diagnostics/local-inventory.json';before=path.read_bytes()
            target,config=sync.selection(root)
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(target['userId'],config['userId'])
            self.assertEqual(config['description']['accessories'][0]['AssetId'],111)
            self.assertEqual(config['selectedAssetCount'],1)
            self.assertNotIn('222',json.dumps(config))

    def test_wrong_account_and_missing_selection_cannot_borrow_other_avatar(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);state=self.fixture(root);path=root/'diagnostics/local-inventory.json'
            state['activeUserId']=8;path.write_text(json.dumps(state))
            with self.assertRaisesRegex(ValueError,'does not own'):sync.selection(root)
            state['activeUserId']=7;state['localAvatars'].pop('7');path.write_text(json.dumps(state))
            with self.assertRaisesRegex(ValueError,'no selected outfit'):sync.selection(root)

    def test_unknown_asset_metadata_blocks_full_selection_instead_of_partial_upload(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);state=self.fixture(root)
            state['localAvatars']['7']['assets'][0]['meta']={'unknownTransform':1}
            (root/'diagnostics/local-inventory.json').write_text(json.dumps(state))
            with self.assertRaisesRegex(ValueError,'unsupported'):sync.selection(root)

    def test_receipt_requires_exact_selection_and_revision_not_a_logged_script_literal(self):
        receipt={'scope':'owned_outfit_sync_write','verified':True,'fingerprint':'a'*64,'revision':12}
        line='[CreatorOutput] OWNED_OUTFIT_SYNC_RESULT '+json.dumps(receipt)
        self.assertEqual(sync.parse_result(line,'a'*64,12),receipt)
        for text,fingerprint,revision in ((line,'b'*64,12),(line,'a'*64,13),
                ('print("OWNED_OUTFIT_SYNC_RESULT "..json)','a'*64,12)):
            with self.assertRaises(RuntimeError):sync.parse_result(text,fingerprint,revision)

    def test_publisher_is_guarded_and_uses_only_dedicated_store_with_uncached_verification(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);self.fixture(root);target,config=sync.selection(root)
            source=sync.publisher_source(target,config,12)
            self.assertIn('Wrong Studio account',source)
            self.assertIn('GetDataStore("LocalOutfitSync_v1")',source)
            self.assertIn('previous.revision>incoming.revision',source)
            self.assertIn('options.UseCache=false',source)
            self.assertNotIn('SavePlace',source)
            for revision in (True,0,2**53):
                with self.assertRaises(ValueError):sync.publisher_source(target,config,revision)

    def test_watcher_uploads_every_change_including_return_to_first_outfit(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);self.fixture(root);target,first=sync.selection(root)
            second=copy.deepcopy(first);second['fingerprint']='b'*64
            choices=[first,first,second,second,first]
            with patch.object(sync,'selection',side_effect=[(target,c) for c in choices]), \
                 patch.object(sync,'upload',return_value={'revision':12}) as upload, \
                 patch.object(sync.time,'sleep',side_effect=[None,None,None,None,KeyboardInterrupt]):
                with self.assertRaises(KeyboardInterrupt):sync.watch(root,debounce=0)
            self.assertEqual([c.args[1]['fingerprint'] for c in upload.call_args_list],
                             [first['fingerprint'],second['fingerprint'],first['fingerprint']])

    def test_failed_upload_is_not_recorded_as_stored(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);self.fixture(root)
            with patch.object(sync,'upload',side_effect=RuntimeError('No exact receipt')):
                with self.assertRaises(RuntimeError):sync.watch(root,once=True)
            status=json.loads((root/'diagnostics/owned-game-sync/status.json').read_text())
            self.assertEqual(status['phase'],'sync_failed')
            self.assertFalse(status['live_appearance_verified'])

    def test_quick_equips_coalesce_before_the_short_debounce_expires(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);self.fixture(root);target,first=sync.selection(root)
            latest=copy.deepcopy(first);latest['fingerprint']='b'*64
            with patch.object(sync,'selection',side_effect=[(target,c) for c in (first,latest,latest,latest)]), \
                 patch.object(sync.time,'monotonic',side_effect=[0,.1,.2,.36]), \
                 patch.object(sync,'status'), \
                 patch.object(sync,'upload',return_value={'revision':12}) as upload, \
                 patch.object(sync.time,'sleep',side_effect=[None,None,None,KeyboardInterrupt]):
                with self.assertRaises(KeyboardInterrupt):sync.watch(root)
            self.assertEqual([call.args[1]['fingerprint'] for call in upload.call_args_list],['b'*64])


if __name__=='__main__':unittest.main()
