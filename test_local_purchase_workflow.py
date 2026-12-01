"""Real disk transactions and Tk button callbacks; no Roblox purchase traffic."""
import copy
import gc
import json
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from local_inventory import LocalInventory
from local_purchase import LocalPurchaseEngine, PurchaseError
from xmodz_services import XmodzLocalService
from xmodz_desktop import XmodzDesktop


def seed(path):
    inv = LocalInventory(path)
    inv.data.update(activeUserId=42, previewBalance=10000, metadata={
        'hat': {'id':101,'name':'44 Robux Hat','itemType':'Asset','assetTypeId':8,'price':44},
        'shirt': {'id':102,'name':'44 Robux Shirt','itemType':'Asset','assetTypeId':11,'price':44},
        'pants': {'id':103,'name':'44 Robux Pants','itemType':'Asset','assetTypeId':12,'price':44},
        'hair': {'id':104,'name':'44 Robux Hair','itemType':'Asset','assetTypeId':41,'price':44},
        'face': {'id':105,'name':'44 Robux Face','itemType':'Asset','assetTypeId':18,'price':44},
        'emote': {'id':202,'name':'Local Emote','itemType':'Asset','assetTypeId':61,'price':44},
        'run': {'id':203,'name':'Run Animation','itemType':'Asset','assetTypeId':53,'price':44},
        'bundle': {'id':201,'name':'Body package','itemType':'Bundle','bundleType':1,'price':88,'items':[
            {'id':301,'name':'Torso','type':'Asset','assetTypeId':27},
            {'id':302,'name':'Head','type':'Asset','assetTypeId':17}]},
        'old-shirt': {'id':900,'name':'Previous shirt','itemType':'Asset','assetTypeId':11,'price':20},
        'old-pants': {'id':901,'name':'Previous pants','itemType':'Asset','assetTypeId':12,'price':20},
        'old-hat': {'id':902,'name':'Previous hat','itemType':'Asset','assetTypeId':8,'price':20}},
        localAvatars={'42':{'playerAvatarType':'R15','scales':{'height':1},'assets':[
            {'id':900,'name':'Previous shirt','assetType':{'id':11}},
            {'id':901,'name':'Previous pants','assetType':{'id':12}},
            {'id':902,'name':'Previous hat','assetType':{'id':8}}]}})
    inv.save()
    # Deterministic thumbnail fixtures keep the UI tests fully offline.
    cache = path.parent/'item-thumbnails'
    cache.mkdir()
    for meta in inv.data['metadata'].values():
        Image.new('RGBA',(96,96),(meta['id'] % 255,90,170,255)).save(cache/f'{meta["itemType"].lower()}-{meta["id"]}.png')
    return inv


class LocalTransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'inventory.json'
        seed(self.path)
        self.service = XmodzLocalService(self.path, self.path.parent/'settings.json')
        self.engine = self.service.purchases

    def assert_code(self, code, operation):
        with self.assertRaises(PurchaseError) as error:
            operation()
        self.assertEqual(error.exception.code,code)

    def test_exact_44_charge_inventory_history_and_restart(self):
        before = copy.deepcopy(self.service.inventory.data['metadata'])
        quote = self.engine.quote('hat')
        self.assertEqual(quote.balance,10000)
        self.assertEqual(quote.item['price'],44)
        with patch('socket.create_connection',side_effect=AssertionError('Purchases must not use the network')):
            receipt = self.service.confirm_purchase(quote)
        self.assertEqual(receipt['balance'],9956)
        restarted = XmodzLocalService(self.path, self.path.parent/'settings.json')
        self.assertEqual(restarted.preview_balance(),9956)
        self.assertEqual(len(restarted.purchase_history()),1)
        self.assertEqual(restarted.purchase_history()[0]['assetTypeName'],'Hat')
        self.assertEqual(restarted.inventory.data['metadata'],before)
        self.assertEqual(restarted.inventory.data['purchases'][0]['origin'],'XMODZ-local-item-viewer')
        self.assertEqual(restarted.inventory.data['purchases'][0]['balanceBefore'],10000)

    def test_cancel_is_a_read_only_quote(self):
        before = self.path.read_bytes()
        self.engine.quote('hat')
        self.assertEqual(self.path.read_bytes(),before)

    def test_same_confirmation_is_idempotent(self):
        quote = self.engine.quote('hat')
        first = self.engine.confirm(quote)
        second = self.engine.confirm(quote)
        self.assertEqual(first['transactionId'],second['transactionId'])
        self.assertTrue(second['repeated'])
        self.assertEqual(second['balance'],9956)
        self.assertEqual(len(LocalInventory(self.path).data['purchases']),1)

    def test_second_purchase_and_alias_are_already_owned(self):
        self.service.purchase_local('hat')
        self.assert_code('AlreadyOwned',lambda:self.engine.quote('hat'))
        inv = LocalInventory(self.path)
        inv.data['metadata']['alias'] = dict(inv.data['metadata']['hat'])
        inv.save()
        self.assert_code('AlreadyOwned',lambda:self.engine.quote('alias'))

    def test_insufficient_balance_never_saves_or_goes_negative(self):
        self.service.set_preview_balance(43)
        quote = self.engine.quote('hat')
        before = self.path.read_bytes()
        self.assert_code('InsufficientBalance',lambda:self.engine.confirm(quote))
        self.assertEqual(self.path.read_bytes(),before)

    def test_concurrent_spend_rechecks_funds(self):
        self.service.set_preview_balance(60)
        hat, shirt = self.engine.quote('hat'), self.engine.quote('shirt')
        self.engine.confirm(hat)
        self.assert_code('InsufficientBalance',lambda:self.engine.confirm(shirt))
        self.assertEqual(LocalInventory(self.path).preview_balance(),16)

    def test_atomic_save_failure_rolls_back_everything(self):
        quote = self.engine.quote('bundle')
        before = self.path.read_bytes()
        with patch('local_inventory.os.replace',side_effect=PermissionError('injected disk failure')):
            with self.assertRaises(OSError):
                self.service.confirm_purchase(quote)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(self.service.preview_balance(),10000)
        self.assertEqual(self.service.purchase_history(),[])
        self.assertEqual(list(self.path.parent.glob('*.tmp')),[])

    def test_failed_transaction_can_retry_same_quote(self):
        quote = self.engine.quote('hat')
        with patch('local_inventory.os.replace',side_effect=OSError('disk unavailable')):
            with self.assertRaises(OSError):
                self.engine.confirm(quote)
        self.assertEqual(self.engine.confirm(quote)['balance'],9956)

    def test_price_or_item_change_requires_new_confirmation(self):
        for field,value in (('price',45),('id',999),('assetTypeId',11),('name','Changed item')):
            with self.subTest(field=field):
                quote = self.engine.quote('hat')
                inv = LocalInventory(self.path)
                old = inv.data['metadata']['hat'][field]
                inv.data['metadata']['hat'][field] = value
                inv.save()
                self.assert_code('ItemChanged',lambda:self.engine.confirm(quote))
                inv.data['metadata']['hat'][field] = old
                inv.save()

    def test_account_change_is_rejected(self):
        quote = self.engine.quote('hat')
        inv = LocalInventory(self.path)
        inv.data['activeUserId'] = 99
        inv.save()
        self.assert_code('AccountChanged',lambda:self.engine.confirm(quote))

    def test_invalid_price_id_category_and_state(self):
        original = copy.deepcopy(LocalInventory(self.path).data)
        for field,value,code in (('price',-1,'PriceUnavailable'),('price',1.5,'PriceUnavailable'),
                                 ('price',True,'PriceUnavailable'),('id',0,'InvalidItem'),
                                 ('assetTypeId',999,'UnsupportedCategory')):
            inv = LocalInventory(self.path)
            inv.data = copy.deepcopy(original)
            inv.data['metadata']['hat'][field] = value
            inv.save()
            self.assert_code(code,lambda:self.engine.quote('hat'))
        for invalid in (b'{',b'[]',b'{"metadata":[],"purchases":[]}'):
            self.path.write_bytes(invalid)
            self.assert_code('InvalidState',lambda:self.engine.quote('hat'))

    def test_zero_price_is_allowed_without_debit(self):
        inv = LocalInventory(self.path)
        inv.data['metadata']['hat']['price'] = 0
        inv.save()
        self.assertEqual(self.service.purchase_local('hat')['balance'],10000)

    def test_threads_do_not_double_purchase(self):
        quote = self.engine.quote('hat')
        quotes = [replace(quote,token=str(uuid.uuid4())) for _ in range(8)]
        def confirm(q):
            try:
                return LocalPurchaseEngine(self.path).confirm(q)['balance']
            except PurchaseError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(confirm,quotes))
        self.assertEqual(results.count(9956),1)
        self.assertEqual(results.count('AlreadyOwned'),7)

    def test_processes_do_not_double_purchase(self):
        quote = self.engine.quote('hat')
        code = ('import json,sys; from local_purchase import LocalPurchaseEngine,PurchaseQuote,PurchaseError; '
                'q=PurchaseQuote(**json.loads(sys.argv[2])); e=LocalPurchaseEngine(sys.argv[1]);\n'
                'try: print(e.confirm(q)["balance"])\n'
                'except PurchaseError as x: print(x.code)')
        processes = [subprocess.Popen([sys.executable,'-c',code,str(self.path),
            json.dumps(asdict(replace(quote,token=str(uuid.uuid4()))))],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            for _ in range(4)]
        results = []
        for process in processes:
            out, err = process.communicate(timeout=30)
            self.assertEqual(process.returncode,0,err)
            results.append(out.strip())
        self.assertEqual(results.count('9956'),1)
        self.assertEqual(results.count('AlreadyOwned'),3)
        self.assertEqual(len(LocalInventory(self.path).data['purchases']),1)

    def test_stale_relay_or_desktop_snapshot_cannot_erase_purchase(self):
        stale = LocalInventory(self.path)
        self.service.purchase_local('hat')
        stale.data['previewBalance'] = 1
        with self.assertRaisesRegex(OSError,'changed in another process'):
            stale.save()
        self.assertEqual(LocalInventory(self.path).preview_balance(),9956)

    def test_stale_metadata_observer_preserves_committed_wallet_and_ledger(self):
        observer = LocalInventory(self.path)
        self.service.purchase_local('hat')
        observer.data['metadata']['shirt']['name'] = 'New public catalog name'
        observer.save()
        restored = LocalInventory(self.path)
        self.assertEqual(restored.preview_balance(),9956)
        self.assertEqual(len(restored.data['purchases']),1)
        self.assertEqual(restored.data['metadata']['shirt']['name'],'New public catalog name')

    def test_legacy_wallet_writer_reloads_before_spending_same_balance(self):
        legacy = LocalInventory(self.path)
        self.service.purchase_local('hat')
        legacy.record('/marketplace-sales/v1/item/shirt/purchase-item',{'expectedPurchaserId':42,'expectedPrice':44})
        restored = LocalInventory(self.path)
        self.assertEqual(restored.preview_balance(),9912)
        self.assertEqual(len(restored.data['purchases']),2)

    def test_bundle_is_one_charge_with_correct_component_categories(self):
        self.service.purchase_local('bundle')
        self.assertEqual(self.service.preview_balance(),9912)
        entries = self.service.purchase_history()
        self.assertEqual(len(entries),3)
        self.assertEqual({r['assetTypeName'] for r in entries},{'Bundle','Torso','Head'})
        self.service.equip_purchased_item('bundle')
        self.assertTrue({301,302} <= {a['id'] for a in self.service.avatar()['assets']})
        self.assert_code('AlreadyOwned',lambda:self.engine.quote('local-bundle-asset-301'))

    def test_purchase_equip_preserves_compatible_items_and_replaces_shirt_slot(self):
        self.service.purchase_local('hat')
        self.service.equip_purchased_item('hat')
        self.assertEqual({a['id'] for a in self.service.avatar()['assets']},{101,900,901,902})
        self.service.purchase_local('shirt')
        self.service.equip_purchased_item('shirt')
        self.assertEqual({a['id'] for a in self.service.avatar()['assets']},{101,102,901,902})
        destination = self.path.parent/'appearance.rbxlx'
        result = self.service.export_studio_preview(destination)
        self.assertEqual(result['cases'],1)
        self.assertIn('102',destination.read_text())
        self.assertIn('Shirt',destination.read_text())

    def test_animations_emotes_and_library_persist(self):
        self.service.purchase_local('run')
        self.service.purchase_local('emote')
        self.assertEqual({r['id'] for r in self.service.local_animation_items()},{202,203})
        self.service.equip_purchased_item('run')
        self.service.set_emote_slot(1,202)
        restored = XmodzLocalService(self.path)
        self.assertIn(203,{a['id'] for a in restored.avatar()['assets']})
        self.assertEqual(restored.emotes()[0]['assetId'],202)

    def test_setting_balance_does_not_recharge_history(self):
        self.service.purchase_local('hat')
        self.service.set_preview_balance(10000)
        self.assertEqual(self.service.preview_balance(),10000)
        self.assertEqual(self.service.purchase_history()[0]['price'],44)

    def test_fresh_process_reads_balance_inventory_history_and_avatar(self):
        self.service.purchase_local('hat')
        self.service.equip_purchased_item('hat')
        code = ('import json,sys; from xmodz_services import XmodzLocalService; '
                'from pathlib import Path; s=XmodzLocalService(Path(sys.argv[1])); '
                'print(json.dumps({"balance":s.preview_balance(),"history":s.purchase_history(),'
                '"assets":[a["id"] for a in s.avatar()["assets"]]}))')
        result = subprocess.run([sys.executable,'-c',code,str(self.path)],capture_output=True,text=True,check=True)
        data = json.loads(result.stdout)
        self.assertEqual(data['balance'],9956)
        self.assertEqual(data['history'][0]['id'],101)
        self.assertIn(101,data['assets'])

    def test_history_uses_immutable_item_snapshot(self):
        self.service.purchase_local('hat')
        inv = LocalInventory(self.path)
        inv.data['metadata']['hat'].update(price=999,name='New name',assetTypeId=11)
        inv.save()
        self.service.refresh()
        row = self.service.purchase_history()[0]
        self.assertEqual(row['price'],44)
        self.assertEqual(row['assetTypeName'],'Hat')
        self.assertIn('44 Robux Hat',row['name'])


class RealTkPurchaseTests(unittest.TestCase):
    def setUp(self):
        gc.collect()  # Destroyed Tk cycles must be finalized on the GUI thread.
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'inventory.json'
        seed(self.path)
        self.service = XmodzLocalService(self.path,self.path.parent/'settings.json')
        try:
            self.app = XmodzDesktop(self.service)
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.close_app)
        self.app.withdraw()

    def close_app(self):
        # Complete the offline thumbnail jobs before disposing the interpreter.
        deadline = time.monotonic()+8
        while any(v.callbacks for v in self.app._item_viewers.values() if not v.closed):
            self.app.update()
            if time.monotonic() > deadline:
                break
            time.sleep(.01)
        self.app.destroy()
        self.app = None
        self.viewer = None
        gc.collect()

    def open_item(self, key='hat'):
        self.app.show_page('Marketplace')
        self.app.market_tree.selection_set(key)
        self.app._buy_selected()
        self.viewer = self.app._item_viewers[key]
        self.app.update()
        return self.viewer

    def wait_for(self, condition):
        deadline = time.monotonic()+8
        while not condition():
            self.app.update()
            if time.monotonic() > deadline:
                self.fail('The real purchase UI did not complete its asynchronous operation')
            time.sleep(.01)

    def test_complete_click_cancel_confirm_44_equip_restart_flow(self):
        viewer = self.open_item()
        self.wait_for(lambda:hasattr(viewer.item_image,'image'))
        self.assertIn('44',viewer.buy_button.cget('text'))
        before = self.path.read_bytes()
        viewer.buy_button.invoke()
        self.app.update()
        self.assertTrue(viewer.confirmation.winfo_exists())
        viewer.cancel_button.invoke()
        self.assertEqual(self.path.read_bytes(),before)
        viewer.buy_button.invoke()
        viewer.confirm_button.invoke()
        viewer.confirm_button.invoke()  # Disabled immediately on the first click.
        self.wait_for(lambda:not viewer.busy and hasattr(viewer,'last_receipt'))
        self.assertEqual(self.service.preview_balance(),9956)
        self.assertIn('successful',viewer.dialog_status.cget('text'))
        self.assertEqual(len(self.service.purchase_history()),1)
        viewer.confirm_button.invoke()  # Equip Now, through the actual UI callback.
        self.app.update()
        self.assertIn(101,viewer.preview_asset_ids)
        self.assertEqual({a['id'] for a in self.service.avatar()['assets']},{101,900,901,902})
        self.app.show_page('Inventory')
        self.assertEqual(len(self.app.inventory_tree.get_children()),1)
        restarted = XmodzLocalService(self.path)
        self.assertEqual(restarted.preview_balance(),9956)
        self.assertEqual(restarted.purchase_history()[0]['id'],101)
        self.assertIn(101,{a['id'] for a in restarted.avatar()['assets']})

    def test_insufficient_funds_notification_without_mocked_dialogs(self):
        self.service.set_preview_balance(10)
        viewer = self.open_item()
        viewer.buy_button.invoke()
        viewer.confirm_button.invoke()
        self.wait_for(lambda:not viewer.busy)
        self.assertIn('InsufficientBalance',viewer.dialog_status.cget('text'))
        self.assertEqual(LocalInventory(self.path).preview_balance(),10)
        self.assertEqual(self.service.purchase_history(),[])

    def test_already_owned_notice_and_animation_library_ui(self):
        self.service.purchase_local('hat')
        viewer = self.open_item()
        viewer.open_confirmation()
        self.assertIn('AlreadyOwned',viewer.notice.cget('text'))
        self.service.purchase_local('run')
        self.app.show_page('Animations')
        self.assertIn('run',self.app._animation_lookup)

    def test_transaction_failure_notification_and_retry(self):
        viewer = self.open_item()
        viewer.buy_button.invoke()
        with patch('local_inventory.os.replace',side_effect=OSError('injected transaction failure')):
            viewer.confirm_button.invoke()
            self.wait_for(lambda:not viewer.busy)
        self.assertIn('TransactionFailed',viewer.dialog_status.cget('text'))
        self.assertEqual(self.service.preview_balance(),10000)
        viewer.cancel_button.invoke()
        viewer.buy_button.invoke()
        viewer.confirm_button.invoke()
        self.wait_for(lambda:not viewer.busy and hasattr(viewer,'last_receipt'))
        self.assertEqual(self.service.preview_balance(),9956)


if __name__ == '__main__':
    unittest.main()
