import copy
import json
import tempfile
import unittest
from pathlib import Path
from local_inventory import LocalInventory


class ProfileBadgePreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)
        self.inventory=LocalInventory(self.path/'inventory.json')
        self.inventory.data['activeUserId']=42
        (self.path/'local-profile-badges.json').write_text(json.dumps({
            'accounts':{'42':{'plusBadgePreview':True}}}))
        self.body={'profileDetails':[
            {'userId':42,'hasRobloxSubscription':False,'isVerified':False,
             'names':{'username':'test','displayName':'Test User','combinedName':'Test User'}},
            {'userId':99,'hasRobloxSubscription':False,'isVerified':False,
             'names':{'username':'other','displayName':'Other User'}}],'errors':[]}

    def test_own_profile_gets_labeled_cosmetic_badge_only(self):
        original=copy.deepcopy(self.body)
        result=self.inventory.merge('apis.roblox.com','/user-profile-api/v1/user/profiles/get-profiles',self.body)
        self.assertTrue(result['profileDetails'][0]['hasRobloxSubscription'])
        self.assertEqual(result['profileDetails'][0]['names'],original['profileDetails'][0]['names'])
        self.assertFalse(result['profileDetails'][0]['isVerified'])
        self.assertEqual(result['profileDetails'][1],original['profileDetails'][1])
        self.assertEqual(self.body,original)

    def test_another_account_is_unchanged(self):
        self.body['profileDetails']=self.body['profileDetails'][1:]
        self.assertIs(self.inventory.profile_badge_preview('apis.roblox.com',
            '/user-profile-api/v1/user/profiles/get-profiles',self.body),self.body)

    def test_home_launch_diagnostic_preserves_membership_and_private_values(self):
        value={'userId':42,'hasRobloxSubscription':False,'token':'private-test-value'}
        original=copy.deepcopy(value)
        path='/v1/users/authenticated/app-launch-info'
        result=self.inventory.merge('users.roblox.com',path,value)
        self.assertEqual(result,original)
        raw=(self.path/'home-display-schema.json').read_text()
        self.assertNotIn('private-test-value',raw)
        self.assertEqual(json.loads(raw)['schema']['hasRobloxSubscription'],'bool')
        self.assertFalse(json.loads(raw)['response_modified'])

    def test_legacy_profile_header_keeps_badge_consistent_without_name_changes(self):
        legacy={'profileId':42,'components':{'UserProfileHeader':{'userId':42,
            'isPremium':False,'names':{'primaryName':'Test User'}}}}
        result=self.inventory.profile_badge_preview('apis.roblox.com',
            '/profile-platform-api/v1/profiles/get',legacy)
        self.assertTrue(result['components']['UserProfileHeader']['isRobloxPlus'])
        self.assertFalse(result['components']['UserProfileHeader']['isPremium'])
        self.assertEqual(result['components']['UserProfileHeader']['names'],legacy['components']['UserProfileHeader']['names'])
        self.assertFalse(legacy['components']['UserProfileHeader']['isPremium'])

    def test_home_launch_preview_changes_only_plus_field_when_enabled(self):
        (self.path/'local-profile-badges.json').write_text(json.dumps({
            'defaults':{'plusLaunchPreview':True}}))
        value={'id':42,'hasRobloxSubscription':False,'isPremium':False,
               'displayName':'Test User','name':'test','countryCode':'XX'}
        original=copy.deepcopy(value)
        path='/v1/users/authenticated/app-launch-info'
        result=self.inventory.merge('users.roblox.com',path,value)
        self.assertTrue(result['hasRobloxSubscription'])
        self.assertEqual({**result,'hasRobloxSubscription':False},original)
        self.assertEqual(value,original)
        self.assertIs(self.inventory.home_plus_preview('apis.roblox.com',path,value),value)
        self.assertIs(self.inventory.home_plus_preview('users.roblox.com','/v1/users/authenticated',value),value)
        self.inventory.data['activeUserId']=99
        self.assertIs(self.inventory.home_plus_preview('users.roblox.com',path,value),value)
        (self.path/'local-profile-badges.json').write_text(json.dumps({
            'defaults':{'plusLaunchPreview':True},'accounts':{'42':{'plusLaunchPreview':False}}}))
        self.inventory.data['activeUserId']=42
        self.assertIs(self.inventory.home_plus_preview('users.roblox.com',path,value),value)

    def test_refresh_that_omits_optional_badge_field_keeps_own_preview(self):
        del self.body['profileDetails'][0]['hasRobloxSubscription']
        result=self.inventory.profile_badge_preview('apis.roblox.com',
            '/user-profile-api/v1/user/profiles/get-profiles/',self.body)
        self.assertTrue(result['profileDetails'][0]['hasRobloxSubscription'])
        self.assertFalse(result['profileDetails'][1]['hasRobloxSubscription'])

    def test_entitlements_and_checkout_are_never_modified(self):
        for host,path in [('premiumfeatures.roblox.com','/v1/users/42/validate-membership'),
                          ('apis.roblox.com','/subscriptions/v1/status'),
                          ('apis.roblox.com','/checkout/v1/offers')]:
            self.assertIs(self.inventory.profile_badge_preview(host,path,self.body),self.body)

    def test_preview_is_idempotent_and_can_be_disabled(self):
        path='/user-profile-api/v1/user/profiles/get-profiles'
        first=self.inventory.profile_badge_preview('apis.roblox.com',path,self.body)
        second=self.inventory.profile_badge_preview('apis.roblox.com',path,first)
        self.assertEqual(first,second)
        (self.path/'local-profile-badges.json').write_text('{"accounts":{}}')
        self.assertIs(self.inventory.profile_badge_preview('apis.roblox.com',path,self.body),self.body)

    def test_all_three_previews_are_scoped_to_own_profile(self):
        (self.path/'local-profile-badges.json').write_text(json.dumps({'accounts':{'42':{
            'plusBadgePreview':True,'verifiedBadgePreview':True,'staffBadgePreview':True}}}))
        legacy={'profileId':42,'components':{'UserProfileHeader':{'userId':42,
            'isPremium':False,'isVerified':False,'isRobloxAdmin':False,
            'names':{'primaryName':'Test User'}},'Actions':{'canModerate':False}}}
        result=self.inventory.profile_badge_preview('apis.roblox.com','/profile-platform-api/v1/profiles/get',legacy)
        header=result['components']['UserProfileHeader']
        self.assertTrue(all(header[field] for field in ('isRobloxPlus','isVerified','isRobloxAdmin')))
        self.assertFalse(header['isPremium'])
        self.assertEqual(header['names'],legacy['components']['UserProfileHeader']['names'])
        self.assertEqual(result['components']['Actions'],legacy['components']['Actions'])
        modern=self.inventory.profile_badge_preview('apis.roblox.com','/user-profile-api/v1/user/profiles/get-profiles',self.body)
        self.assertTrue(modern['profileDetails'][0]['isVerified'])
        self.assertTrue(modern['profileDetails'][0]['hasRobloxSubscription'])
        self.assertNotIn('isRobloxAdmin',modern['profileDetails'][0])
        self.assertEqual(modern['profileDetails'][1],self.body['profileDetails'][1])
        legacy['profileId']=99;legacy['components']['UserProfileHeader']['userId']=99
        self.assertIs(self.inventory.profile_badge_preview('apis.roblox.com',
            '/profile-platform-api/v1/profiles/get',legacy),legacy)

    def test_verified_preview_can_be_enabled_independently(self):
        (self.path/'local-profile-badges.json').write_text('{"accounts":{"42":{"verifiedBadgePreview":true}}}')
        result=self.inventory.profile_badge_preview('apis.roblox.com',
            '/user-profile-api/v1/user/profiles/get-profiles',self.body)
        self.assertTrue(result['profileDetails'][0]['isVerified'])
        self.assertFalse(result['profileDetails'][0]['hasRobloxSubscription'])

    def test_defaults_follow_signed_in_account_without_modifying_other_profiles(self):
        (self.path/'local-profile-badges.json').write_text(json.dumps({'defaults':{
            'plusBadgePreview':True,'verifiedBadgePreview':True,'staffBadgePreview':True},'accounts':{}}))
        path='/user-profile-api/v1/user/profiles/get-profiles'
        first=self.inventory.profile_badge_preview('apis.roblox.com',path,self.body)
        self.assertTrue(first['profileDetails'][0]['isVerified'])
        self.assertFalse(first['profileDetails'][1]['isVerified'])
        self.inventory.data['activeUserId']=99
        second=self.inventory.profile_badge_preview('apis.roblox.com',path,self.body)
        self.assertFalse(second['profileDetails'][0]['isVerified'])
        self.assertTrue(second['profileDetails'][1]['isVerified'])
        self.assertTrue(second['profileDetails'][1]['hasRobloxSubscription'])

    def test_account_can_override_default_preview(self):
        (self.path/'local-profile-badges.json').write_text(json.dumps({
            'defaults':{'verifiedBadgePreview':True},'accounts':{'42':{'verifiedBadgePreview':False}}}))
        self.assertIs(self.inventory.profile_badge_preview('apis.roblox.com',
            '/user-profile-api/v1/user/profiles/get-profiles',self.body),self.body)

    def test_defaults_require_known_signed_in_account(self):
        (self.path/'local-profile-badges.json').write_text('{"defaults":{"verifiedBadgePreview":true}}')
        self.inventory.data['activeUserId']=None
        self.assertIs(self.inventory.profile_badge_preview('apis.roblox.com',
            '/user-profile-api/v1/user/profiles/get-profiles',self.body),self.body)


if __name__=='__main__':unittest.main()
