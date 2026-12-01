import tempfile
import unittest
from pathlib import Path
from proxy_urls import split_target
from local_inventory import LocalInventory
import local_outfits

class PlayerOriginPathTests(unittest.TestCase):
    def test_double_slash_is_api_path_and_preserves_query(self):
        route=split_target('//v2/avatar/avatar?userId=42&x=a%2Fb')
        self.assertEqual(route.path,'/v2/avatar/avatar')
        self.assertEqual(route.query,'userId=42&x=a%2Fb')
        self.assertEqual(split_target('https://example.test/v1/a?b=1').hostname,'example.test')

    def test_legacy_baseline_retains_typed_assets_and_double_slash_equipment(self):
        with tempfile.TemporaryDirectory() as tmp:
            inv=LocalInventory(Path(tmp)/'inventory.json');inv.data['activeUserId']=42
            baseline={'assets':[{'id':123,'assetType':{'id':41,'name':'HairAccessory'}}],
                'playerAvatarType':'R15','scales':{'height':1}}
            inv.observe('avatar.roblox.com','//v2/avatar/avatar',baseline)
            self.assertEqual(inv.data['avatarBaselines']['42']['avatarModel'],baseline)
            self.assertTrue(inv.avatar_write('avatar.roblox.com','PATCH','//v4/avatar'))
            inv.apply_avatar('//v4/avatar',{'assetIds':[123]},None)
            self.assertEqual(inv.data['localAvatars']['42']['assets'],baseline['assets'])
            self.assertTrue(local_outfits.route('avatar.roblox.com','//v4/outfits/create'))
            self.assertFalse(inv.avatar_route('example.test','//v2/avatar/avatar'))

if __name__=='__main__':unittest.main()
