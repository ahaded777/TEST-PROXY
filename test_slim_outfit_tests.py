import json
import tempfile
import unittest
from pathlib import Path

from prepare_slim_outfit_tests import prepare


class SlimOutfitSuiteTests(unittest.TestCase):
    def test_r6_is_explicit_and_cannot_run_in_the_cloud_slim_place(self):
        state={'activeUserId':123,'localAvatars':{'123':{'assets':[]}}}
        target={'creatorType':'User','creatorId':123,'studioUserId':123,'placeId':12,'universeId':34}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'R6.rbxmx'
            with self.assertRaisesRegex(ValueError,'isolated local copy'):prepare(state,target,path,rig='R6')
            prepare(state,target,path,local_copy=True,rig='R6')
            self.assertEqual(json.loads(path.with_suffix('.cases.json').read_text())['rigType'],'R6')

    def test_only_owner_outfits_are_packaged_and_duplicate_models_are_not_retested(self):
        first={'assets':[{'id':5001,'assetType':{'id':41}}]}
        second={'assets':[{'id':5002,'assetType':{'id':42}}]}
        state={'activeUserId':123,'localAvatars':{'123':first},'localOutfits':{
            '123':{'1':{'name':'Duplicate','avatarModel':first},'2':{'name':'Second','avatarModel':second}},
            '456':{'3':{'name':'Another account','avatarModel':second}}}}
        target={'creatorType':'User','creatorId':123,'studioUserId':123,'placeId':12,'universeId':34}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'Tests.rbxmx'
            result=prepare(state,target,path)
            self.assertEqual(len(result['cases']),2)
            spec=json.loads(path.with_suffix('.cases.json').read_text())
            self.assertFalse(spec['proxyTransportVerified'])
            self.assertFalse(spec['accountAvatarSaved'])
            self.assertEqual(spec['cases'][1]['name'],'Second')
            source=path.with_name('RunOutfitTestsCLI.luau').read_text()
            self.assertIn('game.PlaceId==spec.placeId',source)
            self.assertIn('GetUserId()==spec.ownerId',source)
            self.assertIn('ExecutePlayModeAsync',source)
            self.assertNotIn('SavePlaceAsync',source)

    def test_mismatched_studio_account_is_rejected_before_creating_any_file(self):
        state={'activeUserId':123}
        target={'creatorType':'User','creatorId':123,'studioUserId':456,'placeId':12,'universeId':34}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'Tests.rbxmx'
            with self.assertRaisesRegex(ValueError,'own the Studio test place'):prepare(state,target,path)
            self.assertFalse(path.exists())


if __name__=='__main__':unittest.main()
