import copy
import tempfile
import unittest
from pathlib import Path
from local_inventory import LocalInventory
import avatar_model
import local_outfits

class CompleteAvatarProjectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.inv=LocalInventory(Path(self.tmp.name)/'state.json');self.inv.data['activeUserId']=42
        self.colors={key:'abcdef' for key in avatar_model.COLOR_KEYS}
        self.assets=[{'id':1000+kind,'assetType':{'id':kind}} for kind in
            (17,27,28,29,30,31,11,12,18,8,41,42,43,64,65,66,67,68,69,70,71,72,48,50,51,52,53,54,55,78)]

    def test_both_rigs_preserve_complete_selection_and_rgb_in_all_preview_shapes(self):
        for rig in ('R6','R15'):
            with self.subTest(rig=rig):
                model={'assets':copy.deepcopy(self.assets),'playerAvatarType':rig,
                    'scales':{'height':'0.9500','width':'.75','head':'.95','depth':'.88','proportion':'.55','bodyType':'.3'},
                    'bodyColors':self.colors,'bodyColor3s':{key+'3':'ffffff' for key in self.colors}}
                if rig=='R15':model['assets'][0]={'id':1079,'assetType':{'id':79}}
                self.inv.data['localAvatars']={'42':model}
                base={'assets':[{'id':9}],'playerAvatarType':'R15','scales':{'height':1},
                    'bodyColor3s':{key+'3':'ffffff' for key in self.colors},
                    'defaultShirtApplied':True,'defaultPantsApplied':True}
                untouched=copy.deepcopy(base)
                flat=self.inv.merge('avatar.roblox.com','//v2/avatar/avatar',base)
                modern=self.inv.merge('avatar.roblox.com','/v4/avatar/users/42',{'avatarModel':base})['avatarModel']
                fetch=self.inv.profile_avatar('avatar.roblox.com','/v2/avatar/avatar-fetch/?userId=42',{'assetAndAssetTypeIds':[]})
                outfit=local_outfits.details({'id':5,'name':'test','avatarModel':model},4)
                self.assertEqual(flat['assets'],model['assets'])
                self.assertEqual(modern['assets'],model['assets'])
                self.assertEqual([a['id'] for a in outfit['avatarModel']['assets']],[a['id'] for a in model['assets']])
                represented={a['assetId'] for a in fetch['assetAndAssetTypeIds']}|set(fetch['animationAssetIds'].values())
                self.assertEqual(represented,{a['id'] for a in model['assets']})
                self.assertEqual(flat['playerAvatarType'],rig);self.assertEqual(fetch['resolvedAvatarType'],rig)
                self.assertEqual(flat['scales'],model['scales']);self.assertEqual(fetch['scales'],model['scales'])
                expected={key+'3':value for key,value in self.colors.items()}
                self.assertEqual(flat['bodyColor3s'],expected);self.assertEqual(fetch['bodyColor3s'],expected)
                self.assertEqual(outfit['bodyColor3s'],expected);self.assertNotIn('bodyColor3s',modern)
                self.assertFalse(flat['defaultShirtApplied']);self.assertFalse(flat['defaultPantsApplied'])
                self.assertEqual(base,untouched)

    def test_partial_update_normalizes_legacy_colors_before_preserving_body(self):
        base={'avatarModel':{'assets':self.assets,'bodyColor3s':{'headColor3':'FDF5F0'},'playerAvatarType':'R15'}}
        self.inv.apply_avatar('/v4/avatar',{'bodyColors':{'headColor':'#FFFFEF'}},base)
        result=self.inv.data['localAvatars']['42']
        self.assertEqual(result['bodyColors'],{'headColor':'ffffef'})
        self.assertNotIn('bodyColor3s',result);self.assertEqual(result['assets'],self.assets)

    def test_duplicate_bundle_entries_combine_without_duplicating_selected_part(self):
        original={'assets':[{'id':1,'assetType':{'id':27}},{'id':2,'assetType':{'id':28}},
                            {'id':1,'name':'Torso'}]}
        result=avatar_model.canonical(original)
        self.assertEqual([a['id'] for a in result['assets']],[1,2])
        self.assertEqual(result['assets'][0]['assetType'],{'id':27})
        self.assertEqual(result['assets'][0]['name'],'Torso');self.assertEqual(len(original['assets']),3)

    def test_mixed_legacy_partial_colors_preserve_unmodified_channels(self):
        model={'bodyColors':{'headColor':'abcdef'},'bodyColor3s':{key+'3':'ffffff' for key in self.colors}}
        colors=avatar_model.canonical(model)['bodyColors']
        self.assertEqual(colors['headColor'],'abcdef')
        self.assertEqual(len(colors),6);self.assertEqual(colors['leftLegColor'],'ffffff')

    def test_older_saved_outfit_inventory_and_details_describe_the_same_body(self):
        identifier=local_outfits.BASE_ID+1
        model={'playerAvatarType':'R15','scales':{'height':'.9'},
            'bodyColor3s':{key+'3':'ABCDEF' for key in self.colors},
            'assets':[{'id':27,'assetType':{'id':27}},
                      {'id':28,'assetType':{'id':28}},
                      {'id':27,'name':'Bundled torso'}]}
        self.inv.data['localOutfits']={'42':{str(identifier):{
            'id':identifier,'name':'Saved body','avatarModel':model,'avatarConfigurations':{}}}}
        original=copy.deepcopy(self.inv.data['localOutfits'])
        listing=local_outfits.merge(self.inv,'avatar.roblox.com',
            '/v1/avatar-inventory?itemCategories[0].itemType=outfit&itemCategories[0].itemSubType=3',
            {'avatarInventoryItems':[]})['avatarInventoryItems'][0]['outfitDetail']
        detail=local_outfits.handle(self.inv,'GET',f'/v4/outfits/{identifier}/details',{})
        for key in ('assets','playerAvatarType','scales','bodyColor3s'):
            self.assertEqual(listing[key],detail[key])
        self.assertEqual([a['id'] for a in listing['assets']],[27,28])
        self.assertEqual(self.inv.data['localOutfits'],original)

if __name__=='__main__':unittest.main()
