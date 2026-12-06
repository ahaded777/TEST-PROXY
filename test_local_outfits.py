import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from hpack import Encoder,Decoder
import local_outfits
from local_inventory import LocalInventory
from session_currency_proxy import HTTP1,HTTP2,frame
from test_session_purchase_mock import frames


class LocalOutfitTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)
        self.inv=LocalInventory(self.path/'inventory.json')
        self.inv.data.update(activeUserId=42,localAvatars={'42':{'assets':[{'id':123,'assetType':{'id':27}}],
            'scales':{'height':0.9},'bodyColors':{'headColor':'abcdef'},'playerAvatarType':'R15'}},
            localAvatarConfigurations={'42':{'emotes':[{'assetId':456,'position':1}]}})
        self.session=SimpleNamespace(inventory=self.inv,edit=True,simulate_purchases=True,
            capture_purchases=False,capture_avatar_assets=False,host='avatar.roblox.com',output=self.path,balance=100)

    def test_new_armor_preset_is_visible_to_an_existing_relay_and_restores_full_model(self):
        armor={'id':6501,'assetType':{'id':65},'meta':{'order':1,'puffiness':'1.0000'}}
        self.inv.data['localAvatars']['42']['assets'].append(armor);self.inv.save()
        editor=LocalInventory(self.inv.path)
        identifier=local_outfits.handle(editor,'POST','/v4/outfits/create',{'name':'Armor R15'})['id']
        self.assertNotIn(str(identifier),self.inv.data.get('localOutfits',{}).get('42',{}))
        self.assertTrue(local_outfits.intercepted(self.inv,'avatar.roblox.com','GET',f'/v4/outfits/{identifier}/details'))
        listed=self.inv.merge('avatar.roblox.com',
            '/v1/avatar-inventory?itemCategories[0].itemType=outfit&itemCategories[0].itemSubType=3',{'avatarInventoryItems':[]})
        row=next(r for r in listed['avatarInventoryItems'] if r['itemId']==identifier)
        shown=next(a for a in row['outfitDetail']['assets'] if a['id']==armor['id'])
        self.assertEqual(shown['assetType'],armor['assetType']);self.assertEqual(shown['meta'],armor['meta'])
        self.inv.data['localAvatars']['42'].update(playerAvatarType='R6',assets=[]);self.inv.save()
        local_outfits.handle(self.inv,'POST',f'/v1/outfits/{identifier}/wear',{})
        restored=self.inv.data['localAvatars']['42']
        self.assertEqual(restored['playerAvatarType'],'R15');self.assertIn(armor,restored['assets'])
        self.inv.data['activeUserId']=99;self.inv.save()
        self.assertTrue(local_outfits.intercepted(self.inv,'avatar.roblox.com','POST',f'/v1/outfits/{identifier}/wear'))
        with self.assertRaises(ValueError):local_outfits.handle(self.inv,'POST',f'/v1/outfits/{identifier}/wear',{})

    def test_refresh_cannot_project_another_accounts_outfits_into_an_old_owner_request(self):
        self.inv.save();other=LocalInventory(self.inv.path)
        other.data['activeUserId']=99
        other.data['localAvatars']['99']={'assets':[],'playerAvatarType':'R15'}
        local_outfits.handle(other,'POST','/v4/outfits/create',{'name':'Other account'})
        original={'data':[]}
        self.assertEqual(local_outfits.merge(self.inv,'avatar.roblox.com','/v1/users/42/outfits',original),original)
        inventory={'avatarInventoryItems':[]}
        self.assertEqual(local_outfits.merge(self.inv,'avatar.roblox.com',
            '/v1/avatar-inventory?userId=42&itemCategories[0].itemType=outfit',inventory),inventory)

    def test_snapshot_survives_changes_reload_and_is_account_scoped(self):
        created=local_outfits.handle(self.inv,'POST','/v4/outfits/create',{'name':'My outfit'})
        identifier=created['id']
        self.inv.data['localAvatars']['42']['assets']=[]
        self.inv.save();self.inv=LocalInventory(self.path/'inventory.json')
        details=local_outfits.handle(self.inv,'GET',f'/v4/outfits/{identifier}/details',{})
        self.assertEqual(details['avatarModel']['assets'][0]['id'],123)
        self.assertEqual(details['bodyColor3s']['headColor3'],'abcdef')
        listing=self.inv.merge('avatar.roblox.com','/v3/outfits?outfitType=Avatar',{'data':[]})
        self.assertEqual(listing['data'][0]['id'],identifier)
        self.assertEqual(self.inv.merge('avatar.roblox.com','/v3/outfits?outfitType=Makeup',{'data':[]}),{'data':[]})
        local_outfits.handle(self.inv,'POST',f'/v1/outfits/{identifier}/wear',{})
        self.assertEqual(self.inv.data['localAvatars']['42']['assets'][0]['id'],123)
        self.assertEqual(self.inv.data['localAvatarConfigurations']['42']['emotes'][0]['assetId'],456)
        self.inv.data['activeUserId']=99
        self.assertEqual(self.inv.merge('avatar.roblox.com','/v3/outfits',{'data':[]}),{'data':[]})
        with self.assertRaises(ValueError):local_outfits.handle(self.inv,'GET',f'/v4/outfits/{identifier}/details',{})

    def test_http1_creation_is_blocked_and_returns_outfit_identifier(self):
        http=HTTP1(self.session);body=b'{"name":"Test outfit"}'
        request=b'POST /v4/outfits/create HTTP/1.1\r\nHost: avatar.roblox.com\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body
        upstream=http.feed(request,True)
        self.assertTrue(upstream.startswith(b'GET '))
        self.assertNotIn(body,upstream)
        response=http.feed(b'HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n',False)
        result=json.loads(response.split(b'\r\n\r\n')[1])
        self.assertGreater(result['id'],local_outfits.BASE_ID)
        self.assertEqual(len(local_outfits.entries(self.inv)),1)

    def test_http2_creation_and_local_details_are_intercepted(self):
        http=HTTP2(self.session);encoder=Encoder();server=Encoder()
        body=b'{"name":"Cart outfit"}'
        upstream=http.feed(HTTP2.PREFACE+frame(1,4,1,encoder.encode([
            (':method','POST'),(':scheme','https'),(':authority','avatar.roblox.com'),(':path','/v4/outfits/create')]))+frame(0,1,1,body),True)
        self.assertFalse(any(kind==0 for kind,flags,stream,payload in frames(upstream)))
        response=http.feed(frame(1,5,1,server.encode([(':status','404')])),False)
        created=json.loads(b''.join(payload for kind,flags,stream,payload in frames(response) if kind==0))
        self.assertTrue(local_outfits.intercepted(self.inv,'avatar.roblox.com','GET',f'/v4/outfits/{created["id"]}/details'))
        self.assertFalse(local_outfits.intercepted(self.inv,'avatar.roblox.com','POST','/v1/outfits/123/delete'))
        self.assertFalse(local_outfits.intercepted(self.inv,'avatar.roblox.com','GET','/v4/outfits/6544025917736581/details'))

    def test_rename_update_and_delete_only_local_snapshot(self):
        identifier=local_outfits.handle(self.inv,'POST','/v4/outfits/create',{'name':'Before'})['id']
        local_outfits.handle(self.inv,'POST',f'/v1/outfits/{identifier}/rename',{'name':'After'})
        self.assertEqual(local_outfits.entries(self.inv)[str(identifier)]['name'],'After')
        self.inv.data['localAvatars']['42']['assets']=[]
        local_outfits.handle(self.inv,'POST',f'/v1/outfits/{identifier}/update',{})
        self.assertEqual(local_outfits.entries(self.inv)[str(identifier)]['avatarModel']['assets'],[])
        local_outfits.handle(self.inv,'POST',f'/v1/outfits/{identifier}/delete',{})
        self.assertEqual(local_outfits.entries(self.inv),{})

    def test_native_create_wrapper_and_v4_outfit_model(self):
        identifier=local_outfits.handle(self.inv,'POST','/v4/outfits/create',{
            'outfitDefinition':{'updateOutfitModel':{'name':'PINKY BOY','outfitType':'Avatar'}}})['id']
        row=local_outfits.handle(self.inv,'GET',f'/v4/outfits/{identifier}/details',{})
        self.assertEqual(row['outfitModel']['name'],'PINKY BOY')
        self.assertEqual(row['outfitModel']['assets'][0]['assetType']['id'],27)
        listed=self.inv.merge('avatar.roblox.com',
            '/v1/avatar-inventory?itemCategories[0].itemType=outfit&itemCategories[0].itemSubType=3',{'avatarInventoryItems':[]})
        self.assertEqual(listed['avatarInventoryItems'][0]['itemName'],'PINKY BOY')
        self.assertEqual(listed['avatarInventoryItems'][0]['itemCategory'],{'itemType':2,'itemSubType':3})
        self.assertEqual(listed['avatarInventoryItems'][0]['outfitDetail']['assets'][0]['id'],123)
        self.assertEqual(self.inv.merge('avatar.roblox.com',
            '/v1/avatar-inventory?itemCategories[0].itemType=asset&itemCategories[0].itemSubType=27',
            {'avatarInventoryItems':[]}),{'avatarInventoryItems':[]})

    def test_purchased_look_is_saved_once_with_bundle_parts_and_source_scales(self):
        look={'lookId':'123','name':'Bought avatar','avatarProperties':{'scale':{'height':0.8},
            'bodyColor3s':{'headColor3':'abcdef'}},'items':[
                {'itemType':'Bundle','assetsInBundle':[{'id':301,'assetType':27,'isIncluded':True},
                    {'id':302,'assetType':78,'isIncluded':False}]},
                {'itemType':'Asset','id':303,'assetType':11}]}
        local_outfits.save_purchased_look(self.inv,look)
        local_outfits.save_purchased_look(self.inv,look)
        rows=local_outfits.entries(self.inv)
        self.assertEqual(len(rows),1)
        model=next(iter(rows.values()))['avatarModel']
        self.assertEqual([a['id'] for a in model['assets']],[301,303])
        self.assertEqual(model['scales']['height'],0.8)
        self.assertEqual(model['bodyColors']['headColor'],'abcdef')

    def test_thumbnail_uses_real_source_image_for_own_local_outfit_only(self):
        identifier=local_outfits.handle(self.inv,'POST','/v4/outfits/create',{'name':'Test'})['id']
        local_outfits.entries(self.inv)[str(identifier)]['sourceOutfitId']=123
        (self.path/'outfit-source-thumbnails.json').write_text(json.dumps({'data':[
            {'targetId':123,'state':'Completed','imageUrl':'https://tr.rbxcdn.com/source.png','version':'TN3'}]}))
        body={'data':[{'targetId':identifier,'state':'Error','imageUrl':None},
            {'targetId':100,'state':'Completed','imageUrl':'real'}]}
        result=self.inv.merge('thumbnails.roblox.com','/v1/batch',body)
        self.assertEqual(result['data'][0]['imageUrl'],'https://tr.rbxcdn.com/source.png')
        self.assertEqual(result['data'][1],body['data'][1])
        self.assertIsNone(body['data'][0]['imageUrl'])
        self.inv.data['activeUserId']=99
        self.assertIs(self.inv.merge('thumbnails.roblox.com','/v1/batch',body),body)


if __name__=='__main__':unittest.main()
