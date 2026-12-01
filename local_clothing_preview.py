"""Experimental local replacement of existing classic-clothing asset locations.

This changes shared image resources, not character instances. It cannot create
accessories, replace a rig, or distinguish two characters using the same image.
Only locations returned by normal authorized asset reads may be substituted.
"""
import json
import re
from pathlib import Path
from urllib.parse import parse_qs,urlsplit

from mitmproxy.net import encoding
from read_avatar_model import read_model
from atomic_game_plan import publish

SLOTS={11:('Shirt','ShirtTemplate'),12:('Pants','PantsTemplate')}
HOSTS={'assetdelivery.roblox.com','assetgame.roblox.com'}


def asset_id(value):
    if isinstance(value,int) and not isinstance(value,bool):return value if value>0 else None
    if not isinstance(value,str):return None
    if re.fullmatch(r'[0-9]{1,20}',value):return int(value) or None
    match=re.fullmatch(r'rbxassetid://([0-9]{1,20})',value)
    if match:return int(match[1]) or None
    parts=urlsplit(value)
    if parts.scheme and (parts.scheme not in ('https','http') or parts.hostname not in
                        ('www.roblox.com','assetdelivery.roblox.com','assetgame.roblox.com')):return None
    query=parse_qs(parts.query)
    values=query.get('id',[])+query.get('assetId',[])
    if len(values)==1 and re.fullmatch(r'[0-9]{1,20}',values[0]):return int(values[0]) or None
    return None


def normal_location(value):
    if not isinstance(value,str):return False
    try:
        parsed=urlsplit(value)
        return (parsed.scheme=='https' and bool(parsed.hostname and parsed.hostname.endswith('.rbxcdn.com'))
                and parsed.port in (None,443) and not parsed.username and not parsed.password)
    except ValueError:return False


class ClothingPreview:
    def __init__(self,root,locations):
        self.root=Path(root)
        self.locations=locations
        self.rewrites=0

    def mapping(self):
        state=json.loads((self.root/'local-inventory.json').read_text())
        uid=str(state.get('activeUserId'))
        baseline=state.get('avatarBaselines',{}).get(uid,{}).get('avatarModel',{})
        selected=state.get('localAvatars',{}).get(uid,{})
        result={}
        for kind,(class_name,prop) in SLOTS.items():
            images=[]
            for model in (baseline,selected):
                assets=[a for a in model.get('assets',[]) if a.get('assetType',{}).get('id')==kind]
                if len(assets)!=1:break
                path=self.root/f'avatar-models/{int(assets[0]["id"])}.rbxm'
                if not path.exists():break
                rows=[r for r in read_model(path) if r['class']==class_name]
                if len(rows)!=1:break
                props=rows[0]['properties']
                identifier=asset_id(props.get(prop,props.get(prop+'Content')))
                if not identifier:break
                images.append(identifier)
            if len(images)==2 and images[0]!=images[1]:
                if images[0] in result and result[images[0]]!=images[1]:
                    raise ValueError('A shared clothing image maps to conflicting selections')
                result[images[0]]=images[1]
        return result

    def interested(self,host,target):
        if host not in HOSTS:return False
        parts=urlsplit(target)
        if parts.path.rstrip('/') in ('/v1/assets/batch','/v2/assets/batch','/v3/assets/batch'):return True
        try:return asset_id(target) in self.mapping()
        except (OSError,ValueError,KeyError,TypeError):return False

    def rewrite(self,host,target,status,headers,body):
        """Return changed headers/body, or None; never perform network writes."""
        if host not in HOSTS:return None
        try:
            mapping=self.mapping()
            ready={source:self.locations.get(destination) for source,destination in mapping.items()
                   if normal_location(self.locations.get(destination))}
            fields={k.lower():v for k,v in headers}
            changed=[]
            if int(status) in (301,302,303,307,308):
                source=asset_id(target)
                if source not in ready or not normal_location(fields.get('location')):return None
                headers=[(k,ready[source] if k.lower()=='location' else v) for k,v in headers]
                if not any(k.lower()=='location' for k,v in headers):return None
                changed.append(source)
            elif int(status)==200 and len(body)<=2*1024*1024:
                if urlsplit(target).path.rstrip('/') not in ('/v1/assets/batch','/v2/assets/batch','/v3/assets/batch'):return None
                plain=encoding.decode(body,fields.get('content-encoding','identity'))
                if len(plain)>4*1024*1024:return None
                value=json.loads(plain)
                entries=value if isinstance(value,list) else value.get('assets',value.get('results',[]))
                if not isinstance(entries,list):return None
                for entry in entries:
                    if not isinstance(entry,dict):continue
                    source=asset_id(entry.get('assetId'))
                    if source not in ready:continue
                    # Keep IDs/request correlation and permission metadata from
                    # the actual response. Only the image location changes.
                    if normal_location(entry.get('location')):
                        entry['location']=ready[source];changed.append(source)
                    elif isinstance(entry.get('locations'),list):
                        locations=entry['locations']
                        if locations and all(isinstance(x,dict) and normal_location(x.get('location')) for x in locations):
                            for location in locations:location['location']=ready[source]
                            changed.append(source)
                if not changed:return None
                body=json.dumps(value,separators=(',',':')).encode()
                headers=[(k,v) for k,v in headers if k.lower()!='content-encoding']
            else:return None
            headers=[(k,v) for k,v in headers if k.lower() not in
                ('content-length','etag','content-md5','digest','cache-control','expires','last-modified')]
            headers.extend([('content-length',str(len(body))),('cache-control','no-store')])
            self.rewrites+=len(changed)
            publish(self.root/'local-clothing-preview-status.json',{
                'phase':'asset_location_rewritten','resource_rewrites':self.rewrites,
                'mapped_images':len(mapping),'ready_images':len(ready),
                'visible_appearance_verified':False,'character_instances_modified':False,
                'shared_resource_scope':True})
            print(f'[LOCAL CLOTHING PREVIEW] Rewrote {len(changed)} image location(s); rendering unverified',flush=True)
            return headers,body
        except (OSError,ValueError,KeyError,TypeError,AttributeError):return None
