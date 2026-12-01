"""Regression checks for the displayed-100000 / spendable-zero mismatch."""
import gc
import io
import json
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from local_inventory import LocalInventory
from local_robux_display import BalanceDisplay, DisplaySettings
from test_local_purchase_workflow import seed
from xmodz_services import XmodzLocalService
from xmodz_desktop import XmodzDesktop


class WalletLinkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root/'local-inventory.json'
        inv = seed(self.path)
        inv.data['previewBalance'] = 0
        inv.data['metadata']['hat']['price'] = 90
        inv.save()
        self.settings = DisplaySettings(self.root/'local-robux-display.json')
        self.settings.apply(True,100000)
        self.service = XmodzLocalService(self.path,self.root/'settings.json')
        self.display = BalanceDisplay(self.settings,self.root/'evidence')
        self.display.process('users.roblox.com','/v1/users/authenticated','GET',200,[],b'{"id":42}')

    def balance_response(self, path='/v1/user/currency'):
        return self.display.process('economy.roblox.com',path,'GET',200,[],b'{"robux":0,"price":90}')

    def test_initial_link_seeds_empty_wallet_once_without_deleting_history(self):
        inv = LocalInventory(self.path)
        inv.data['purchases'].append({'userId':42,'collectibleItemId':'old-shirt','price':20,'simulation':True})
        inv.save()
        self.service.link_local_spending_balance()
        self.assertEqual(self.service.preview_balance(),100000)
        self.assertEqual(len(self.service.purchase_history()),1)
        self.assertEqual(self.settings.read()['source'],'wallet')
        self.assertEqual(json.loads(self.balance_response())['robux'],100000)

    def test_link_does_not_refill_wallet_after_spending_to_zero(self):
        self.service.link_local_spending_balance()
        self.service.set_preview_balance(0)
        self.service.link_local_spending_balance()
        self.assertEqual(self.service.preview_balance(),0)
        self.assertEqual(json.loads(self.balance_response())['robux'],0)

    def test_existing_nonzero_wallet_is_preserved(self):
        self.service.set_preview_balance(1234)
        self.service.link_local_spending_balance()
        self.assertEqual(self.service.preview_balance(),1234)
        self.assertEqual(self.service.custom_robux_display()['amount'],1234)

    def test_fresh_authenticated_identity_selects_the_correct_local_profile(self):
        observed = BalanceDisplay(self.settings,self.root/'robux-display')
        observed.process('users.roblox.com','/v1/users/authenticated/app-launch-info','GET',200,[],b'{"id":99}')
        self.service.link_local_spending_balance()
        self.assertEqual(self.service.user_id,99)
        self.service.purchase_local('hat')
        self.assertEqual(self.service.inventory.data['purchases'][-1]['userId'],99)

    def test_linking_corrupt_inventory_never_replaces_it_with_empty_state(self):
        self.path.write_text('{')
        with self.assertRaises(ValueError):
            self.service.link_local_spending_balance()
        self.assertEqual(self.path.read_text(),'{')

    def test_90_purchase_updates_both_supported_balance_sources_and_preserves_prices(self):
        self.service.link_local_spending_balance()
        self.service.purchase_local('hat')
        self.assertEqual(self.service.preview_balance(),99910)
        for path in ('/v1/user/currency','//v1/users/42/currency'):
            self.assertEqual(json.loads(self.balance_response(path)),{'robux':99910,'price':90})
        self.assertEqual(self.service.inventory.data['metadata']['hat']['price'],90)

    def test_cancel_and_failed_purchase_keep_wallet_display_unchanged(self):
        self.service.link_local_spending_balance()
        quote = self.service.prepare_purchase('hat')
        self.assertEqual(json.loads(self.balance_response())['robux'],100000)
        with patch('local_inventory.os.replace',side_effect=OSError('injected disk failure')):
            with self.assertRaises(OSError):
                self.service.confirm_purchase(quote)
        self.assertEqual(json.loads(self.balance_response())['robux'],100000)
        self.assertEqual(self.service.purchase_history(),[])

    def test_reset_restores_real_response_and_keeps_spending_wallet(self):
        self.service.link_local_spending_balance()
        self.service.purchase_local('hat')
        self.service.reset_custom_robux_display()
        self.assertEqual(self.balance_response(),b'{"robux":0,"price":90}')
        self.assertEqual(self.service.preview_balance(),99910)
        self.assertEqual(self.settings.read()['source'],'wallet')

    def test_wallet_account_must_match_observed_account(self):
        self.service.link_local_spending_balance()
        self.display.user_id = 99
        self.assertEqual(self.balance_response(),b'{"robux":0,"price":90}')

    def test_missing_corrupt_or_negative_wallet_never_falls_back_to_static_amount(self):
        self.service.link_local_spending_balance()
        for body in ('{','[]','{"activeUserId":42,"previewBalance":-1}',
                     '{"activeUserId":42,"previewBalance":true}'):
            self.path.write_text(body)
            self.assertEqual(self.balance_response(),b'{"robux":0,"price":90}')
        self.path.unlink()
        self.assertEqual(self.balance_response(),b'{"robux":0,"price":90}')

    def test_persistence_in_fresh_process(self):
        self.service.link_local_spending_balance()
        self.service.purchase_local('hat')
        code = ('import json,sys; from pathlib import Path; from xmodz_services import XmodzLocalService; '
                's=XmodzLocalService(Path(sys.argv[1])); print(json.dumps(s.custom_robux_display()))')
        result = subprocess.run([sys.executable,'-c',code,str(self.path)],capture_output=True,text=True,check=True)
        self.assertEqual(json.loads(result.stdout)['amount'],99910)

    def test_applying_wallet_amount_does_not_recharge_purchase_history(self):
        self.service.link_local_spending_balance()
        self.service.purchase_local('hat')
        self.service.set_custom_robux_display(True,500000,'wallet')
        self.assertEqual(self.service.preview_balance(),500000)
        self.assertEqual(self.service.purchase_history()[0]['price'],90)

    def test_invalid_apply_does_not_change_wallet_or_settings(self):
        original, config = self.path.read_bytes(), self.settings.path.read_bytes()
        for enabled, amount, source in ((True,-1,'wallet'),(1,1000,'wallet'),(True,1000,'invalid')):
            with self.assertRaises(ValueError):
                self.service.set_custom_robux_display(enabled,amount,source)
            self.assertEqual(self.path.read_bytes(),original)
            self.assertEqual(self.settings.path.read_bytes(),config)

    def test_catalog_id_and_link_parser(self):
        for value,expected in ((123,('Asset',123)),('https://www.roblox.com/catalog/123/Hat',('Asset',123)),
                               ('https://roblox.com/bundles/456/Head?source=search',('Bundle',456))):
            self.assertEqual(self.service.catalog_reference(value),expected)
        for value in ('0','-1','https://example.com/catalog/123','http://www.roblox.com/catalog/123',
                      'https://www.roblox.com.evil.test/catalog/123','https://a@www.roblox.com/catalog/123',
                      'https://www.roblox.com/users/123/profile'):
            with self.assertRaises(ValueError):
                self.service.catalog_reference(value)

    def test_asset_and_bundle_loader_use_public_get_only(self):
        cases = [('https://www.roblox.com/catalog/888/Hat',{'id':888,'name':'Hat','assetType':8,'price':90},'Asset'),
                 ('https://www.roblox.com/bundles/777/Body',{'id':777,'name':'Body','bundleType':'BodyParts',
                  'product':{'priceInRobux':90},'items':[{'id':889,'type':'Asset','assetTypeId':27}]},'Bundle')]
        for link,payload,kind in cases:
            response = io.BytesIO(json.dumps(payload).encode())
            with patch('xmodz_services.urllib.request.urlopen',return_value=response) as request:
                row = self.service.fetch_catalog_item(link)
            self.assertEqual(row['price'],90)
            self.assertEqual(row['itemType'],kind)
            self.assertEqual(request.call_args.args[0].get_method(),'GET')


class LinkedWalletTkFlow(unittest.TestCase):
    def test_actual_buy_now_90_debits_linked_wallet_and_display(self):
        gc.collect()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'local-inventory.json'
            inv = seed(path)
            inv.data['previewBalance'] = 0
            inv.data['metadata']['hat']['price'] = 90
            inv.save()
            settings = DisplaySettings(path.parent/'local-robux-display.json')
            settings.apply(True,100000)
            service = XmodzLocalService(path,path.parent/'settings.json')
            service.link_local_spending_balance()
            try:
                app = XmodzDesktop(service)
            except tk.TclError as error:
                self.skipTest(str(error))
            app.withdraw()
            viewer = None
            try:
                app.show_page('Marketplace')
                app.market_tree.selection_set('hat')
                app._buy_selected()
                viewer = app._item_viewers['hat']
                viewer.buy_button.invoke()
                viewer.confirm_button.invoke()
                deadline = time.monotonic()+8
                while viewer.busy or viewer.callbacks:
                    app.update()
                    if time.monotonic()>deadline:
                        self.fail('The linked local purchase did not complete')
                    time.sleep(.01)
                self.assertEqual(service.preview_balance(),99910)
                self.assertIn('99,910',viewer.balance_label.cget('text'))
                self.assertEqual(viewer.last_receipt['price'],90)
                app.show_page('Custom Robux Display')
                self.assertTrue(app.robux_display_wallet.get())
                self.assertEqual(app.robux_display_amount.get(),'99910')
            finally:
                app.destroy()
                viewer = None
                app = None
                gc.collect()


if __name__ == '__main__':
    unittest.main()
