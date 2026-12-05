"""Application services for the XMODZ local desktop experience.

All purchase and avatar-edit operations in this module affect local preview
state only. Catalog lookups are read-only.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit
import re

import avatar_model
import body_assets
import local_headshots
import local_outfits
from local_robux_display import DisplaySettings
from local_purchase import LocalPurchaseEngine, catalog_price
from local_inventory import ASSET_NAMES, LocalInventory, number
import studio_avatar_fixture
from xmodz_paths import diagnostics_root, project_root


class XmodzLocalService:
    def __init__(self, inventory_path: Path | None = None, settings_path: Path | None = None):
        self.project_root = project_root()
        self.inventory_path = Path(inventory_path or diagnostics_root() / 'local-inventory.json')
        self.inventory = LocalInventory(self.inventory_path)
        local_app_data = Path(os.environ.get('LOCALAPPDATA') or self.inventory_path.parent)
        self.settings_path = Path(settings_path or local_app_data / 'XMODZ' / 'settings.json')
        self.robux_display = DisplaySettings(self.inventory_path.parent / 'local-robux-display.json')
        self.purchases = LocalPurchaseEngine(self.inventory_path)

    def custom_robux_display(self):
        config = self.robux_display.read()
        if config.get('source') == 'wallet':
            amount, error = self.robux_display.wallet_amount(self.user_id)
            if error:
                config['error'] = error
            else:
                config['amount'] = amount
        try:
            evidence = json.loads((self.inventory_path.parent / 'robux-display' / 'status.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            evidence = {}
        if not isinstance(evidence, dict):
            evidence = {}
        config['status'] = config.get('error') or (
            'Enabled; waiting for next supported Roblox balance response.' if config['enabled'] else
            'Disabled; original balance on next Roblox refresh.')
        if config['enabled'] and evidence.get('enabled') and evidence.get('amount') == config['amount']:
            config['status'] = str(evidence.get('reason', config['status'])) + ' (response evidence; rendering unverified)'
        return config

    def set_custom_robux_display(self, enabled, amount, source='fixed'):
        from local_robux_display import validate_amount
        if type(enabled) is not bool or source not in ('fixed', 'wallet'):
            raise ValueError('Choose whether the display is enabled and a supported local balance source.')
        amount = validate_amount(amount)
        if source == 'wallet':
            self.require_user()
            self.set_preview_balance(amount)
        return self.robux_display.apply(enabled, amount, source)

    def link_local_spending_balance(self, observed_user_id=None):
        """One-time initialization from the saved display; never refill a spent wallet."""
        if observed_user_id is not None and (type(observed_user_id) is not int or observed_user_id <= 0):
            raise ValueError('The observed account ID must be a positive integer.')
        from local_inventory import state_lock
        with state_lock(self.inventory_path):
            try:
                saved = json.loads(self.inventory_path.read_bytes())
            except FileNotFoundError:
                saved = {'metadata': {}, 'purchases': []}
            except (ValueError, UnicodeError):
                raise ValueError('The local inventory is invalid. Restore a valid backup before linking the wallet.') from None
            if not isinstance(saved, dict) or not isinstance(saved.get('metadata'), dict) or not isinstance(saved.get('purchases'), list):
                raise ValueError('The local inventory is invalid. Restore a valid backup before linking the wallet.')
            self.refresh()
            original_uid = self.inventory.data.get('activeUserId')
            identity_path = self.inventory_path.parent / 'robux-display' / 'account.json'
            try:
                identity = json.loads(identity_path.read_bytes())
            except (OSError, ValueError, UnicodeError):
                identity = {}
            observed_uid = identity.get('userId') if isinstance(identity, dict) else None
            if (type(observed_uid) is int and observed_uid > 0
                    and identity.get('source') == 'users.roblox.com authenticated response'):
                self.inventory.data['activeUserId'] = observed_uid
            if observed_user_id is not None:
                self.inventory.data['activeUserId'] = observed_user_id
            self.require_user()
            config = self.robux_display.read()
            if config.get('error'):
                raise ValueError(config['error'])
            initialized = self.inventory.data.setdefault('walletDisplayInitializedUsers', [])
            if not isinstance(initialized, list):
                raise ValueError('The saved wallet initialization state is invalid.')
            if self.user_id not in initialized:
                if config.get('source') != 'wallet' and self.preview_balance() == 0:
                    self.inventory.data['previewBalance'] = config['amount']
                self.inventory.data['walletDisplayInitialized'] = True
                initialized.append(self.user_id)
                self.inventory.save()
            elif self.inventory.data.get('activeUserId') != original_uid:
                self.inventory.save()
            self.robux_display.apply(config['enabled'], self.preview_balance(), 'wallet')
            return self.custom_robux_display()

    def reset_custom_robux_display(self):
        return self.robux_display.reset()

    def refresh(self):
        self.inventory = LocalInventory(self.inventory_path)
        return self

    @property
    def user_id(self):
        return number(self.inventory.data.get('activeUserId'))

    def require_user(self):
        uid = self.user_id
        if not uid:
            raise ValueError('Open Roblox and wait for authenticated account traffic before using local profile features.')
        return uid

    def avatar(self):
        uid = self.user_id
        if not uid:
            return {'assets': [], 'playerAvatarType': 'R15', 'scales': {}, 'bodyColors': {}}
        local = self.inventory.data.get('localAvatars', {}).get(str(uid))
        if local:
            return avatar_model.canonical(local)
        baseline = self.inventory.data.get('avatarBaselines', {}).get(str(uid), {})
        model = baseline.get('avatarModel', {}) if isinstance(baseline, dict) else {}
        return avatar_model.canonical(model) if isinstance(model, dict) else {
            'assets': [], 'playerAvatarType': 'R15', 'scales': {}, 'bodyColors': {}}

    def preview_balance(self):
        return self.inventory.preview_balance()

    def _metadata_entry(self, identifier):
        metadata = self.inventory.data.get('metadata', {})
        key = str(identifier)
        if key in metadata and isinstance(metadata[key], dict):
            return key, metadata[key]
        for candidate, row in metadata.items():
            if isinstance(row, dict) and str(row.get('collectibleItemId', '')) == key:
                return str(candidate), row
        return None, None

    def set_preview_balance(self, value):
        if isinstance(value, bool):
            raise ValueError('Enter a whole-number local preview balance.')
        try:
            amount = int(str(value).strip())
        except (TypeError, ValueError):
            raise ValueError('Enter a whole-number local preview balance.') from None
        if amount < 0 or amount > 2_000_000_000:
            raise ValueError('Preview balance must be between 0 and 2,000,000,000.')
        from local_inventory import state_lock
        with state_lock(self.inventory_path):
            self.refresh()
            self.inventory.data['previewBalance'] = amount
            try:
                self.inventory.save()
            finally:
                self.refresh()
        return self.preview_balance()

    def player_installation(self):
        from roblox_webview_processes import resolve_player_path

        try:
            settings = json.loads(self.settings_path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            settings = {}
        except (OSError, json.JSONDecodeError):
            settings = {}
        configured = settings.get('robloxPlayerPath') if isinstance(settings, dict) else None
        override = configured or os.environ.get('XMODZ_ROBLOX_PLAYER')
        resolved = resolve_player_path(override=override)
        if configured:
            if resolved is not None:
                os.environ['XMODZ_ROBLOX_PLAYER'] = str(resolved)
            else:
                os.environ.pop('XMODZ_ROBLOX_PLAYER', None)
        return {'path': str(resolved or configured or override or ''),
                'valid': resolved is not None,
                'source': 'Saved setting' if configured else ('Environment' if override else 'Auto-detect')}

    def relay_status(self):
        from xmodz_process_status import script_status

        return script_status(self.project_root, self.project_root / 'session-relay.pid', 'session_currency_proxy.py')

    def local_headshot_preview_enabled(self):
        return local_headshots.enabled()

    def set_local_headshot_preview(self, enabled):
        if not isinstance(enabled, bool):
            raise ValueError('Choose whether the local headshot preview is enabled.')
        path = local_headshots.ROOT / 'local-headshots.json'
        try:
            value = json.loads(path.read_text(encoding='utf-8'))
        except (FileNotFoundError, json.JSONDecodeError):
            value = {}
        if not isinstance(value, dict):
            value = {}
        value['enabled'] = enabled
        if enabled:value.setdefault('framing','bust')
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                    prefix=path.name + '.', suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(value, stream, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        local_headshots.selection_changed()
        if enabled:
            local_headshots.start_worker()
        return local_headshots.enabled()

    def set_player_installation(self, path):
        from roblox_webview_processes import resolve_player_path

        value = str(path or '').strip()
        if value:
            resolved = resolve_player_path(override=value)
            if resolved is None:
                raise ValueError('Select an existing RobloxPlayerBeta.exe or its version folder.')
            value = str(resolved)
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {'version': 1}
        if value:
            payload['robloxPlayerPath'] = value
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=self.settings_path.parent,
                    prefix=self.settings_path.name + '.', suffix='.tmp', delete=False) as stream:
                temp_path = Path(stream.name)
                json.dump(payload, stream, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, self.settings_path)
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
        if value:
            os.environ['XMODZ_ROBLOX_PLAYER'] = value
        else:
            os.environ.pop('XMODZ_ROBLOX_PLAYER', None)
        return self.player_installation()

    def catalog_items(self, query='', category='All'):
        metadata = self.inventory.data.get('metadata', {})
        if not isinstance(metadata, dict):
            return []
        query = str(query).strip().casefold()
        rows = {}
        for key, meta in metadata.items():
            if not isinstance(meta, dict):
                continue
            item_id = number(meta.get('id'))
            if not item_id:
                continue
            kind = str(meta.get('itemType', 'Asset'))
            type_id = number(meta.get('assetTypeId'))
            name = str(meta.get('name') or f'Item {item_id}')
            if query and query not in name.casefold() and query not in str(item_id):
                continue
            if category == 'Bundles' and kind != 'Bundle':
                continue
            if category == 'Assets' and kind == 'Bundle':
                continue
            if category not in ('All', 'Assets', 'Bundles'):
                wanted = next((asset_id for asset_id, asset_name in ASSET_NAMES.items()
                               if asset_name.casefold() == str(category).casefold()), None)
                if type_id != wanted:
                    continue
            cid = str(key)
            price = catalog_price(meta)
            previous = rows.get(cid)
            row = {'collectibleItemId': cid, 'id': item_id, 'name': name,
                   'itemType': kind, 'assetTypeId': type_id,
                   'assetTypeName': ASSET_NAMES.get(type_id, 'Bundle' if kind == 'Bundle' else 'Unknown'),
                   'price': price, 'bundleType': meta.get('bundleType'),
                   'items': copy.deepcopy(meta.get('items', [])), 'metadataKey': str(key)}
            if previous is None or row['price'] is not None:
                rows[cid] = row
        return sorted(rows.values(), key=lambda item: (item['name'].casefold(), item['id']))

    def fetch_catalog_item(self, item_id):
        """Fetch public item details without sending purchase or ownership requests."""
        kind, item_id = self.catalog_reference(item_id)
        url = (f'https://catalog.roblox.com/v1/bundles/{item_id}/details' if kind == 'Bundle' else
               f'https://catalog.roblox.com/v1/catalog/items/{item_id}/details?itemType=Asset')
        request = urllib.request.Request(url, headers={'Accept': 'application/json',
            'User-Agent': 'XMODZ-Local-Preview/1.0'})
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                value = json.load(response)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            raise ValueError(f'Catalog details could not be loaded ({type(error).__name__}).') from None
        if not isinstance(value, dict) or number(value.get('id')) not in (None, item_id):
            raise ValueError('Catalog returned an unexpected item record.')
        value.setdefault('id', item_id)
        value.setdefault('itemType', kind)
        self.refresh()
        if kind == 'Bundle':
            product = value.get('product')
            if isinstance(product, dict):
                for price_key in ('priceInRobux', 'price'):
                    if price_key in product:
                        value[price_key] = product[price_key]
            self.inventory.observe('catalog.roblox.com', f'/v1/bundles/{item_id}/details', value)
        else:
            value.setdefault('collectibleItemId', f'local-asset-{item_id}')
            self.inventory.observe('catalog.roblox.com', '/v1/catalog/items/details', {'data': [value]})
        self.refresh()
        rows = [row for row in self.catalog_items() if row['id'] == item_id and row['itemType'] == kind]
        if not rows:
            raise ValueError('The catalog record did not include a supported asset type.')
        return rows[0]

    @staticmethod
    def catalog_reference(value):
        text = str(value).strip()
        if re.fullmatch(r'[1-9][0-9]{0,18}', text):
            return 'Asset', int(text)
        parsed = urlsplit(text)
        if (parsed.scheme != 'https' or parsed.netloc.lower() not in ('roblox.com', 'www.roblox.com')
                or parsed.username or parsed.password):
            raise ValueError('Paste a Roblox catalog/bundle link or a positive asset ID.')
        match = re.fullmatch(r'/(catalog|bundles)/([1-9][0-9]{0,18})(?:/[^?#]*)?', parsed.path)
        if not match:
            raise ValueError('Paste a Roblox catalog/bundle item link, for example https://www.roblox.com/catalog/123/Item.')
        return ('Bundle' if match[1] == 'bundles' else 'Asset'), int(match[2])

    def purchase_local(self, collectible_item_id):
        return self.confirm_purchase(self.prepare_purchase(collectible_item_id))

    def prepare_purchase(self, key):
        return self.purchases.quote(key)

    def confirm_purchase(self, quote):
        try:
            return self.purchases.confirm(quote)
        finally:
            self.refresh()

    def local_animation_items(self):
        return [row for row in self.purchase_history()
                if row.get('assetTypeId') in (*range(48, 57), 61, 78)]

    def equip_purchased_item(self, key):
        from local_inventory import state_lock
        with state_lock(self.inventory_path):
            self.refresh()
            _, item = self.purchases.resolve(self.inventory, key)
            if not self.purchases.owned(self.inventory, self.require_user(), item):
                raise ValueError('Purchase this item locally before equipping it from the item viewer.')
            return self.equip_item(key)

    def purchase_history(self):
        uid = self.user_id
        if not uid:
            return []
        metadata = self.inventory.data.get('metadata', {})
        result = []
        for purchase in reversed(self.inventory.data.get('purchases', [])):
            if purchase.get('userId') != uid:
                continue
            cid = str(purchase.get('collectibleItemId'))
            meta = purchase.get('itemSnapshot') or metadata.get(cid, {})
            result.append({'collectibleItemId': cid, 'id': meta.get('id'),
                'name': '[Local simulation] ' + str(meta.get('name', 'Unknown item')),
                'price': number(purchase.get('price')) or 0,
                'created': purchase.get('created', ''), 'simulation': True,
                'assetTypeId': meta.get('assetTypeId'), 'itemType': meta.get('itemType', 'Asset'),
                'assetTypeName': meta.get('assetTypeName') or ASSET_NAMES.get(meta.get('assetTypeId'), 'Bundle'),
                'transactionId': purchase.get('transactionId'), 'balanceAfter': purchase.get('balanceAfter')})
        return result

    def _save_avatar(self, model):
        uid = self.require_user()
        canonical = avatar_model.canonical(model)
        body_assets.validate_selection(canonical)
        baseline = self.inventory.data.get('avatarBaselines', {}).get(str(uid), {})
        try:
            self.inventory.apply_avatar('/v2/avatar/avatar', {'avatarModel': canonical}, baseline)
        finally:
            self.refresh()
        return self.avatar()

    def equip_item(self, collectible_item_id):
        self.refresh()
        _, meta = self._metadata_entry(collectible_item_id)
        if not isinstance(meta, dict):
            raise ValueError('Item metadata is not available in the local catalog.')
        model = self.avatar()
        additions = []
        if meta.get('itemType') == 'Bundle':
            for item in meta.get('items', []):
                if not isinstance(item, dict) or item.get('type', item.get('itemType', 'Asset')) != 'Asset':
                    continue
                item_id = number(item.get('id'))
                type_value = item.get('assetTypeId', item.get('assetType'))
                if isinstance(type_value, dict):
                    type_value = type_value.get('id')
                type_id = number(type_value)
                if item_id and type_id:
                    additions.append({'id': item_id, 'name': item.get('name', f'Item {item_id}'),
                                      'assetType': {'id': type_id, 'name': ASSET_NAMES.get(type_id, 'Unknown')}})
        else:
            type_id = number(meta.get('assetTypeId'))
            if not type_id:
                raise ValueError('This item has no supported asset category.')
            additions.append({'id': number(meta.get('id')), 'name': meta.get('name'),
                              'assetType': {'id': type_id, 'name': ASSET_NAMES.get(type_id, 'Unknown')}})
        if not additions:
            raise ValueError('This bundle has no supported asset components.')
        # Only replace mutually exclusive slots; accessories and other compatible
        # equipment survive. Head and DynamicHead occupy the same slot.
        exclusive = {2, 11, 12, 17, 18, 27, 28, 29, 30, 31, 79, *range(48, 57), 78}
        replaced = {a['assetType']['id'] for a in additions} & exclusive
        if replaced & {17, 79}:
            replaced.update({17, 79})
        model['assets'] = [a for a in model.get('assets', []) if body_assets.asset_type(a) not in replaced]
        by_id = {number(item.get('id')): item for item in model.get('assets', [])
                 if isinstance(item, dict) and number(item.get('id'))}
        by_id.update({number(item['id']): item for item in additions})
        model['assets'] = list(by_id.values())
        return self._save_avatar(model)

    def remove_item(self, asset_id):
        asset_id = number(asset_id)
        if not asset_id:
            raise ValueError('Select a valid asset ID.')
        model = self.avatar()
        before = len(model.get('assets', []))
        model['assets'] = [item for item in model.get('assets', [])
                           if number(item.get('id', item.get('assetId'))) != asset_id]
        if len(model['assets']) == before:
            raise ValueError('The selected asset is not equipped in this local preview.')
        return self._save_avatar(model)

    def set_body_color(self, color):
        color = str(color).strip().lstrip('#')
        if len(color) != 6 or any(char not in '0123456789abcdefABCDEF' for char in color):
            raise ValueError('Body color must be six hexadecimal digits, for example FFD6B0.')
        model = self.avatar()
        color = color.lower()
        model['bodyColors'] = {key: color for key in ('headColor', 'torsoColor', 'rightArmColor',
            'leftArmColor', 'rightLegColor', 'leftLegColor')}
        return self._save_avatar(model)

    def set_rig(self, rig):
        rig = str(rig).upper()
        if rig not in ('R6', 'R15'):
            raise ValueError('Avatar rig must be R6 or R15.')
        model = self.avatar()
        model['playerAvatarType'] = rig
        return self._save_avatar(model)

    def outfit_handoff(self, refresh_platform=False):
        """Compare existing selection without saving or changing relay state."""
        import outfit_handoff
        state = outfit_handoff.read_state(self.inventory_path)
        observation = (outfit_handoff.fetch_platform_avatar(state.get('activeUserId'))
                       if refresh_platform else None)
        # Read again after network I/O; the user may have switched accounts.
        state = outfit_handoff.read_state(self.inventory_path)
        return outfit_handoff.build_report(state, observation)

    def export_outfit_handoff(self, path, report):
        import outfit_handoff
        return outfit_handoff.write_report(path, report, self.inventory_path)

    def export_avatar(self, path):
        self.require_user()
        destination = Path(path)
        payload = {'format': 'xmodz-avatar', 'version': 1, 'avatarModel': self.avatar()}
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=destination.parent,
                    prefix=destination.name + '.', suffix='.tmp', delete=False) as stream:
                temp_path = Path(stream.name)
                json.dump(payload, stream, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, destination)
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
        return destination

    def import_avatar(self, path):
        self.require_user()
        source = Path(path)
        if source.stat().st_size > 2_000_000:
            raise ValueError('Avatar configuration file is larger than the 2 MB limit.')
        try:
            payload = json.loads(source.read_text(encoding='utf-8'))
        except (json.JSONDecodeError, UnicodeError) as error:
            raise ValueError(f'Avatar configuration is not valid UTF-8 JSON ({type(error).__name__}).') from None
        if not isinstance(payload, dict) or payload.get('format') != 'xmodz-avatar' or payload.get('version') != 1:
            raise ValueError('Unsupported XMODZ avatar configuration format or version.')
        model = payload.get('avatarModel')
        if not isinstance(model, dict):
            raise ValueError('Avatar configuration must contain an avatar model object.')
        model = avatar_model.canonical(model)
        body_assets.validate_selection(model)
        return self._save_avatar(model)

    def _safe_studio_model(self):
        model = avatar_model.canonical(self.avatar())
        body_assets.validate_selection(model)
        rig = str(model.get('playerAvatarType', 'R15')).upper()
        if rig not in ('R6', 'R15'):
            raise ValueError('Studio preview export supports R6 or R15 avatars only.')
        scales = model.get('scales', {})
        if not isinstance(scales, dict):
            raise ValueError('Studio preview export encountered invalid avatar scales.')
        safe_model = {'playerAvatarType': rig, 'assets': [], 'scales': {},
                      'bodyColors': avatar_model.rgb_colors(model)}
        for key in ('height', 'width', 'depth', 'head', 'bodyType', 'proportion'):
            if key in scales:
                safe_model['scales'][key] = scales[key]
        for asset in model.get('assets', []):
            if not isinstance(asset, dict):
                raise ValueError('Studio preview export encountered an invalid asset row.')
            identifier = number(asset.get('id', asset.get('assetId')))
            kind = body_assets.asset_type(asset)
            if not identifier or not kind:
                raise ValueError('Studio preview export requires a valid asset ID and category.')
            row = {'id': identifier, 'assetType': {'id': kind}}
            meta = asset.get('meta')
            if isinstance(meta, dict):
                safe_meta = {key: meta[key] for key in ('version', 'order', 'puffiness') if key in meta}
                if safe_meta:
                    row['meta'] = safe_meta
            safe_model['assets'].append(row)
        return safe_model

    def export_studio_preview(self, path):
        self.require_user()
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        safe_model = self._safe_studio_model()
        rig = safe_model['playerAvatarType']
        if rig == 'R6':
            from r6_avatar_builder import build_r6_character
            r6_build = build_r6_character(safe_model, model_root=self.inventory_path.parent / 'avatar-models')
            fixture = studio_avatar_fixture.fixture(r6_build['adapted_model'], 'local_profile_preview')
            fixture['r6_incompatible_assets'] = r6_build['incompatible_assets']
        else:
            fixture = studio_avatar_fixture.fixture(safe_model, 'local_profile_preview')
        fixture['cases'] = fixture['cases'][:1]
        fixture['cases'][0]['rigs'] = [rig]
        fixture['npc_recreations'] = 1
        fixture['body_previews'] = []
        fixture['unavailable_previews'] = []
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile('wb', dir=destination.parent,
                    prefix=destination.name + '.', suffix='.tmp.rbxlx', delete=False) as stream:
                temp_path = Path(stream.name)
            studio_avatar_fixture.place(fixture, temp_path)
            os.replace(temp_path, destination)
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
        unsupported = [{'case': case['name'], 'items': copy.deepcopy(case['description'].get('unsupported', []))}
                       for case in fixture['cases'] if case['description'].get('unsupported')]
        return {'path': destination, 'cases': len(fixture['cases']),
                'unsupported': unsupported,
                'account_writes': False, 'proxy_transport_tested': False}

    def outfits(self):
        uid = self.user_id
        if not uid:
            return []
        rows = self.inventory.data.get('localOutfits', {}).get(str(uid), {})
        return sorted((copy.deepcopy(row) for row in rows.values()),
                      key=lambda row: str(row.get('created', '')), reverse=True)

    def save_outfit(self, name):
        self.require_user()
        return local_outfits.handle(self.inventory, 'POST', '/v3/outfits/create', {'name': name})

    def wear_outfit(self, outfit_id):
        result = local_outfits.handle(self.inventory, 'POST', f'/v3/outfits/{int(outfit_id)}/wear', {})
        self.refresh()
        return result

    def rename_outfit(self, outfit_id, name):
        result = local_outfits.handle(self.inventory, 'PATCH', f'/v3/outfits/{int(outfit_id)}/rename', {'name': name})
        self.refresh()
        return result

    def delete_outfit(self, outfit_id):
        result = local_outfits.handle(self.inventory, 'DELETE', f'/v3/outfits/{int(outfit_id)}', {})
        self.refresh()
        return result

    def emotes(self):
        uid = self.user_id
        if not uid:
            return []
        return copy.deepcopy(self.inventory.data.get('localAvatarConfigurations', {}).get(str(uid), {}).get('emotes', []))

    def set_emote_slot(self, slot, asset_id):
        uid = self.require_user()
        slot, asset_id = number(slot), number(asset_id)
        if slot not in range(1, 9) or not asset_id:
            raise ValueError('Choose an emote asset and a slot from 1 to 8.')
        metadata = next((meta for meta in self.inventory.data.get('metadata', {}).values()
                        if number(meta.get('id')) == asset_id), None)
        if not metadata or number(metadata.get('assetTypeId')) != 61:
            raise ValueError('Only cached EmoteAnimation assets can be assigned to local emote slots.')
        rows = [row for row in self.emotes() if number(row.get('position')) != slot]
        rows.append({'position': slot, 'assetId': asset_id,
                     'assetName': metadata.get('name', f'Emote {asset_id}')})
        rows.sort(key=lambda row: row['position'])
        baseline = self.inventory.data.get('avatarBaselines', {}).get(str(uid), {})
        self.inventory.apply_avatar('/v2/avatar/avatar', {'avatarDefinition': {
            'updateAvatarConfig': {'emoteRequestModels': rows}}}, baseline)
        self.refresh()
        return self.emotes()

    def rig_compatibility_matrix(self):
        """Return cross-rig conversion projections for the active local avatar."""
        self.require_user()
        from avatar_rig_adapter import build_compatibility_matrix
        return build_compatibility_matrix(self._safe_studio_model(), model_root=self.inventory_path.parent / 'avatar-models')

    def export_multi_rig_studio_preview(self, destination):
        """Export a Studio test place covering R15, converted R6, Custom AnimationConstraint, and SLIM."""
        self.require_user()
        import studio_avatar_fixture
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        safe_model = self._safe_studio_model()
        data = studio_avatar_fixture.fixture(safe_model, 'local_multi_rig_preview', self.inventory_path.parent / 'avatar-models')
        data['cases'] = []
        data['npc_recreations'] = 1
        data['body_previews'] = []
        data['unavailable_previews'] = []
        studio_avatar_fixture.add_rig_adapter_cases(data, self.inventory_path.parent / 'avatar-models')
        studio_avatar_fixture.place(data, destination)
        return {
            'path': destination,
            'rig_adapter_cases': len(data['rig_adapter_cases']),
            'targets': [c['target'] for c in data['rig_adapter_cases']],
            'account_writes': False,
            'proxy_transport_tested': False,
        }

    def build_r6_avatar(self):
        """Build and validate a 6-part R6 character plan for the active local outfit."""
        self.require_user()
        from r6_avatar_builder import build_r6_character
        return build_r6_character(self._safe_studio_model(), model_root=self.inventory_path.parent / 'avatar-models')

    def export_r6_experience(self, destination, allow_controlled_experience=False):
        """Export a playable R6 Studio/controlled-experience place (.rbxlx)."""
        self.require_user()
        from r6_avatar_builder import export_r6_controlled_experience
        exported = export_r6_controlled_experience(
            self._safe_studio_model(),
            destination,
            model_root=self.inventory_path.parent / 'avatar-models',
            allow_controlled_experience=allow_controlled_experience,
        )
        r6_build = exported['r6_build']
        return {
            'path': Path(exported['place']),
            'rig_type': r6_build['rig_type'],
            'valid_r6_rig': r6_build['valid_r6_rig'],
            'applied_assets': r6_build['applied_assets'],
            'incompatible_assets': r6_build['incompatible_assets'],
            'ready_for_controlled_experience': r6_build['ready_for_controlled_experience'],
            'account_writes': False,
            'proxy_transport_tested': False,
        }

