"""XMODZ-only purchase engine. No network or Roblox response contracts."""
import copy
import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from local_inventory import ASSET_NAMES, LocalInventory, state_lock


class PurchaseError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def whole(value):
    if isinstance(value, bool) or not re.fullmatch(r'[0-9]{1,10}', str(value)):
        return None
    result = int(value)
    return result if result <= 2_000_000_000 else None


def catalog_price(meta):
    values = [whole(meta.get(key)) for key in ('priceInRobux', 'price', 'lowestPrice', 'expectedPrice')]
    # The existing captured resale records use price=0 plus a positive lowestPrice.
    return next((p for p in values if p is not None and p > 0), next((p for p in values if p is not None), None))


def item_snapshot(meta):
    if not isinstance(meta, dict) or not whole(meta.get('id')):
        raise PurchaseError('InvalidItem', 'This item has no valid asset or bundle ID.')
    kind = meta.get('itemType', 'Asset')
    category = whole(meta.get('assetTypeId'))
    if kind not in ('Asset', 'Bundle') or kind == 'Asset' and category not in ASSET_NAMES:
        raise PurchaseError('UnsupportedCategory', 'This item has no supported avatar category.')
    price = catalog_price(meta)
    if price is None:
        raise PurchaseError('PriceUnavailable', 'This item has no verified local price; purchase simulation was not recorded.')
    result = {'id': whole(meta['id']), 'itemType': kind, 'assetTypeId': category,
              'name': str(meta.get('name') or f'Item {meta["id"]}'), 'price': price,
              'assetTypeName': 'Bundle' if kind == 'Bundle' else ASSET_NAMES[category]}
    if kind == 'Bundle':
        items = meta.get('items')
        if not isinstance(items, list) or not items:
            raise PurchaseError('BundleUnavailable', 'Load the bundle components before purchasing locally.')
        result['items'] = []
        for row in items:
            if not isinstance(row, dict):
                raise PurchaseError('BundleUnavailable', 'The bundle has an invalid component.')
            if row.get('type', row.get('itemType', 'Asset')) != 'Asset':
                continue
            raw_category = row.get('assetTypeId', row.get('assetType'))
            if isinstance(raw_category, dict):
                raw_category = raw_category.get('id')
            child = dict(row, itemType='Asset', assetTypeId=raw_category, price=0)
            child.pop('priceInRobux', None)
            child.pop('lowestPrice', None)
            child.pop('expectedPrice', None)
            result['items'].append(item_snapshot(child))
        if not result['items']:
            raise PurchaseError('BundleUnavailable', 'This bundle has no supported avatar components.')
        result['bundleType'] = meta.get('bundleType')
    return result


def signature(item):
    return hashlib.sha256(json.dumps(item, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


@dataclass(frozen=True)
class PurchaseQuote:
    token: str
    user_id: int
    key: str
    item: dict
    balance: int


class LocalPurchaseEngine:
    def __init__(self, path):
        self.path = path

    def load(self):
        try:
            json.loads(Path(self.path).read_bytes())
        except FileNotFoundError:
            pass
        except (ValueError, UnicodeError):
            raise PurchaseError('InvalidState', 'Local inventory is invalid. Restore a valid backup before purchasing.') from None
        inventory = LocalInventory(self.path)
        d = inventory.data
        if (not isinstance(d, dict) or not isinstance(d.get('metadata'), dict)
                or not isinstance(d.get('purchases'), list) or any(not isinstance(p, dict) for p in d['purchases'])):
            raise PurchaseError('InvalidState', 'Local inventory is invalid. Restore a valid backup before purchasing.')
        uid = d.get('activeUserId')
        if type(uid) is not int or uid <= 0:
            raise PurchaseError('AccountUnavailable', 'Open Roblox and wait for authenticated account traffic before using local profile features.')
        if whole(d.get('previewBalance', 0)) is None:
            raise PurchaseError('InvalidBalance', 'The local spending balance is invalid. Set it in XMODZ Settings first.')
        return inventory

    @staticmethod
    def resolve(inventory, key):
        key = str(key)
        meta = inventory.data['metadata'].get(key)
        if meta is None:
            pair = next(((str(k), m) for k, m in inventory.data['metadata'].items()
                         if isinstance(m, dict) and str(m.get('collectibleItemId', '')) == key), None)
            if pair:
                key, meta = pair
        if meta is None:
            raise PurchaseError('ItemUnavailable', 'Load this item into the local catalog before simulating its purchase.')
        return key, item_snapshot(meta)

    @staticmethod
    def owned(inventory, uid, item):
        for purchase in inventory.data['purchases']:
            if purchase.get('userId') != uid:
                continue
            snapshot = purchase.get('itemSnapshot') or inventory.data['metadata'].get(str(purchase.get('collectibleItemId')), {})
            if (isinstance(snapshot, dict) and whole(snapshot.get('id')) == item['id']
                    and snapshot.get('itemType', 'Asset') == item['itemType']):
                return True
        return False

    def quote(self, key):
        with state_lock(self.path):
            inventory = self.load()
            key, item = self.resolve(inventory, key)
            uid = inventory.data['activeUserId']
            if self.owned(inventory, uid, item):
                raise PurchaseError('AlreadyOwned', 'You already own this item in your local XMODZ inventory.')
            return PurchaseQuote(str(uuid.uuid4()), uid, key, item, inventory.preview_balance())

    def confirm(self, quote):
        if not isinstance(quote, PurchaseQuote):
            raise PurchaseError('InvalidQuote', 'Reopen the item confirmation before purchasing.')
        with state_lock(self.path):
            inventory = self.load()  # Always re-read under the interprocess lock.
            d = inventory.data
            if d['activeUserId'] != quote.user_id:
                raise PurchaseError('AccountChanged', 'The local account changed. Reopen the item confirmation.')
            previous = next((p for p in d['purchases'] if p.get('transactionId') == quote.token
                             and not p.get('parentTransactionId')), None)
            if previous:
                if previous.get('userId') != quote.user_id or signature(previous['itemSnapshot']) != signature(quote.item):
                    raise PurchaseError('QuoteConflict', 'This confirmation token belongs to another local transaction.')
                return self.receipt(previous, inventory.preview_balance(), repeated=True)
            key, item = self.resolve(inventory, quote.key)
            if signature(item) != signature(quote.item):
                raise PurchaseError('ItemChanged', 'The item or price changed. Reopen the confirmation to review it.')
            if self.owned(inventory, quote.user_id, item):
                raise PurchaseError('AlreadyOwned', 'You already own this item in your local XMODZ inventory.')
            balance = inventory.preview_balance()
            if item['price'] > balance:
                raise PurchaseError('InsufficientBalance', f'Insufficient local balance: need {item["price"]:,}, available {balance:,}.')
            created = datetime.now(timezone.utc).isoformat()
            entry = {'transactionId': quote.token, 'userId': quote.user_id, 'collectibleItemId': key,
                     'itemSnapshot': copy.deepcopy(item), 'created': created, 'simulation': True,
                     'origin': 'XMODZ-local-item-viewer', 'price': item['price'],
                     'balanceBefore': balance, 'balanceAfter': balance - item['price']}
            d['previewBalance'] = balance - item['price']
            d['purchases'].append(entry)
            for child in item.get('items', []):
                if self.owned(inventory, quote.user_id, child):
                    continue
                child_key = 'local-bundle-asset-' + str(child['id'])
                d['metadata'].setdefault(child_key, dict(child, collectibleItemId=child_key))
                d['purchases'].append(dict(entry, collectibleItemId=child_key, itemSnapshot=copy.deepcopy(child),
                    parentTransactionId=quote.token, price=0))
            # One atomic replacement commits wallet, history and all inventory entries.
            inventory.save()
            logging.getLogger(__name__).info('[XMODZ LOCAL PURCHASE] committed=%s item=%s price=%s balance=%s',
                quote.token, item['id'], item['price'], d['previewBalance'])
            return self.receipt(entry, d['previewBalance'])

    @staticmethod
    def receipt(entry, balance, repeated=False):
        return {'simulation': True, 'transactionId': entry['transactionId'], 'repeated': repeated,
                'item': entry['itemSnapshot']['name'], 'price': entry['price'], 'balance': balance,
                'balanceBefore': entry['balanceBefore'], 'itemSnapshot': copy.deepcopy(entry['itemSnapshot'])}
