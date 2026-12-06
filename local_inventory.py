"""Persistent, account-scoped inventory entries for local purchase simulation."""
import copy
import json
import math
import os
import re
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs
from proxy_urls import split_target as urlsplit
import local_outfits
import local_headshots
import avatar_model
import body_assets
from local_state_lock import StateLock


ASSET_TYPES = {'hat': 8, 'tshirt': 2, 'shirt': 11, 'pants': 12, 'head': 17,
               'torso':27,'rightarm':28,'leftarm':29,'leftleg':30,'rightleg':31,
               'face': 18, 'gear': 19, 'hairaccessory': 41, 'faceaccessory': 42,
               'neckaccessory': 43, 'shoulderaccessory': 44, 'frontaccessory': 45,
               'backaccessory': 46, 'waistaccessory': 47, 'earaccessory': 57,
               'eyeaccessory': 58, 'dynamichead': 79, 'emoteanimation': 61, 'emote': 61}
# Wearable names from Roblox's published AssetType enum. Keep these names
# distinct from bundle categories; matching by name must not mean "all items".
ASSET_NAMES={2:'TShirt',8:'Hat',11:'Shirt',12:'Pants',17:'Head',18:'Face',19:'Gear',
    27:'Torso',28:'RightArm',29:'LeftArm',30:'LeftLeg',31:'RightLeg',41:'HairAccessory',
    42:'FaceAccessory',43:'NeckAccessory',44:'ShoulderAccessory',45:'FrontAccessory',
    46:'BackAccessory',47:'WaistAccessory',48:'ClimbAnimation',49:'DeathAnimation',
    50:'FallAnimation',51:'IdleAnimation',52:'JumpAnimation',53:'RunAnimation',
    54:'SwimAnimation',55:'WalkAnimation',56:'PoseAnimation',57:'EarAccessory',58:'EyeAccessory',
    61:'EmoteAnimation',64:'TShirtAccessory',65:'ShirtAccessory',66:'PantsAccessory',
    67:'JacketAccessory',68:'SweaterAccessory',69:'ShortsAccessory',70:'LeftShoeAccessory',
    71:'RightShoeAccessory',72:'DressSkirtAccessory',76:'EyebrowAccessory',77:'EyelashAccessory',
    78:'MoodAnimation',79:'DynamicHead',88:'FaceMakeup',89:'LipMakeup',90:'EyeMakeup',92:'AvatarBackground'}
ASSET_TYPES.update({name.lower():kind for kind,name in ASSET_NAMES.items()})
BUNDLE_TYPES={'BodyParts':1,'Animations':2,'AvatarAnimations':2,'Shoes':3,'DynamicHead':4,'DynamicHeadAvatar':5}

_state_locks={}
_state_locks_guard=threading.Lock()


def state_lock(path):
    key=str(Path(path).resolve()).casefold()
    with _state_locks_guard:
        return _state_locks.setdefault(key,StateLock(path))


def number(value):
    return int(value) if str(value).isdigit() else None


_MISSING = object()


def merge_state_changes(base, changed, current):
    """Keep nonconflicting writes from a relay/desktop with an older snapshot."""
    def duplicate(value):
        return _MISSING if value is _MISSING else copy.deepcopy(value)
    if changed == base:
        return duplicate(current)
    if current == base or changed == current:
        return duplicate(changed)
    if all(isinstance(v, dict) for v in (base, changed, current)):
        result = {}
        for key in base.keys() | changed.keys() | current.keys():
            value = merge_state_changes(base.get(key, _MISSING), changed.get(key, _MISSING), current.get(key, _MISSING))
            if value is not _MISSING:
                result[key] = value
        return result
    raise OSError('Local inventory changed in another process. Refresh and retry; no changes were saved.')


def inventory_category(entry):
    if not isinstance(entry,dict):return None
    raw_kind=entry.get('itemType');kind=number(raw_kind)
    if kind is None:kind={'asset':1,'bundle':2,'outfit':3}.get(str(raw_kind).lower())
    if raw_kind not in (None,'') and kind is None:return None
    raw_sub=entry.get('itemSubType');sub=number(raw_sub)
    if sub is None:
        sub=BUNDLE_TYPES.get(raw_sub) if kind==2 else ASSET_TYPES.get(str(raw_sub).lower())
    if raw_sub not in (None,'') and sub is None:return None
    return kind,sub


class LocalInventory:
    def __init__(self, path):
        self.path = Path(path)
        self._lock=state_lock(self.path)
        self._disk_bytes = None
        try:
            self._disk_bytes = self.path.read_bytes()
            self.data = json.loads(self._disk_bytes)
        except (OSError, ValueError):
            self.data = {'metadata': {}, 'purchases': [], 'activeUserId': None}

    def _sync_state(self):
        try: current = self.path.read_bytes()
        except FileNotFoundError: current = None
        if current != self._disk_bytes:
            try:
                baseline = json.loads(self._disk_bytes) if self._disk_bytes is not None else {}
                latest = json.loads(current) if current is not None else {}
            except (ValueError, UnicodeError):
                raise OSError('Local inventory changed to an invalid state. Restore a valid backup.') from None
            self.data = merge_state_changes(baseline, self.data, latest)
            self._disk_bytes = current

    def save(self):
        with self._lock:
            self._sync_state()
            avatars=self.data.get('localAvatars',{})
            if isinstance(avatars,dict) and avatars:
                selections=self.data.setdefault('localAvatarSelections',{})
                for uid,model in avatars.items():
                    identity=avatar_model.fingerprint(model)
                    previous=selections.get(str(uid),{})
                    if previous.get('fingerprint')!=identity:
                        revision=previous.get('revision',0)
                        if type(revision) is not int or not 0<=revision<2**53-1:
                            raise ValueError('Invalid local outfit revision')
                        selections[str(uid)]={'fingerprint':identity,'revision':revision+1}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            descriptor,temp_name=tempfile.mkstemp(prefix=f'.{self.path.name}.',suffix='.tmp',dir=self.path.parent)
            temp=Path(temp_name)
            try:
                with os.fdopen(descriptor,'w',encoding='utf8',newline='') as stream:
                    json.dump(self.data,stream,indent=2)
                    stream.flush()
                    os.fsync(stream.fileno())
                saved_bytes = temp.read_bytes()
                for attempt in range(4):
                    try:
                        os.replace(temp,self.path)
                        self._disk_bytes = saved_bytes
                        break
                    except PermissionError:
                        if attempt==3:raise
                        time.sleep(.025*(attempt+1))
            finally:
                try:temp.unlink()
                except OSError:pass
        local_headshots.selection_changed()

    def set_preview_balance(self, balance):
        """Rebuild the local wallet from its starting balance and mock ledger."""
        remaining = max(0, int(balance))
        uid = self.data.get('activeUserId')
        purchases = [p for p in self.data.get('purchases', [])
                     if uid is None or p.get('userId') == uid]
        for purchase in reversed(purchases):
            meta = self.data.get('metadata', {}).get(purchase.get('collectibleItemId'), {})
            price = number(purchase.get('price'))
            if price in (None, 0) and not purchase.get('itemSnapshot'):
                # Repair older resale simulations that saved the item's zero
                # regular price instead of its positive resale ask.
                ask = number(meta.get('lowestPrice'))
                if ask is not None and ask > 0:
                    price = ask
                    purchase['price'] = price
                    purchase['priceCorrectedFromResale'] = True
            price = max(0, price or 0)
            remaining = max(0, remaining - price)
            purchase['balanceAfter'] = remaining
        self.data['previewBalance'] = remaining
        self.save()

    def preview_balance(self, fallback=0):
        value = self.data.get('previewBalance', fallback)
        return number(value) if number(value) is not None else max(0, int(fallback))

    def interested(self, host, target):
        return (host == 'users.roblox.com' and '/users/authenticated' in target
                or self.home_display_diagnostic_route(host,target)
                or self.theme_settings_route(host,target)
                or self.startup_notice_route(host,target)
                or local_outfits.route(host,target)
                or local_headshots.image_route(host,target)
                or self.startup_modal_route(host,target)
                or self.avatar_route(host, target)
                or 'profile-platform-api/v1/profiles/get' in target
                or 'user-profile-api/v1/user/profiles/get-profiles' in target
                or host == 'avatar.roblox.com' and '/avatar-fetch' in target
                or host == 'thumbnails.roblox.com' and local_headshots.enabled()
                or 'marketplace-items/' in target and '/details' in target
                or host == 'catalog.roblox.com' and '/catalog/items' in target and '/details' in target
                or host == 'catalog.roblox.com' and bool(re.fullmatch(r'/v1/bundles/\d+/details',urlsplit(target).path))
                or 'look-api/' in target and '/purchase' not in target
                or self.inventory_route(host,target))

    @staticmethod
    def startup_modal_route(host,target):
        return host=='apis.roblox.com' and urlsplit(target).path=='/modals-api/v1/modal'

    def startup_modal_preview(self,host,target,method,status,body):
        if not self.startup_modal_route(host,target) or method!='GET' or str(status) not in ('200','204'):return None
        query=parse_qs(urlsplit(target).query)
        if query.get('entryPoint')!=['HomepageLaunch']:return None
        # Do not replace an actual server-assigned modal or an error response.
        if str(status)=='200':
            try:original=json.loads(body or b'null')
            except (ValueError,UnicodeError):return None
            if original not in (None,{}):return None
        try:settings=json.loads((self.path.parent/'local-startup-modal.json').read_text())
        except (OSError,ValueError):return None
        if settings.get('enabled') is not True:return None
        dismiss={'actionType':'DismissDialog','actionParams':{'dialogType':'centralOverlay'}}
        result={'modalId':'xmodz-proxy-local','modalType':'XmodzProxyLocal',
            'sdui':{'componentType':'Dialog','props':{
                'titleText':'XMODZ PROXY','bodyText':'Welcome to XMODZ PROXY!\nYour local customization is ready.\nJoin our Discord for updates, news, and the community.',
                'primaryButtonText':'Continue','primaryButtonAction':dismiss,
                'onClose':dismiss,'hasBackdrop':True}}}
        props=result['sdui']['props']
        discord=settings.get('discordUrl')
        if discord=='https://discord.gg/xmodzproject':
            props.update({'primaryButtonText':'Join Discord',
                'primaryButtonAction':{'actionType':'OpenExternalLink','actionParams':{
                    'url':discord,'skipLeaveConfirmation':True}},
                'secondaryButtonText':'Continue to Roblox','secondaryButtonAction':dismiss})
        # Native Roblox image content must use an asset URI, not a local file.
        image=settings.get('imageAsset')
        if isinstance(image,str) and re.fullmatch(r'rbxassetid://[1-9]\d*',image):
            props.update({'image':image,'imageAspectRatio':16/9})
        logo=settings.get('logoAsset')
        if isinstance(logo,str) and re.fullmatch(r'rbxassetid://[1-9]\d*',logo):
            props['bodyComponent']={'componentType':'View','props':{'size':'1,0,0,104'},'children':[
                {'componentType':'Image','props':{'image':logo,'size':'0,72,0,72',
                    'position':'0,0,0,8','scaleType':'Fit'}},
                {'componentType':'Text','props':{'text':props['bodyText'],
                    'position':'0,88,0,0','size':'1,-88,0,104',
                    'textWrapped':True,'textXAlignment':'Left','textYAlignment':'Center'}}]}
        (self.path.parent/'native-startup-modal-status.json').write_text(json.dumps({
            'response_applied':True,'native_component':'Dialog','visual_verified':False},indent=2),encoding='utf8')
        print('[LOCAL NATIVE DIALOG] Sent XMODZ PROXY Dialog component for HomepageLaunch',flush=True)
        return result

    @staticmethod
    def startup_notice_route(host,target):
        return host=='apis.roblox.com' and urlsplit(target).path=='/maintenance-status/v1/alerts/alert-info'

    def startup_notice_preview(self,host,target,value):
        if not self.startup_notice_route(host,target) or not isinstance(value,dict):return value
        if not isinstance(value.get('IsVisible'),bool) or not isinstance(value.get('Text'),str):return value
        try:
            settings=json.loads((self.path.parent/'local-startup-notice.json').read_text())
        except (OSError,ValueError):return value
        text=settings.get('text')
        if settings.get('enabled') is not True or not isinstance(text,str) or not text.strip() or len(text)>300:return value
        result=copy.deepcopy(value)
        existing=value['Text'].strip() if value['IsVisible'] else ''
        result['IsVisible']=True
        result['Text']=existing if text in existing else (existing+' | '+text if existing else text)
        # Preserve the original link; this local notice introduces no new navigation.
        (self.path.parent/'startup-notice-status.json').write_text(json.dumps({
            'local_notice_applied':True,'text':text,'visual_verified':False},indent=2),encoding='utf8')
        print('[LOCAL STARTUP NOTICE] Applied XMODZ PROXY local announcement',flush=True)
        return result

    @staticmethod
    def theme_settings_route(host,target):
        return host=='apis.roblox.com' and urlsplit(target).path in (
            '/user-settings-api/v1/user-settings','/user-settings-api/v2/user-settings')

    def observe_theme_settings(self,host,target,value,request=False):
        if not self.theme_settings_route(host,target):return
        def scrub(node,key=''):
            if isinstance(node,dict):return {k:scrub(v,k) for k,v in node.items()}
            if isinstance(node,list):return [scrub(v,key) for v in node[:40]]
            if isinstance(node,str) and len(node)<160 and (
                    re.search(r'theme|colou?r',node,re.I) or re.search(r'theme|colou?r',key,re.I)):
                return node
            return '<'+type(node).__name__+'>'
        self.path.parent.mkdir(parents=True,exist_ok=True)
        name='theme-settings-request.json' if request else 'theme-settings-response.json'
        (self.path.parent/name).write_text(json.dumps(scrub(value),indent=2),encoding='utf8')

    @staticmethod
    def theme_update_fields(value):
        if not isinstance(value,dict) or not value or not set(value)<= {'accountTheme','themeType'}:return None
        if any(not isinstance(v,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9]{0,63}',v) for v in value.values()):return None
        return dict(value)

    def apply_theme(self,value):
        fields=self.theme_update_fields(value)
        uid=self.data.get('activeUserId')
        if not fields or not isinstance(uid,int) or uid<=0:raise ValueError('Theme requires an authenticated account and theme-only fields')
        self.data.setdefault('localAppThemes',{}).setdefault(str(uid),{}).update(fields)
        self.save()
        print('[LOCAL THEME] Saved account-scoped theme selection locally',flush=True)

    def theme_response(self,host,target,value):
        if not self.theme_settings_route(host,target) or not isinstance(value,dict):return value
        saved=self.data.get('localAppThemes',{}).get(str(self.data.get('activeUserId')))
        if not saved:return value
        result=copy.deepcopy(value)
        for key,setting in saved.items():
            if key in ('accountTheme','themeType'):result[key]=setting
        print('[LOCAL THEME] Replayed saved theme in settings response',flush=True)
        return result

    @staticmethod
    def home_display_diagnostic_route(host,target):
        return host in ('apis.roblox.com','users.roblox.com') and urlsplit(target).path=='/v1/users/authenticated/app-launch-info'

    def observe_home_display_schema(self,host,target,value):
        if not self.home_display_diagnostic_route(host,target):return
        # Record field names and types only; no identity, credentials, or values.
        def shape(node,depth=0):
            if depth>=12:return type(node).__name__
            if isinstance(node,dict):return {key:shape(item,depth+1) for key,item in node.items()}
            if isinstance(node,list):return [shape(node[0],depth+1)] if node else []
            return type(node).__name__
        self.path.parent.mkdir(parents=True,exist_ok=True)
        (self.path.parent/'home-display-schema.json').write_text(json.dumps({
            'host':host,'path':urlsplit(target).path,'schema':shape(value),
            'response_modified':False},indent=2),encoding='utf8')
        print('[LOCAL HOME DIAGNOSTIC] Recorded launch field names and types; values unchanged',flush=True)

    @staticmethod
    def inventory_route(host,target):
        path=urlsplit(target).path
        if host=='avatar.roblox.com':
            return bool(re.fullmatch(r'/+v1/avatar-inventory/?',path))
        return host=='inventory.roblox.com' and bool(re.fullmatch(
            r'/+v[12]/users/\d+/(?:inventory(?:/\d+)?|bundles)/?',path))

    def home_plus_preview(self,host,target,value):
        if host!='users.roblox.com' or urlsplit(target).path!='/v1/users/authenticated/app-launch-info':
            return value
        if not isinstance(value,dict) or not isinstance(value.get('hasRobloxSubscription'),bool):return value
        uid=number(value.get('id'))
        if not uid or uid!=self.data.get('activeUserId'):return value
        try:
            preferences=json.loads((self.path.parent/'local-profile-badges.json').read_text())
            settings=dict(preferences.get('defaults',{}))
            settings.update(preferences.get('accounts',{}).get(str(uid),{}))
        except (OSError,ValueError,TypeError):return value
        if settings.get('plusLaunchPreview') is not True:return value
        result=copy.deepcopy(value)
        result['hasRobloxSubscription']=True
        (self.path.parent/'home-plus-preview-status.json').write_text(json.dumps({
            'path':urlsplit(target).path,'local_flag_applied':True,
            'visual_verified':False,'server_subscription_changed':False},indent=2),encoding='utf8')
        print('[LOCAL HOME PREVIEW] Set launch hasRobloxSubscription=true; server subscription unchanged',flush=True)
        return result

    def avatar_route(self, host, target):
        path = urlsplit(target).path
        return host == 'avatar.roblox.com' and bool(re.match(
            r'^/+v[124]/(?:avatar(?:/avatar|/users/\d+(?:/avatar)?)?|users/\d+/(?:avatar|currently-wearing))/?$', path))

    def avatar_write(self, host, method, target):
        return host=='avatar.roblox.com' and (
            method=='PATCH' and bool(re.fullmatch(r'/+v[24]/avatar/?',urlsplit(target).path)) or
            method=='POST' and bool(re.fullmatch(r'/+v1/avatar/(?:set-wearing-assets|set-scales|set-body-colors|set-player-avatar-type)/?',urlsplit(target).path)))

    @staticmethod
    def avatar_update_result():
        # UpdateAvatarDefinitionResponseV4 is an acknowledgement, not AvatarDefinition.
        return {'success': True, 'invalidAssets': [], 'validation': {
            'invalidAssets': [], 'invalidBackground': [], 'invalidProfileFrame': [],
            'invalidEmotes': [], 'invalidThumbnailCustomizations': []}}

    def avatar_user(self, target):
        match = re.search(r'/users/(\d+)', urlsplit(target).path)
        query = parse_qs(urlsplit(target).query)
        return int(match[1]) if match else number(query.get('userId', [''])[0]) or self.data.get('activeUserId')

    def profile_avatar(self, host, target, value):
        if not isinstance(value, dict):
            return value
        if host == 'avatar.roblox.com' and '/avatar-fetch' in target:
            uid = self.avatar_user(target)
            model = self.data.get('localAvatars', {}).get(str(uid))
            if not model or not isinstance(value.get('assetAndAssetTypeIds'), list):
                return value
            model=avatar_model.canonical(model)
            result = copy.deepcopy(value)
            original = {a['assetId']: a for a in value['assetAndAssetTypeIds']}
            animation_types = {48:'climb', 50:'fall', 51:'idle', 52:'jump', 53:'run', 54:'swim', 55:'walk', 78:'mood'}
            assets, animations = [], {}
            for asset in model.get('assets', []):
                kind = asset.get('assetType', {})
                kind = kind.get('id') if isinstance(kind, dict) else kind
                if kind in animation_types:
                    animations[animation_types[kind]] = asset['id']
                    if kind != 78:
                        continue
                if not kind:
                    kind = original.get(asset['id'], {}).get('assetTypeId')
                if not kind:
                    continue
                entry = copy.deepcopy(original.get(asset['id'], {}))
                entry.update({'assetId': asset['id'], 'assetTypeId': kind})
                if 'meta' in asset: entry['meta'] = copy.deepcopy(asset['meta'])
                assets.append(entry)
            result['assetAndAssetTypeIds'] = assets
            result['animationAssetIds'] = animations
            result['resolvedAvatarType'] = model.get('playerAvatarType', result.get('resolvedAvatarType'))
            if 'scales' in model: result['scales'] = copy.deepcopy(model['scales'])
            if 'bodyColors' in model:
                result['bodyColor3s'] = {k + '3' if k.endswith('Color') else k:v for k,v in model['bodyColors'].items()}
            print('[LOCAL PROFILE] Replayed saved equipment in the profile 3D avatar', flush=True)
            return result
        if 'profile-platform-api/v1/profiles/get' in target:
            uid = number(value.get('profileId'))
            model = self.data.get('localAvatars', {}).get(str(uid))
            wearing = value.get('components', {}).get('CurrentlyWearing', {})
            if not model or not isinstance(wearing.get('assets'), list):
                return value
            result = copy.deepcopy(value)
            local_ids = {a['id'] for a in model.get('assets', [])}
            baseline = self.data.get('avatarBaselines', {}).get(str(uid), {}).get('avatarModel', {})
            real_ids = {a['id'] for a in baseline.get('assets', [])}
            rows = [copy.deepcopy(a) for a in wearing['assets'] if a.get('itemType') == 'Bundle' or a.get('assetId') in local_ids or a.get('assetId') not in real_ids]
            known = {a.get('assetId') for a in rows}
            hidden_types = {17,27,28,29,30,31,48,49,50,51,52,53,54,55,56,78,79}
            for asset in model.get('assets', []):
                kind = asset.get('assetType', {})
                kind = kind.get('id') if isinstance(kind, dict) else kind
                if asset['id'] not in known and kind not in hidden_types:
                    rows.append({'assetId': asset['id'], 'itemType': 'Asset'})
            result['components']['CurrentlyWearing']['assets'] = rows
            print('[LOCAL PROFILE] Updated the local Currently Wearing list', flush=True)
            return result
        return value

    def profile_badge_preview(self, host, target, value):
        # Cosmetic profile header only. Never match subscription validation,
        # eligibility, checkout, discounts, or other entitlement responses.
        route=urlsplit(target).path.rstrip('/')
        if host!='apis.roblox.com' or route not in (
                '/user-profile-api/v1/user/profiles/get-profiles',
                '/profile-platform-api/v1/profiles/get'):
            return value
        if not isinstance(value,dict):return value
        uid=self.data.get('activeUserId')
        if not isinstance(uid,int) or uid<=0:return value
        try:
            preferences=json.loads((self.path.parent/'local-profile-badges.json').read_text())
        except (OSError,ValueError):return value
        settings=dict(preferences.get('defaults',{}))
        settings.update(preferences.get('accounts',{}).get(str(uid),{}))
        plus=settings.get('plusBadgePreview') is True
        verified=settings.get('verifiedBadgePreview') is True
        staff=settings.get('staffBadgePreview') is True
        if not any((plus,verified,staff)):return value
        if route=='/profile-platform-api/v1/profiles/get':
            header=value.get('components',{}).get('UserProfileHeader')
            if number(value.get('profileId'))!=uid or not isinstance(header,dict) or number(header.get('userId'))!=uid:
                return value
            result=copy.deepcopy(value)
            header=result['components']['UserProfileHeader']
            for enabled,field in ((plus,'isRobloxPlus'),(verified,'isVerified'),(staff,'isRobloxAdmin')):
                if enabled:header[field]=True
            print('[LOCAL PROFILE] Applied own-account cosmetic profile badge previews',flush=True)
            return result
        details=value.get('profileDetails')
        if not isinstance(details,list):return value
        matches=[index for index,row in enumerate(details) if isinstance(row,dict)
                 and number(row.get('userId'))==uid]
        if not matches:return value
        result=copy.deepcopy(value)
        for index in matches:
            row=result['profileDetails'][index]
            if plus:row['hasRobloxSubscription']=True
            if verified:row['isVerified']=True
            # Staff is a captured legacy-header field. Only update it here if
            # this profile-data projection actually exposes the same field.
            if staff and 'isRobloxAdmin' in row:row['isRobloxAdmin']=True
        print('[LOCAL PROFILE] Applied own-account cosmetic profile badge previews',flush=True)
        return result

    def _is_r15_switch_asset(self, asset):
        if not isinstance(asset, dict):
            return False
        kind = body_assets.asset_type(asset)
        aid = number(asset.get('id'))
        if kind is None and aid is not None:
            for meta in self.data.get('metadata', {}).values():
                if isinstance(meta, dict) and meta.get('id') == aid:
                    kind = number(meta.get('assetTypeId'))
                    break
        if kind in range(64, 73) or kind == 79:
            return True
        if not aid:
            return False
        rbxm = self.path.parent / 'avatar-models' / f'{aid}.rbxm'
        if not rbxm.is_file():
            return False
        if kind in (8, 41, 42, 43, 44, 45, 46, 47, 57, 58, 76, 77):
            try:
                from read_avatar_model import read_model
                rows = read_model(rbxm)
                handles = {r['id'] for r in rows if r['class'] in ('Part', 'MeshPart') and r['properties'].get('Name') == 'Handle'}
                return any(r['class'] == 'WrapLayer' and r.get('parent') in handles for r in rows)
            except (ValueError, OSError):
                return False
        if kind in (27, 28, 29, 30, 31):
            try:
                body_assets.describe(rbxm, kind, 'R6')
                return False
            except (ValueError, OSError):
                return True
        return False

    def apply_avatar(self, target, fields, baseline):
        uid = self.data.get('activeUserId')
        if not uid:
            raise ValueError('Local avatar requires an authenticated account identity')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        (self.path.parent / 'avatar-equip-request-sample.json').write_text(json.dumps(fields, indent=2), encoding='utf8')
        if not isinstance(baseline, dict) or not isinstance(baseline.get('avatarModel'), dict):
            baseline = self.data.get('avatarBaselines', {}).get(str(uid), {})
        avatars = self.data.get('localAvatars', {})
        model = avatar_model.canonical(avatars.get(str(uid), baseline.get('avatarModel', {})))
        previous_rig = str(model.get('playerAvatarType', 'R15')).upper()
        previous_assets = copy.deepcopy(model.get('assets', []))
        previous_scales = copy.deepcopy(model.get('scales', {}))
        # Older avatar endpoints send scales/colors as the root object.
        path=urlsplit(target).path.rstrip('/')
        if path.endswith('/set-scales'):fields={'scales':fields}
        elif path.endswith('/set-body-colors'):fields={'bodyColors':fields}
        definition = fields.get('avatarDefinition')
        config_patch = definition.get('updateAvatarConfig') if isinstance(definition, dict) else None
        emote_patch = config_patch.get('emoteRequestModels') if isinstance(config_patch, dict) else None
        emotes = None
        if emote_patch is not None:
            if not isinstance(emote_patch, list) or len(emote_patch) > 8:
                raise ValueError('Equipped emotes must contain at most eight slots')
            emotes=[]; slots=set()
            metadata={m['id']:m for m in self.data['metadata'].values()}
            for item in emote_patch:
                if not isinstance(item, dict):raise ValueError('Invalid equipped emote')
                slot=number(item.get('position'));asset_id=number(item.get('assetId'))
                if slot not in range(1,9) or slot in slots or not asset_id:
                    raise ValueError('Emote slots must be unique positions from one to eight')
                slots.add(slot)
                emotes.append({'position':slot,'assetId':asset_id,
                               'assetName':metadata.get(asset_id,{}).get('name',f'Emote {asset_id}')})
            emotes.sort(key=lambda item:item['position'])
        patch = (definition.get('updateAvatarModel') if isinstance(definition, dict) else None)
        if patch is None:
            patch = {} if emotes is not None else fields.get('avatarModel', fields.get('avatar', fields))
        if not isinstance(patch, dict):
            raise ValueError('Unsupported local avatar request')
        if 'scales' in patch:
            if not isinstance(patch['scales'],dict):raise ValueError('Avatar scales must be an object')
            for value in patch['scales'].values():
                if isinstance(value,bool):raise ValueError('Invalid avatar scale')
                try:scale=float(value)
                except (TypeError,ValueError):raise ValueError('Invalid avatar scale') from None
                if not math.isfinite(scale) or scale<0:raise ValueError('Invalid avatar scale')
        for key in ('scales', 'playerAvatarType', 'bodyColors', 'assets'):
            if key not in patch:
                continue
            if isinstance(patch[key], dict) and isinstance(model.get(key), dict):
                model[key].update(copy.deepcopy(patch[key]))
            else:
                model[key] = copy.deepcopy(patch[key])
        if 'assetIds' in patch:
            if not isinstance(patch['assetIds'],list):raise ValueError('Asset IDs must be a list')
            model['assets'] = [{'id': asset} for asset in patch['assetIds']]
        if emotes is None and 'assets' not in patch and 'assetIds' not in patch and not any(k in patch for k in ('scales','bodyColors','playerAvatarType')):
            raise ValueError('Unrecognized avatar fields; original request remains blocked')
        known = {number(a.get('id')): a for a in baseline.get('avatarModel', {}).get('assets', []) if isinstance(a, dict)}
        known.update({number(a.get('id')):a for a in avatars.get(str(uid),{}).get('assets',[]) if isinstance(a,dict)})
        metadata = {m['id']: m for m in self.data['metadata'].values()}
        enriched = []
        if not isinstance(model.get('assets',[]),list):raise ValueError('Assets must be a list')
        for item in model.get('assets', []):
            item = {'id': item} if isinstance(item, (int, str)) else item
            if not isinstance(item,dict):raise ValueError('Asset entry must contain an ID')
            asset_id = number(item.get('id', item.get('assetId')))
            if not asset_id or asset_id<1:raise ValueError('Asset ID must be a positive integer')
            if 'meta' in item and not isinstance(item['meta'],dict):raise ValueError('Asset metadata must be an object')
            entry = copy.deepcopy(known.get(asset_id, {})); entry.update(item); entry['id'] = asset_id
            meta = metadata.get(asset_id)
            if meta:
                entry.setdefault('name', meta['name'])
                type_id = meta.get('assetTypeId')
                type_name = ASSET_NAMES.get(type_id,'Accessory')
                entry.setdefault('assetType', {'id': type_id, 'name': type_name})
            enriched.append(entry)
        model['assets'] = enriched
        model = avatar_model.canonical(model)
        new_rig = str(model.get('playerAvatarType', previous_rig or 'R15')).upper()
        assets_updated = 'assets' in patch or 'assetIds' in patch
        backups = self.data.setdefault('localR15SwitchBackups', {})
        uid_key = str(uid)
        if previous_rig != 'R6' and new_rig == 'R6':
            # The editor can filter a head and layered garments in different
            # requests. Snapshot the R15 selection before any of them arrive.
            dropped_r15 = [copy.deepcopy(a) for a in previous_assets
                           if isinstance(a, dict) and self._is_r15_switch_asset(a)]
            dropped_scales = {k: previous_scales[k] for k in ('proportion', 'bodyType')
                              if k in previous_scales}
            backups[uid_key] = {
                'assets': dropped_r15,
                'scales': dropped_scales,
            }
        elif previous_rig == 'R6' and new_rig == 'R6' and assets_updated:
            current_backup = backups.get(uid_key)
            if isinstance(current_backup, dict):
                new_ids = {number(a.get('id')) for a in model.get('assets', []) if isinstance(a, dict)}
                dropped_r15 = [copy.deepcopy(a) for a in previous_assets
                               if isinstance(a, dict) and number(a.get('id')) not in new_ids and self._is_r15_switch_asset(a)]
                if dropped_r15:
                    existing_backup_ids = {number(a.get('id')) for a in current_backup.get('assets', []) if isinstance(a, dict)}
                    for item in dropped_r15:
                        if number(item.get('id')) not in existing_backup_ids:
                            current_backup.setdefault('assets', []).append(item)
                            existing_backup_ids.add(number(item.get('id')))
        elif previous_rig == 'R6' and new_rig == 'R15':
            backup = backups.pop(uid_key, None)
            if isinstance(backup, dict):
                restored_assets = list(model.get('assets', []))
                existing_ids = {number(a.get('id')) for a in restored_assets if isinstance(a, dict)}
                existing_slots = {}
                for a in restored_assets:
                    if not isinstance(a, dict):
                        continue
                    k = body_assets.asset_type(a)
                    if k in body_assets.BODY_TYPES:
                        existing_slots[body_assets.BODY_TYPES[k]] = number(a.get('id'))
                has_explicit_layered = assets_updated and any(
                    body_assets.asset_type(a) in range(64, 73) for a in restored_assets if isinstance(a, dict)
                )
                for item in backup.get('assets', []):
                    aid = number(item.get('id')) if isinstance(item, dict) else None
                    if not aid or aid in existing_ids:
                        continue
                    r_kind = body_assets.asset_type(item)
                    r_slot = body_assets.BODY_TYPES.get(r_kind)
                    if r_slot:
                        if r_slot not in existing_slots:
                            restored_assets.append(copy.deepcopy(item))
                            existing_ids.add(aid)
                            existing_slots[r_slot] = aid
                    elif not has_explicit_layered:
                        restored_assets.append(copy.deepcopy(item))
                        existing_ids.add(aid)
                model['assets'] = restored_assets
                for k, v in backup.get('scales', {}).items():
                    supplied=patch.get('scales',{})
                    unchanged=k in supplied and k in previous_scales and float(supplied[k])==float(previous_scales[k])
                    if k not in supplied or unchanged:
                        model.setdefault('scales', {})[k] = v
                model = avatar_model.canonical(model)
        elif previous_rig == 'R15' and new_rig == 'R15' and assets_updated:
            backups.pop(uid_key, None)
        if not backups:
            self.data.pop('localR15SwitchBackups', None)
        body_assets.validate_selection(model)
        self.data.setdefault('localAvatars', {})[str(uid)] = model
        if emotes is not None:
            self.data.setdefault('localAvatarConfigurations',{}).setdefault(str(uid),{})['emotes']=emotes
            print(f'[LOCAL EMOTES] Saved {len(emotes)} equipped emote slots locally',flush=True)
        self.save()
        self._record_avatar_transition(path,fields,patch,previous_rig,previous_assets,model)
        result = copy.deepcopy(baseline)
        result['avatarModel'] = copy.deepcopy(model)
        result.setdefault('avatarConfigurations', None)
        if emotes is not None:
            config=copy.deepcopy(result.get('avatarConfigurations') or {})
            config['emotes']=copy.deepcopy(emotes);result['avatarConfigurations']=config
        print(f'[LOCAL EQUIP] Saved {len(model.get("assets", []))} equipped assets locally; avatar write NOT forwarded', flush=True)
        return result

    def _record_avatar_transition(self,path,fields,patch,previous_rig,previous_assets,model):
        """Bounded local equipment diagnostics, without HTTP headers or credentials."""
        history_path=self.path.parent/'avatar-rig-transition-history.json'
        try:
            try:history=json.loads(history_path.read_text())
            except (OSError,ValueError):history=[]
            if not isinstance(history,list):history=[]
            history.append({'time':time.time(),'path':path,'updateTypes':fields.get('updateTypes'),
                'request':{k:copy.deepcopy(patch[k]) for k in ('assets','assetIds','playerAvatarType','scales') if k in patch},
                'before':{'rig':previous_rig,'assetIds':[a.get('id') for a in previous_assets if isinstance(a,dict)]},
                'after':{'rig':model.get('playerAvatarType'),'assetIds':[a.get('id') for a in model.get('assets',[]) if isinstance(a,dict)]}})
            history_path.write_text(json.dumps(history[-32:],indent=2),encoding='utf8')
        except OSError:pass

    def observe(self, host, target, value):
        bundle_match=re.fullmatch(r'/v1/bundles/(\d+)/details',urlsplit(target).path)
        if host=='catalog.roblox.com' and bundle_match and isinstance(value,dict):
            bundle_id=int(bundle_match[1])
            cid=str(value.get('collectibleItemId') or 'local-bundle-'+str(bundle_id))
            meta={'id':bundle_id,'name':value.get('name',f'Bundle {bundle_id}'),
                'itemType':'Bundle','assetTypeId':None,'collectibleItemId':cid,
                'bundleType':BUNDLE_TYPES.get(value.get('bundleType'),number(value.get('bundleType'))),
                'items':copy.deepcopy(value.get('items',[]))}
            for field in ('price','priceInRobux','lowestPrice','expectedPrice'):
                if field in value:meta[field]=copy.deepcopy(value[field])
            if self.data['metadata'].get(cid)!=meta:
                self.data['metadata'][cid]=meta
                self.save()
        if self.startup_notice_route(host,target):
            self.path.parent.mkdir(parents=True,exist_ok=True)
            (self.path.parent/'startup-notice-sample.json').write_text(json.dumps(value,indent=2),encoding='utf8')
        self.observe_theme_settings(host,target,value)
        self.observe_home_display_schema(host,target,value)
        changed = False
        sample = None
        if 'profile-platform-api/v1/profiles/get' in target: sample = 'profile-platform-sample.json'
        elif 'user-profile-api/v1/user/profiles/get-profiles' in target: sample = 'user-profile-sample.json'
        elif '/avatar-fetch' in target: sample = 'avatar-fetch-sample.json'
        elif host == 'thumbnails.roblox.com': sample = 'thumbnail-sample.json'
        if sample:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            (self.path.parent / sample).write_text(json.dumps({'host': host, 'target': target, 'body': value}, indent=2), encoding='utf8')
        if self.avatar_route(host, target) and isinstance(value, dict) and (
                isinstance(value.get('avatarModel'), dict) or isinstance(value.get('assets'),list)):
            uid = self.avatar_user(target)
            if uid:
                baseline=value if isinstance(value.get('avatarModel'),dict) else {'avatarModel':value}
                baselines=self.data.setdefault('avatarBaselines', {})
                if baselines.get(str(uid))!=baseline:
                    baselines[str(uid)] = copy.deepcopy(baseline)
                    changed = True
        if '/avatar-inventory' in target or 'marketplace-items/' in target and '/details' in target:
            name = 'avatar-inventory-sample.json' if '/avatar-inventory' in target else 'item-details-sample.json'
            self.path.parent.mkdir(parents=True, exist_ok=True)
            (self.path.parent / name).write_text(json.dumps({'host': host, 'target': target, 'body': value}, indent=2), encoding='utf8')
        if host == 'users.roblox.com' and '/users/authenticated' in target and isinstance(value, dict):
            uid = number(value.get('id'))
            if uid and self.data.get('activeUserId') != uid:
                self.data['activeUserId'] = uid
                changed = True

        def walk(node, inherited=None):
            nonlocal changed
            if isinstance(node, list):
                for item in node:
                    walk(item, inherited)
            elif isinstance(node, dict):
                item = dict(inherited or {}); item.update(node)
                cid = item.get('collectibleItemId')
                asset = next((number(item.get(k)) for k in ('assetId', 'itemTargetId', 'itemId', 'id') if number(item.get(k))), None)
                # Body component assets often have no standalone collectible ID.
                # Learn their type from actual catalog/inventory rows rather than guessing.
                category=node.get('itemCategory',{})
                category=category if isinstance(category,dict) else {}
                raw=node.get('assetTypeId',node.get('assetType',category.get('itemSubType')))
                if isinstance(raw,dict):raw=raw.get('id')
                type_id=number(raw) or ASSET_TYPES.get(str(raw).replace(' ','').lower())
                is_bundle=node.get('itemType') in ('Bundle',2) or category.get('itemType')==2
                if asset and type_id and not is_bundle and (host=='catalog.roblox.com' or self.inventory_route(host,target)):
                    key=str(cid or 'local-asset-'+str(asset))
                    previous=self.data['metadata'].get(key,{})
                    typed_meta={**previous,'id':asset,'assetTypeId':type_id,'itemType':'Asset',
                        'name':node.get('name',node.get('itemName',previous.get('name',f'Item {asset}'))),
                        'collectibleItemId':key}
                    if previous!=typed_meta:
                        self.data['metadata'][key]=typed_meta
                        changed=True
                if cid and asset:
                    old = self.data['metadata'].get(str(cid), {})
                    raw_type = item.get('assetTypeId', item.get('assetType'))
                    if isinstance(raw_type,dict):raw_type=raw_type.get('id')
                    asset_type = number(raw_type) or ASSET_TYPES.get(str(raw_type).replace(' ', '').lower()) or old.get('assetTypeId')
                    target_type = item.get('itemTargetType')
                    kind = 'Asset' if target_type == 1 else 'Bundle' if target_type == 2 else item.get('itemType', item.get('type'))
                    if kind not in ('Asset', 'Bundle'):
                        kind = old.get('itemType') if old.get('itemType') in ('Asset', 'Bundle') else 'Asset'
                    meta = {'id': asset, 'name': str(item.get('name', item.get('assetName', f'Item {asset}'))),
                            'assetTypeId': asset_type,
                            'itemType': kind,
                            'collectibleItemId': str(cid)}
                    for extra in ('items','productId','collectibleProductId','bundleType',
                                  'price','priceInRobux','lowestPrice','expectedPrice'):
                        if extra in item:meta[extra]=copy.deepcopy(item[extra])
                        elif extra in old:meta[extra]=copy.deepcopy(old[extra])
                    for price_key in ('price','priceInRobux','lowestPrice'):
                        if price_key not in meta:
                            for nested_key in ('product','collectibleItemDetail'):
                                detail=item.get(nested_key)
                                if isinstance(detail,dict) and price_key in detail:
                                    meta[price_key]=copy.deepcopy(detail[price_key])
                                    break
                    if isinstance(meta.get('bundleType'),str):meta['bundleType']=BUNDLE_TYPES.get(meta['bundleType'],number(meta['bundleType']))
                    if self.data['metadata'].get(str(cid)) != meta:
                        self.data['metadata'][str(cid)] = meta
                        changed = True
                context = {k: item[k] for k in ('id','itemId','assetId','itemTargetId','itemType','type','assetTypeId','assetType','name') if k in item}
                for child in node.values():
                    if isinstance(child, (dict, list)):
                        walk(child, context)
        walk(value)
        if changed:
            by_id={m['id']:m for m in self.data['metadata'].values() if m.get('assetTypeId') and m.get('itemType')!='Bundle'}
            for saved in self.data.get('localAvatars',{}).values():
                for asset in saved.get('assets',[]):
                    meta=by_id.get(asset.get('id'))
                    existing_type=asset.get('assetType')
                    existing_type=existing_type.get('id') if isinstance(existing_type,dict) else number(existing_type)
                    if meta and not existing_type:
                        asset['assetType']={'id':meta['assetTypeId']}
                        asset.setdefault('name',meta['name'])
            self.save()

    def record(self, target, fields):
        with self._lock:
            self._sync_state()
            return self._record_unlocked(target,fields)

    def _record_unlocked(self, target, fields):
        if not isinstance(fields,dict):return False
        match = re.search(r'/marketplace-sales/v\d+/item/([^/]+)/purchase-(?:item|resale)', target)
        if not match:
            return self.record_purchase_items(target,fields)
        uid = number(fields.get('expectedPurchaserId')) or number(fields.get('purchaserId')) or self.data.get('activeUserId')
        # Never guess which account owns a simulated purchase.
        if not uid:
            print('[LOCAL INVENTORY] Waiting for authenticated user identity; purchase not assigned', flush=True)
            return False
        self.data['activeUserId'] = uid
        cid = match[1]
        meta = self.data['metadata'].get(cid)
        if meta and meta.get('itemType')=='Bundle' and ('items' not in meta or not meta.get('bundleType')):
            self.resolve_bundle(meta)
        if meta and not meta.get('assetTypeId') and meta.get('itemType') != 'Bundle':
            try:
                import urllib.request
                with urllib.request.urlopen(f"https://catalog.roblox.com/v1/catalog/items/{meta['id']}/details?itemType=Asset", timeout=5) as response:
                    self.observe('catalog.roblox.com', '/v1/catalog/items/details', json.load(response))
            except Exception as error:
                print(f'[LOCAL INVENTORY] Catalog metadata lookup deferred: {type(error).__name__}', flush=True)
        price = next((number(fields.get(key)) for key in
                      ('expectedPrice','expectedPriceInRobux','priceInRobux','price')
                      if number(fields.get(key)) is not None and number(fields.get(key)) > 0), None)
        if price is None and meta:
            # Resale detail responses can report price=0 while the actual ask is
            # in lowestPrice. Prefer a positive cached price over that sentinel.
            price = next((number(meta.get(key)) for key in
                          ('priceInRobux','price','lowestPrice','expectedPrice')
                          if number(meta.get(key)) is not None and number(meta.get(key)) > 0), None)
        if price is None:
            price = next((number(fields.get(key)) for key in
                          ('expectedPrice','expectedPriceInRobux','priceInRobux','price')
                          if number(fields.get(key)) is not None), None)
        if price is None and meta:
            price = next((number(meta.get(key)) for key in
                          ('priceInRobux','price','lowestPrice','expectedPrice')
                          if number(meta.get(key)) is not None), None)
        # A direct catalog purchase must have a known price. This keeps the local
        # balance honest instead of silently granting an item at an unknown cost.
        if price is None:
            print('[LOCAL INVENTORY] Purchase simulation skipped: item price is unknown', flush=True)
            return False
        previous = next((p for p in self.data['purchases']
                         if p['userId'] == uid and p['collectibleItemId'] == cid), None)
        if previous:
            # Migrate a previously recorded zero-cost resale simulation once
            # metadata reveals its actual ask price.
            old_price = number(previous.get('price'))
            if old_price in (None, 0) and price > 0:
                balance = self.preview_balance()
                if price > balance:
                    print(f'[LOCAL INVENTORY] Purchase simulation declined: need {price}, balance {balance}', flush=True)
                    return False
                self.data['previewBalance'] = balance - price
                previous.update({'price': price, 'balanceAfter': balance - price})
                self.save()
                print(f'[LOCAL INVENTORY] Corrected local resale charge; {price} deducted; balance {balance - price}', flush=True)
            if meta and meta.get('itemType')=='Bundle':self.expand_bundle(meta,uid)
            return True
        balance = self.preview_balance()
        if price > balance:
            print(f'[LOCAL INVENTORY] Purchase simulation declined: need {price}, balance {balance}', flush=True)
            return False
        self.data['previewBalance'] = balance - price
        self.data['purchases'].append({'userId': uid, 'collectibleItemId': cid,
                                       'created': datetime.now(timezone.utc).isoformat(), 'simulation': True,
                                       'price': price, 'balanceAfter': balance - price})
        self.save()
        print(f'[LOCAL INVENTORY] Local simulated purchase recorded; {price} deducted; balance {balance - price}', flush=True)
        if meta and meta.get('itemType')=='Bundle':
            self.expand_bundle(meta,uid)
        return True

    def expand_bundle(self,meta,uid):
        for item in meta.get('items',[]):
            if not isinstance(item,dict) or item.get('type',item.get('itemType','Asset'))!='Asset':continue
            asset=number(item.get('id'))
            if not asset:continue
            key='local-bundle-asset-'+str(asset)
            self.data['metadata'].setdefault(key,{'id':asset,'name':item.get('name',f'Item {asset}'),
                'itemType':'Asset','assetTypeId':number(item.get('assetTypeId',item.get('assetType'))),'collectibleItemId':key})
            self.record('/marketplace-sales/v1/item/'+key+'/purchase-item',{'expectedPurchaserId':uid,
                'expectedPrice':0})

    def record_purchase_items(self,target,fields):
        uid=self.data.get('activeUserId')
        if not uid:return False
        candidates=[]
        agreed_prices={}
        def walk(node):
            if isinstance(node,list):
                for item in node:walk(item)
            elif isinstance(node,dict):
                cid=node.get('collectibleItemId')
                asset=number(node.get('assetId')) or number(node.get('itemId'))
                kind='Bundle' if node.get('itemType') in ('Bundle',2) or node.get('bundleId') else 'Asset'
                asset=number(node.get('bundleId')) or asset
                product=number(node.get('productId'))
                collectible_product=node.get('collectibleProductId')
                if cid or asset or product or collectible_product:
                    for key,meta in self.data['metadata'].items():
                        if (cid and key==str(cid) or asset and meta.get('id')==asset and meta.get('itemType','Asset')==kind
                                or product and meta.get('productId')==product
                                or collectible_product and meta.get('collectibleProductId')==collectible_product):
                            candidates.append(key)
                            agreed=number(node.get('agreedPriceRobux'))
                            if agreed is not None:agreed_prices[key]=agreed
                for key,item in node.items():
                    if isinstance(item,(dict,list)):walk(item)
        walk(fields)
        bundle=re.search(r'/bundles/(\d+)/(?:purchase|buy)',target)
        if bundle:walk({'bundleId':int(bundle[1])})
        product=re.search(r'/purchases/products/(\d+)',target)
        if product:walk({'productId':int(product[1])})
        success=True
        for cid in dict.fromkeys(candidates):
            purchase_fields=dict(fields)
            purchase_fields.setdefault('expectedPurchaserId',uid)
            if cid in agreed_prices:purchase_fields['expectedPrice']=agreed_prices[cid]
            success=self.record('/marketplace-sales/v1/item/'+cid+'/purchase-item',purchase_fields) and success
        return success

    def resolve_bundle(self,meta):
        """Public metadata read only; never submits a purchase or forwards credentials."""
        cache=self.path.parent/'bundle-details'/f'{meta["id"]}.json'
        try:
            if cache.exists():details=json.loads(cache.read_text(encoding='utf8'))
            else:
                import urllib.request
                with urllib.request.urlopen(f'https://catalog.roblox.com/v1/bundles/{meta["id"]}/details',timeout=4) as response:
                    details=json.load(response)
                if number(details.get('id'))!=meta['id']:return
                cache.parent.mkdir(parents=True,exist_ok=True)
                cache.write_text(json.dumps(details),encoding='utf8')
            if number(details.get('id'))!=meta['id']:return
            meta['items']=copy.deepcopy(details.get('items',[]))
            raw=details.get('bundleType')
            meta['bundleType']=BUNDLE_TYPES.get(raw,number(raw))
        except Exception as error:
            print(f'[LOCAL BUNDLE] Metadata deferred for {meta["id"]}: {type(error).__name__}',flush=True)

    def merge(self, host, target, value):
        self.observe(host, target, value)
        outfits=local_outfits.merge(self,host,target,value)
        headshot=local_headshots.merge(self,host,target,outfits)
        if headshot is not outfits:return headshot
        if host=='avatar.roblox.com' and urlsplit(target).path.rstrip('/')=='/v1/avatar-inventory':
            outfit_query=parse_qs(urlsplit(target).query)
            if any(re.fullmatch(r'itemCategories\[\d+\]\.itemType',key) and 'outfit' in [v.lower() for v in values]
                   for key,values in outfit_query.items()):return outfits
        value=outfits
        notice=self.startup_notice_preview(host,target,value)
        if notice is not value:return notice
        theme=self.theme_response(host,target,value)
        if theme is not value:return theme
        home=self.home_plus_preview(host,target,value)
        if home is not value:return home
        profile = self.profile_avatar(host, target, value)
        profile = self.profile_badge_preview(host,target,profile)
        if profile is not value:
            return profile
        route = urlsplit(target)
        if self.avatar_route(host, target):
            uid = self.avatar_user(target)
            model = self.data.get('localAvatars', {}).get(str(uid))
            config = self.data.get('localAvatarConfigurations',{}).get(str(uid))
            if (model or config) and isinstance(value, dict):
                result = copy.deepcopy(value)
                if model and 'avatarModel' in result:
                    result['avatarModel'] = avatar_model.canonical(model)
                elif model and 'assets' in result:
                    result=avatar_model.project_flat(model,result)
                elif model and 'assetIds' in result:
                    result['assetIds'] = [a['id'] for a in model.get('assets', [])]
                if config is not None and 'emotes' in config:
                    if 'avatarModel' in result:
                        merged=copy.deepcopy(result.get('avatarConfigurations') or {})
                        merged['emotes']=copy.deepcopy(config['emotes'])
                        result['avatarConfigurations']=merged
                    elif 'assets' in result or 'emotes' in result:
                        result['emotes']=copy.deepcopy(config['emotes'])
                print('[LOCAL EQUIP] Restored local avatar in the app response', flush=True)
                return result
            return value
        if not self.inventory_route(host,target):
            return value
        if not isinstance(value, dict):
            return value
        avatar_format = isinstance(value.get('avatarInventoryItems'), list)
        data_key = 'avatarInventoryItems' if avatar_format else 'data'
        if not isinstance(value.get(data_key), list):
            return value
        query = parse_qs(route.query)
        if query.get('cursor', [''])[0] or query.get('pageToken', [''])[0]:
            return value
        user_match = re.search(r'/users/(\d+)', route.path)
        uid = int(user_match[1]) if user_match else number(query.get('userId', [''])[0]) or self.data.get('activeUserId')
        if not uid:
            return value
        type_match = re.search(r'/inventory/(\d+)', route.path)
        allowed = {int(type_match[1])} if type_match else set()
        for key in ('assetTypes', 'assetTypeIds', 'assetTypeId', 'assetType', 'assetTypes[]', 'assetTypeIds[]'):
            for item in query.get(key, []):
                if any(v and not v.isdigit() and v.lower() not in ASSET_TYPES for v in item.split(',')):
                    return value
                allowed.update(int(v) if v.isdigit() else ASSET_TYPES[v.lower()]
                               for v in item.split(',') if v.isdigit() or v.lower() in ASSET_TYPES)
        for key in ('itemSubTypes', 'itemSubType', 'itemCategory.itemSubType'):
            for item in query.get(key, []):
                for v in item.split(','):
                    if v.isdigit():allowed.add(int(v))
                    elif v.lower() in ASSET_TYPES:allowed.add(ASSET_TYPES[v.lower()])
                    elif v:return value
        for key,values in query.items():
            if re.fullmatch(r'itemCategories\[\d+\]\.itemSubType',key):
                allowed.update(int(v) for item in values for v in item.split(',') if v.isdigit())
        category_filters=[]
        for key in ('itemCategories','itemCategory','itemCategories[]'):
            category_filters.extend(query.get(key,[]))
        for item in category_filters:
            try:
                categories = json.loads(item)
                if isinstance(categories, dict): categories = [categories]
                if not isinstance(categories,list):return value
                for category in categories:
                    pair=inventory_category(category)
                    if pair is None:return value
                    if pair[1] is not None:allowed.add(pair[1])
            except (ValueError, TypeError, KeyError):
                return value
        allowed.discard(0)
        # Asset subtypes and bundle subtypes are different namespaces. Keep
        # each requested itemType/itemSubType pair together.
        category_pairs=[]
        indexed={}
        for key,values in query.items():
            match=re.fullmatch(r'itemCategories\[(\d+)\]\.(itemType|itemSubType)',key)
            if match:
                category_value=values[0]
                parsed_value=number(category_value)
                if match[2]=='itemType':
                    parsed_value={'asset':1,'bundle':2,'outfit':3}.get(str(category_value).lower(),parsed_value)
                elif parsed_value is None:
                    parsed_value=ASSET_TYPES.get(str(category_value).lower(),BUNDLE_TYPES.get(str(category_value)))
                if category_value and parsed_value is None:return value
                indexed.setdefault(match[1],{})[match[2]]=parsed_value
        for item in category_filters:
            try:
                parsed=json.loads(item)
                for entry in parsed if isinstance(parsed,list) else [parsed]:
                    pair=inventory_category(entry)
                    if pair is None:return value
                    category_pairs.append(pair)
            except (ValueError,TypeError):pass
        category_pairs.extend((c.get('itemType'),c.get('itemSubType')) for c in indexed.values())
        if 'itemCategory.itemType' in query or 'itemType' in query:
            pair=inventory_category({'itemType':query.get('itemCategory.itemType',query.get('itemType',['']))[0],
                'itemSubType':query.get('itemCategory.itemSubType',query.get('itemSubType',['']))[0]})
            if pair is None:return value
            category_pairs.append(pair)
        bundle_route = '/bundles' in route.path
        rows = value[data_key]
        known = {str(r.get('assetId', r.get('itemId', r.get('id')))) for r in rows if isinstance(r, dict)}
        added = []
        ordered=sorted(enumerate(self.data['purchases']),
            key=lambda pair:(pair[1]['created'],pair[0]),reverse=True)
        for _,purchase in ordered:
            if purchase['userId'] != uid:
                continue
            meta = self.data['metadata'].get(purchase['collectibleItemId'])
            if not meta or str(meta['id']) in known:
                continue
            is_bundle = meta.get('itemType') == 'Bundle'
            subtype=meta.get('bundleType') if is_bundle else meta.get('assetTypeId')
            if isinstance(subtype,str):subtype=BUNDLE_TYPES.get(subtype,number(subtype)) if is_bundle else number(subtype)
            if category_pairs and not any((kind is None or kind==(2 if is_bundle else 1)) and
                    (sub is None or sub==0 or sub==subtype) for kind,sub in category_pairs):continue
            if (not avatar_format and bundle_route != is_bundle) or (not category_pairs and allowed and subtype not in allowed):
                continue
            instance = 800000000000000 + meta['id']
            row = {'id': meta['id'], 'assetId': meta['id'], 'name': '[Local simulation] ' + meta['name'],
                   'assetName': '[Local simulation] ' + meta['name'], 'assetTypeId': meta.get('assetTypeId'),
                   'assetType': meta.get('assetTypeId'), 'userAssetId': instance, 'instanceId': str(instance),
                   'created': purchase['created'], 'updated': purchase['created'], 'simulation': True}
            if avatar_format:
                row = {'itemId': meta['id'],
                       'itemCategory': {'itemType': 2 if is_bundle else 1, 'itemSubType': subtype or 0},
                       'itemName': '[Local simulation] ' + meta['name'],
                       'availabilityStatus': 'Available', 'acquisitionTime': purchase['created'],
                       'simulation': True}
            added.append(row)
            known.add(str(meta['id']))
        if added:
            result = copy.deepcopy(value)
            result[data_key] = added + result[data_key]
            print(f'[LOCAL INVENTORY] Added {len(added)} simulated item(s) to the local inventory response', flush=True)
            return result
        return value
