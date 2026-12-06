"""Account-scoped local outfit snapshots for the existing response simulator."""
import copy
import re
import json
import avatar_model
import body_assets
from datetime import datetime,timezone
from urllib.parse import parse_qs
from proxy_urls import split_target as urlsplit

BASE_ID=900000000000000


def route(host,target):
    return host=='avatar.roblox.com' and bool(re.fullmatch(
        r'/+v[1-4]/(?:outfits(?:/(?:create|\d+(?:/(?:details|wear|update|delete|rename))?))?|avatar/outfits|users/\d+/outfits)/?',urlsplit(target).path))


def entries(inventory):
    with inventory._lock:
        inventory._sync_state()
    uid=inventory.data.get('activeUserId')
    return inventory.data.get('localOutfits',{}).get(str(uid),{}) if uid else {}


def intercepted(inventory,host,method,target):
    if not route(host,target):return False
    with inventory._lock:
        inventory._sync_state()
    path=urlsplit(target).path.rstrip('/')
    if method=='POST' and path.endswith('/outfits/create'):return True
    match=re.search(r'/outfits/(\d+)(?:/|$)',path)
    # Block local synthetic IDs even when signed into another account.
    return bool(match and any(match[1] in rows for rows in inventory.data.get('localOutfits',{}).values()))


def details(row,version):
    model=avatar_model.canonical(row['avatarModel'])
    colors={k+'3' if k.endswith('Color') else k:v for k,v in model.get('bodyColors',{}).items()}
    result={**model,'id':row['id'],'outfitId':row['id'],'name':row['name'],
        'isEditable':True,'outfitType':row.get('outfitType','Avatar'),
        'bodyColor3s':colors,'scale':copy.deepcopy(model.get('scales',{})),
        'avatarConfigurations':copy.deepcopy(row.get('avatarConfigurations',{}))}
    for asset in result.get('assets',[]):asset.setdefault('availabilityStatus','Available')
    if version==4:
        result['outfitModel']=copy.deepcopy(result)
        result['outfitConfigurations']=copy.deepcopy(row.get('avatarConfigurations',{}))
        result['avatarModel']=model
    return result


def handle(inventory,method,target,fields):
    uid=inventory.data.get('activeUserId')
    if not uid:raise ValueError('Local outfits require an authenticated account')
    path=urlsplit(target).path.rstrip('/')
    rows=inventory.data.setdefault('localOutfits',{}).setdefault(str(uid),{})
    match=re.search(r'/outfits/(\d+)(?:/|$)',path)
    identifier=match[1] if match else None
    if method=='POST' and path.endswith('/outfits/create'):
        # Retain only the local outfit payload, never request headers/credentials.
        (inventory.path.parent/'outfit-create-payload.json').write_text(json.dumps(fields,indent=2),encoding='utf8')
        for key in ('outfit','outfitDetails','outfitDefinition'):
            if isinstance(fields.get(key),dict):fields=fields[key];break
        if isinstance(fields.get('updateOutfitModel'),dict):fields=fields['updateOutfitModel']
        name=fields.get('name',fields.get('outfitName','Local outfit'))
        if not isinstance(name,str) or not name.strip() or len(name)>100:raise ValueError('Invalid local outfit name')
        snapshot=copy.deepcopy(inventory.data.get('localAvatars',{}).get(str(uid)))
        if not snapshot:raise ValueError('Equip an outfit before saving it locally')
        snapshot=avatar_model.canonical(snapshot)
        body_assets.validate_selection(snapshot)
        sequence=max(inventory.data.get('nextLocalOutfitId',BASE_ID),BASE_ID)+1
        inventory.data['nextLocalOutfitId']=sequence
        rows[str(sequence)]={'id':sequence,'name':name.strip(),'outfitType':fields.get('outfitType','Avatar'),
            'created':datetime.now(timezone.utc).isoformat(),
            'avatarModel':snapshot,'avatarConfigurations':copy.deepcopy(
                inventory.data.get('localAvatarConfigurations',{}).get(str(uid),{}))}
        inventory.save()
        print('[LOCAL OUTFIT] Saved outfit snapshot; create request NOT forwarded',flush=True)
        return {'id':sequence,'outfitId':sequence,'success':True}
    row=rows.get(identifier)
    if row is None:raise ValueError('Local outfit is not available to this account')
    if method=='GET':return details(row,int(re.search(r'/v(\d+)',path)[1]))
    if method=='DELETE' or path.endswith('/delete'):
        del rows[identifier]
    elif path.endswith('/wear'):
        snapshot=avatar_model.canonical(row['avatarModel'])
        body_assets.validate_selection(snapshot)
        inventory.data.setdefault('localAvatars',{})[str(uid)]=snapshot
        inventory.data.setdefault('localAvatarConfigurations',{})[str(uid)]=copy.deepcopy(row['avatarConfigurations'])
        backups=inventory.data.get('localR15SwitchBackups')
        if isinstance(backups,dict):
            backups.pop(str(uid),None)
            if not backups:inventory.data.pop('localR15SwitchBackups',None)
    elif path.endswith(('/update','/rename')) or method=='PATCH':
        changes={}
        if 'name' in fields:
            if not isinstance(fields['name'],str) or not fields['name'].strip() or len(fields['name'])>100:raise ValueError('Invalid local outfit name')
            changes['name']=fields['name'].strip()
        if not path.endswith('/rename'):
            snapshot=avatar_model.canonical(inventory.data.get('localAvatars',{}).get(str(uid),row['avatarModel']))
            body_assets.validate_selection(snapshot)
            changes['avatarModel']=snapshot
            changes['avatarConfigurations']=copy.deepcopy(inventory.data.get('localAvatarConfigurations',{}).get(str(uid),{}))
        row.update(changes)
    else:raise ValueError('Unsupported local outfit action')
    inventory.save()
    return {'success':True,'id':row['id'],'outfitId':row['id']}


def merge(inventory,host,target,value):
    if host=='thumbnails.roblox.com' and isinstance(value,dict) and isinstance(value.get('data'),list):
        rows=entries(inventory)
        cache=inventory.path.parent/'outfit-source-thumbnails.json'
        try:images=json.loads(cache.read_text()).get('data',[])
        except (OSError,ValueError):return value
        images={str(row.get('targetId')):row for row in images if row.get('state')=='Completed'}
        result=copy.deepcopy(value);changed=False
        for thumb in result['data']:
            outfit=rows.get(str(thumb.get('targetId')))
            if not outfit:continue
            source=images.get(str(outfit.get('sourceOutfitId')))
            if not source:continue
            url=source.get('imageUrl','');parsed=urlsplit(url)
            if parsed.scheme!='https' or not (parsed.hostname or '').endswith('.rbxcdn.com'):continue
            thumb.update(state='Completed',imageUrl=url,errorCode=0,errorMessage='',version=source.get('version'))
            changed=True
        return result if changed else value
    if host=='avatar.roblox.com' and urlsplit(target).path.rstrip('/')=='/v1/avatar-inventory' and isinstance(value,dict):
        query=parse_qs(urlsplit(target).query)
        if query.get('pageToken',[''])[0] or not isinstance(value.get('avatarInventoryItems'),list):return value
        categories=[]
        for key,values in query.items():
            if re.fullmatch(r'itemCategories\[\d+\]\.itemType',key):
                index=key.split(']')[0]+']'
                categories.append((values[0].lower(),query.get(index+'.itemSubType',['0'])[0]))
        if categories and not any(kind=='outfit' and sub in ('0','3','Avatar','avatar') for kind,sub in categories):return value
        current=entries(inventory)
        requested_user=query.get('userId',query.get('userid',[]))
        if requested_user and requested_user!=[str(inventory.data.get('activeUserId'))]:return value
        rows=[]
        for row in reversed(list(current.values())):
            if row.get('outfitType','Avatar')!='Avatar':continue
            snapshot=details(row,3)
            rows.append({'itemId':row['id'],'itemCategory':{'itemType':2,'itemSubType':3},
                'itemName':row['name'],'availabilityStatus':'Available',
                'acquisitionTime':row.get('created',datetime.now(timezone.utc).isoformat()),
                'outfitDetail':{'playerAvatarType':snapshot.get('playerAvatarType','R15'),
                    'scales':copy.deepcopy(snapshot.get('scales',{})),
                    'bodyColor3s':snapshot['bodyColor3s'],
                    'assets':copy.deepcopy(snapshot.get('assets',[]))}})
        if not rows:return value
        known={str(r.get('itemId')) for r in value['avatarInventoryItems']}
        result=copy.deepcopy(value)
        result['avatarInventoryItems']=[r for r in rows if str(r['itemId']) not in known]+result['avatarInventoryItems']
        return result
    if not route(host,target) or not isinstance(value,dict):return value
    path=urlsplit(target).path.rstrip('/')
    if not path.endswith('/outfits'):return value
    query=parse_qs(urlsplit(target).query)
    if query.get('cursor',[''])[0] or query.get('paginationToken',[''])[0] or query.get('pageToken',[''])[0]:return value
    current=entries(inventory)
    owner=re.search(r'/users/(\d+)/outfits',path)
    if owner and int(owner[1])!=inventory.data.get('activeUserId'):return value
    key=next((key for key in ('data','outfits') if isinstance(value.get(key),list)),None)
    if key is None:return value
    kinds=query.get('outfitType',query.get('outfitTypes',[]))
    if query.get('isEditable')==['false']:return value
    rows=[details(row,3) for row in reversed(list(current.values()))
          if not kinds or row.get('outfitType','Avatar') in kinds]
    if not rows:return value
    known={str(row.get('id',row.get('outfitId'))) for row in value[key] if isinstance(row,dict)}
    result=copy.deepcopy(value)
    result[key]=[row for row in rows if str(row['id']) not in known]+result[key]
    return result


def save_purchased_look(inventory,look):
    uid=inventory.data.get('activeUserId')
    if not uid or not isinstance(look,dict) or not look.get('lookId'):return
    rows=inventory.data.setdefault('localOutfits',{}).setdefault(str(uid),{})
    if any(str(r.get('sourceLookId'))==str(look['lookId']) for r in rows.values()):return
    assets=[]
    for item in look.get('items',[]):
        candidates=item.get('assetsInBundle',[]) if item.get('itemType')=='Bundle' else [item]
        for asset in candidates:
            if not isinstance(asset,dict) or not asset.get('id') or asset.get('isIncluded') is False:continue
            kind=asset.get('assetType') or asset.get('assetTypeId')
            if isinstance(kind,dict):kind=kind.get('id')
            if not kind:continue
            entry={'id':asset['id'],'assetType':{'id':int(kind)},'availabilityStatus':'Available'}
            if asset.get('meta'):entry['meta']=copy.deepcopy(asset['meta'])
            assets.append(entry)
    if not assets:return
    properties=look.get('avatarProperties',{})
    model={'assets':assets,'scales':copy.deepcopy(properties.get('scale',{})),
        'bodyColors':{k[:-1] if k.endswith('Color3') else k:v for k,v in properties.get('bodyColor3s',{}).items()},
        'playerAvatarType':properties.get('playerAvatarType','R15')}
    model=avatar_model.canonical(model)
    body_assets.validate_selection(model)
    identifier=max(inventory.data.get('nextLocalOutfitId',BASE_ID),BASE_ID)+1
    inventory.data['nextLocalOutfitId']=identifier
    rows[str(identifier)]={'id':identifier,'name':look.get('name') or 'Purchased Look',
        'created':datetime.now(timezone.utc).isoformat(),
        'outfitType':'Avatar','sourceLookId':str(look['lookId']),
        'avatarModel':model,'avatarConfigurations':{},'sourceOutfitId':look.get('outfitId')}
    inventory.save()
    print('[LOCAL OUTFIT] Added purchased Look to saved outfits',flush=True)
