import tempfile
import json
from urllib.parse import urlencode
import unittest
from pathlib import Path
from local_inventory import LocalInventory,ASSET_NAMES

class NamedCategoryTests(unittest.TestCase):
    def test_named_wearable_filters_never_mix_categories(self):
        with tempfile.TemporaryDirectory() as directory:
            inv=LocalInventory(Path(directory)/'inventory.json');inv.data['activeUserId']=42
            for kind,name in ASSET_NAMES.items():
                key=str(kind)
                inv.data['metadata'][key]={'id':1000+kind,'name':name,'assetTypeId':kind,'itemType':'Asset'}
                inv.data['purchases'].append({'userId':42,'collectibleItemId':key,'created':'2026-01-01'})
            for kind,name in ASSET_NAMES.items():
                with self.subTest(name=name):
                    result=inv.merge('inventory.roblox.com','/v2/users/42/inventory?assetType='+name,{'data':[]})
                    self.assertEqual([row['assetId'] for row in result['data']],[1000+kind])
                    result=inv.merge('avatar.roblox.com','/v1/avatar-inventory?itemCategories[0].itemType=asset&itemCategories[0].itemSubType='+name,{'avatarInventoryItems':[]})
                    self.assertEqual([row['itemId'] for row in result['avatarInventoryItems']],[1000+kind])
            original={'data':[]}
            self.assertIs(inv.merge('inventory.roblox.com','/v2/users/42/inventory?assetType=FutureUnknownCategory',original),original)
            native={'avatarInventoryItems':[]}
            for query in ('itemSubType=Unknown','itemCategories[0].itemSubType=Unknown',
                          'itemCategories[0].itemType=Unknown&itemCategories[0].itemSubType=0'):
                self.assertIs(inv.merge('avatar.roblox.com','/v1/avatar-inventory?'+query,native),native)
            for name in ('JacketAccessory','DressSkirtAccessory','EyeMakeup'):
                query=urlencode({'itemCategories':json.dumps([{'itemType':'asset','itemSubType':name}])})
                result=inv.merge('avatar.roblox.com','/v1/avatar-inventory?'+query,native)
                self.assertEqual([row['itemId'] for row in result['avatarInventoryItems']],[1000+next(k for k,v in ASSET_NAMES.items() if v==name)])
            for raw in ('not-json','[{"itemType":"asset","itemSubType":"Unknown"}]'):
                query=urlencode({'itemCategories':raw})
                self.assertIs(inv.merge('avatar.roblox.com','/v1/avatar-inventory?'+query,native),native)

if __name__=='__main__':unittest.main()
