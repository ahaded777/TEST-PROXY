import json
import tempfile
import unittest
from pathlib import Path
from local_inventory import LocalInventory


class StartupNoticeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)
        self.inventory=LocalInventory(self.path/'inventory.json')
        self.text='XMODZ PROXY — Local customization active'
        self.config=self.path/'local-startup-notice.json'
        self.config.write_text(json.dumps({'enabled':True,'text':self.text}))
        self.route='/maintenance-status/v1/alerts/alert-info'

    def test_inactive_notice_gets_local_text_without_mutating_original(self):
        original={'IsVisible':False,'Text':'','LinkUrl':''}
        result=self.inventory.merge('apis.roblox.com',self.route,original)
        self.assertEqual(result,{'IsVisible':True,'Text':self.text,'LinkUrl':''})
        self.assertFalse(original['IsVisible'])
        self.assertEqual(self.inventory.startup_notice_preview('apis.roblox.com',self.route,result),result)

    def test_real_alert_and_link_are_preserved_and_other_routes_unchanged(self):
        original={'IsVisible':True,'Text':'Scheduled maintenance','LinkUrl':'https://status.roblox.com'}
        result=self.inventory.startup_notice_preview('apis.roblox.com',self.route,original)
        self.assertEqual(result['Text'],'Scheduled maintenance | '+self.text)
        self.assertEqual(result['LinkUrl'],original['LinkUrl'])
        self.assertIs(self.inventory.startup_notice_preview('other.example',self.route,original),original)
        self.assertIs(self.inventory.startup_notice_preview('apis.roblox.com','/modals-api/v1/modal',original),original)
        self.config.write_text('{"enabled":false}')
        self.assertIs(self.inventory.startup_notice_preview('apis.roblox.com',self.route,original),original)


if __name__=='__main__':unittest.main()
