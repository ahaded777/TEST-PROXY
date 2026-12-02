"""Save selected avatar models from genuine, authorized asset responses."""
import hashlib
import json
import re
import threading
import urllib.parse
import urllib.request
import urllib.error
import importlib
import sys
import time
import os
import struct
import tempfile
from pathlib import Path

TARGETS={70628516537542,108400620530298}
from xmodz_paths import diagnostics_root
ROOT=diagnostics_root()/'avatar-models'
SEEN=set()
ALIASES={}
LOADED_MTIME=Path(__file__).stat().st_mtime_ns
PROBED=set()
LAST_SESSION=None
LAST_HEADERS=None
WATCH_STARTED=False
CURRENT_TARGETS=set()
RENDER_TARGETS=set()
RETRY_AFTER={}
AUTH_CONTEXT=None
RESOLVED_LOCATIONS={}
NEED_RESOURCE_LOCATIONS=False
PORTRAIT_ONLY=False
_TARGET_SIGNATURE=None
_TARGET_REFRESH_LOCK=threading.Lock()
_RESOURCE_WRITE_LOCK=threading.Lock()


class SameOriginOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None


def store_resource(path,data):
    """Keep the best captured image and publish complete cache files atomically."""
    with _RESOURCE_WRITE_LOCK:
        return _store_resource(path,data)


def _store_resource(path,data):
    from PIL import Image
    def quality(source):
        if isinstance(source,bytes):
            header=source[:64]
        else:
            with source.open('rb') as stream:header=stream.read(64)
        if header.startswith(b'\x89PNG') and len(header)>=24:
            width,height=struct.unpack_from('>II',header,16);return width*height,3
        if header.startswith(b'\xabKTX 20\xbb') and len(header)>=28:
            width,height=struct.unpack_from('<II',header,20);return width*height,1
        if header.startswith(b'\xff\xd8'):
            import io
            with Image.open(io.BytesIO(source) if isinstance(source,bytes) else source) as image:
                return image.width*image.height,2
        return None
    path=Path(path);incoming=quality(data)
    try:existing=quality(path)
    except (OSError,ValueError):existing=None
    if existing and incoming and existing>=incoming:return False
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix=path.name+'.',delete=False) as stream:
            temporary=Path(stream.name);stream.write(data)
        os.replace(temporary,path)
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)
    return True


def capture_request(session,path,headers):
    """Read models using the app's existing auth, confined to the same origin.

    Headers stay in memory. Redirect/CDN downloads use a separate unauthenticated
    request, so account credentials are never forwarded to another hostname.
    """
    global LAST_SESSION,LAST_HEADERS,WATCH_STARTED,AUTH_CONTEXT
    if not getattr(session,'capture_avatar_assets',False): return
    if PORTRAIT_ONLY:
        import local_headshots
        if local_headshots.ready():return
    if session.host!='assetdelivery.roblox.com': return
    ROOT.mkdir(exist_ok=True,parents=True)
    (ROOT/'request-header-names.json').write_text(json.dumps(sorted({k.lower() for k,v in headers})))
    refresh_targets()
    allowed={'authorization','cookie','user-agent','accept','roblox-assetformat'}
    selected={k:v for k,v in headers if k.lower() in allowed}
    if not any(k.lower() in ('authorization','cookie') for k in selected): return
    # Failed reads on one account must not permanently suppress the same model
    # after the app supplies a new authenticated session. Credentials stay in RAM.
    context=hashlib.sha256(repr(sorted((k.lower(),v) for k,v in selected.items()
                                     if k.lower() in ('authorization','cookie'))).encode()).digest()
    if context!=AUTH_CONTEXT:
        AUTH_CONTEXT=context;RETRY_AFTER.clear()
        RESOLVED_LOCATIONS.clear()
    LAST_SESSION=session
    LAST_HEADERS=list(selected.items())
    if not WATCH_STARTED:
        WATCH_STARTED=True
        def monitor_selection():
            while True:
                time.sleep(2)
                if LAST_SESSION and LAST_HEADERS:
                    capture_request(LAST_SESSION,'',LAST_HEADERS)
        threading.Thread(target=monitor_selection,daemon=True).start()
    pending=[asset for asset in CURRENT_TARGETS if asset not in PROBED
             and time.monotonic()>=RETRY_AFTER.get(asset,0) and not (ROOT/f'{asset}.rbxm').exists()]
    if not pending: return
    pending=sorted(pending,key=lambda asset:asset not in (70628516537542,108400620530298))[:24]
    PROBED.update(pending)
    def fetch_pending():
        opener=urllib.request.build_opener(SameOriginOnly())
        for asset in pending:
            route=f'/v1/asset/?id={asset}'
            request=urllib.request.Request('https://assetdelivery.roblox.com'+route,headers=selected)
            try:
                response=opener.open(request,timeout=12)
            except urllib.error.HTTPError as error:
                response=error
            except Exception as error:
                print(f'[AVATAR MODEL] Request for {asset}: {type(error).__name__}',flush=True)
                PROBED.discard(asset);RETRY_AFTER[asset]=time.monotonic()+15
                continue
            with response:
                data=response.read(32*1024*1024+1)
                capture(session,route,response.code,list(response.headers.items()),data)
                if response.code in (401,403):
                    print(f'[AVATAR MODEL] Normal asset request rejected ({response.code})',flush=True)
                PROBED.discard(asset);RETRY_AFTER[asset]=time.monotonic()+15
        for asset in pending:
            PROBED.discard(asset)
    def fetch():
        try:fetch_pending()
        except Exception as error:
            missing=getattr(error,'filename',None)
            print(f'[AVATAR MODEL] Model fetch deferred: {type(error).__name__}; file={missing}',flush=True)
        finally:
            for asset in pending:
                PROBED.discard(asset)
                RETRY_AFTER.setdefault(asset,time.monotonic()+15)
    threading.Thread(target=fetch,daemon=True).start()


def refresh_targets():
    """Reparse models only when the selection or cached rendering inputs change."""
    global _TARGET_SIGNATURE
    with _TARGET_REFRESH_LOCK:
        try:
            def stamp(path):
                info=path.stat()
                return info.st_mtime_ns,info.st_size
            state=ROOT.parent/'local-inventory.json'
            resources=ROOT.parent/'headshot-render/resources'
            signature=(str(ROOT.resolve()),stamp(state),
                tuple(sorted((p.name,stamp(p)) for p in ROOT.glob('*.rbxm'))),
                stamp(resources) if resources.exists() else None,
                NEED_RESOURCE_LOCATIONS,PORTRAIT_ONLY,frozenset(RESOLVED_LOCATIONS))
        except OSError:
            return
        if signature==_TARGET_SIGNATURE:return
        if _refresh_targets():_TARGET_SIGNATURE=signature


def _refresh_targets():
    global CURRENT_TARGETS,RENDER_TARGETS
    try:
        state=json.loads((ROOT.parent/'local-inventory.json').read_text())
        avatar=state['localAvatars'][str(state['activeUserId'])]
        portrait_kinds=(17,79,8,41,42,43,57,58)
        CURRENT_TARGETS={int(item['id']) for item in avatar['assets']
                        if (item.get('assetType',{}).get('id') in portrait_kinds if PORTRAIT_ONLY else
                            item.get('assetType',{}).get('id') not in (48,49,50,51,52,53,54,55,61,78))}
        if PORTRAIT_ONLY and any(a.get('assetType',{}).get('id')==43 for a in avatar['assets']):
            # Only the torso model's joint metadata is needed; no body textures.
            CURRENT_TARGETS.update(int(a['id']) for a in avatar['assets'] if a.get('assetType',{}).get('id')==27)
        # Compare the active account's real and selected clothing/hair models.
        # These reads use the same normal authorization as selected models.
        baseline=state.get('avatarBaselines',{}).get(str(state['activeUserId']),{}).get('avatarModel',{})
        if not PORTRAIT_ONLY:
            CURRENT_TARGETS.update(int(item['id']) for item in baseline.get('assets',[])
                                  if item.get('assetType',{}).get('id') in (11,12,41))
        TARGETS.update(CURRENT_TARGETS)
        # Read dependencies of selected head/accessory and clothing models. These
        # are rendering inputs, not new account or entitlement requests.
        render=set()
        from read_avatar_model import read_model
        for item in avatar['assets']:
            if item.get('assetType',{}).get('id') not in (portrait_kinds if PORTRAIT_ONLY else portrait_kinds+(11,12)):continue
            model=ROOT/f'{item["id"]}.rbxm'
            if not model.exists():continue
            try:instances=read_model(model)
            except (ValueError,EOFError,KeyError,IndexError):continue
            for instance in instances:
                for key,value in instance['properties'].items():
                    if key not in ('MeshId','MeshContent','TextureID','TextureId','TextureContent','ColorMap','ColorMapContent',
                                   'ShirtTemplate','ShirtTemplateContent','PantsTemplate','PantsTemplateContent'):continue
                    if not isinstance(value,str):continue
                    match=re.search(r'(?:rbxassetid://|[?&]id=)(\d+)',value)
                    if match:render.add(int(match[1]))
        RENDER_TARGETS=render
        TARGETS.update(render)
        render_root=ROOT.parent/'headshot-render/resources'
        CURRENT_TARGETS.update(asset for asset in render if not (render_root/f'{asset}.bin').exists()
                               or NEED_RESOURCE_LOCATIONS and asset not in RESOLVED_LOCATIONS)
        for item in avatar['assets']:
            if item.get('currentVersionId'):
                ALIASES[int(item['currentVersionId'])]=int(item['id'])
        return True
    except (OSError,ValueError,KeyError,TypeError):
        return False


def target_id(host,path):
    if host not in ('assetdelivery.roblox.com','assetgame.roblox.com'):
        return None
    parsed=urllib.parse.urlsplit(path)
    query=urllib.parse.parse_qs(parsed.query)
    values=[value for field in ('id','assetId','assetVersionId') for value in query.get(field,[])]
    values+=re.findall(r'/(?:assetid|assetversionid)/(\d+)(?:/|$)',parsed.path,re.IGNORECASE)
    for value in values:
        if not value.isascii() or not value.isdigit() or len(value)>20:continue
        if int(value) in TARGETS: return int(value)
        if int(value) in ALIASES: return ALIASES[int(value)]
    return None


def capture(session,path,status,headers,body,request_body=b''):
    if not getattr(session,'capture_avatar_assets',False): return
    if PORTRAIT_ONLY:
        import local_headshots
        if local_headshots.ready():return
    if Path(__file__).stat().st_mtime_ns!=LOADED_MTIME:
        live={name:globals()[name] for name in ('LAST_SESSION','LAST_HEADERS','WATCH_STARTED','AUTH_CONTEXT',
                                                'RESOLVED_LOCATIONS','NEED_RESOURCE_LOCATIONS','PORTRAIT_ONLY')}
        module=importlib.reload(sys.modules[__name__])
        for name,value in live.items():setattr(module,name,value)
        return module.capture(session,path,status,headers,body,request_body)
    refresh_targets()
    asset=target_id(session.host,path)
    if asset is None and not request_body: return
    headers={str(k).lower():str(v) for k,v in headers}
    if len(body)>32*1024*1024: return
    ROOT.mkdir(exist_ok=True,parents=True)
    (ROOT/'capture-stage.json').write_text(json.dumps({'host':session.host,'path':path.split('?')[0],
        'asset_id':asset,'render_resource':asset in RENDER_TARGETS,
        'header_names':sorted(headers),'has_location':bool(headers.get('location')),
        'status':str(status),'response_bytes':len(body),'request_bytes':len(request_body)},indent=2))
    from mitmproxy.net import encoding
    try:
        plain=encoding.decode(body,headers.get('content-encoding','identity'))
    except Exception:
        return
    if asset is None and request_body:
        (ROOT/'batch-format.json').write_text(json.dumps({'content_type':headers.get('content-type'),
            'response_prefix':plain[:4].hex(),'request_prefix':request_body[:4].hex(),
            'response_bytes':len(plain),'request_bytes':len(request_body)},indent=2))
    if asset is None:
        try:
            if request_body.startswith(b'\x1f\x8b'):
                import gzip
                request_body=gzip.decompress(request_body)
            elif request_body.startswith(b'\x28\xb5\x2f\xfd'):
                import zstandard
                request_body=zstandard.ZstdDecompressor().decompress(request_body,max_output_size=32*1024*1024)
            request=json.loads(request_body)
            response=json.loads(plain)
            requested={}
            def walk(value):
                if isinstance(value,list):
                    for item in value: walk(item)
                elif isinstance(value,dict):
                    for field in ('assetId','assetVersionId','id'):
                        item_id=value.get(field)
                        if str(item_id).isdigit():
                            selected=int(item_id) if int(item_id) in TARGETS else ALIASES.get(int(item_id))
                            if selected:
                                requested[str(value.get('requestId',item_id))]=selected
                    for nested in value.values():
                        if isinstance(nested,(dict,list)): walk(nested)
            walk(request)
            entries=response if isinstance(response,list) else response.get('assets',response.get('results',response.get('data',[])))
            if isinstance(entries,dict):entries=list(entries.values())
            request_entries=request if isinstance(request,list) else request.get('assets',[request])
            (ROOT/'batch-shape.json').write_text(json.dumps({'request_fields':sorted({key for entry in request_entries if isinstance(entry,dict) for key in entry}),
                'response_fields':sorted({key for entry in entries if isinstance(entry,dict) for key in entry}),
                'response_root_fields':sorted(response) if isinstance(response,dict) else [],
                'matched_asset_ids':sorted(set(requested.values()))},indent=2))
            for entry in entries:
                if not isinstance(entry,dict):continue
                selected=requested.get(str(entry.get('requestId')))
                if selected is None:
                    for field in ('assetId','assetVersionId','id'):
                        identifier=entry.get(field)
                        if str(identifier).isdigit():
                            identifier=int(identifier)
                            selected=identifier if identifier in TARGETS else ALIASES.get(identifier)
                            if selected:break
                if selected:
                    capture(session,f'/v1/asset?id={selected}',status,
                            [('content-type','application/json')],json.dumps(entry).encode())
        except (ValueError,AttributeError,TypeError):
            pass
        return
    if status in (200,'200'):
        if asset in RENDER_TARGETS and plain.startswith((b'version ',b'\x89PNG\r\n\x1a\n',b'\xff\xd8\xff',b'\xabKTX 20\xbb')):
            destination=ROOT.parent/'headshot-render/resources'
            destination.mkdir(parents=True,exist_ok=True)
            if store_resource(destination/f'{asset}.bin',plain):
                print(f'[LOCAL HEADSHOT INPUT] Saved selected rendering resource {asset}',flush=True)
            return
        if plain.startswith(b'<roblox'):
            (ROOT/f'{asset}.rbxm').write_bytes(plain)
            print(f'[AVATAR MODEL] Saved model for {asset}',flush=True)
            return
        try:
            metadata=json.loads(plain)
            locations=metadata.get('locations',[])
            location=metadata.get('location') or (locations[0].get('location') if locations else None)
        except (ValueError,AttributeError,IndexError):
            location=None
    else:
        location=headers.get('location') if str(status) in ('301','302','303','307','308') else None
    if not isinstance(location,str) or not location:return
    parsed=urllib.parse.urlsplit(location)
    if asset in RENDER_TARGETS:
        (ROOT.parent/'headshot-render').mkdir(parents=True,exist_ok=True)
        (ROOT.parent/'headshot-render/last-resource-route.json').write_text(json.dumps({
            'asset_id':asset,'status':str(status),'scheme':parsed.scheme,'hostname':parsed.hostname,
            'accepted_cdn':parsed.scheme=='https' and (parsed.hostname or '').endswith('.rbxcdn.com')},indent=2))
    if parsed.scheme!='https' or not (parsed.hostname or '').endswith('.rbxcdn.com'): return
    RESOLVED_LOCATIONS[asset]=location
    if asset in SEEN:return
    SEEN.add(asset)
    def download():
        try:
            with urllib.request.urlopen(location,timeout=15) as response:
                data=response.read(32*1024*1024+1)
            # urllib does not transparently decompress CDN gzip bodies.
            if data.startswith(b'\x1f\x8b'):
                import gzip,io
                with gzip.GzipFile(fileobj=io.BytesIO(data)) as compressed:
                    data=compressed.read(32*1024*1024+1)
            elif data.startswith(b'\x28\xb5\x2f\xfd'):
                import zstandard
                data=zstandard.ZstdDecompressor().decompress(data,max_output_size=32*1024*1024)
            if 32<len(data)<=32*1024*1024 and asset in RENDER_TARGETS and not data.lstrip().startswith((b'{',b'<')):
                destination=ROOT.parent/'headshot-render/resources'
                destination.mkdir(parents=True,exist_ok=True)
                if not store_resource(destination/f'{asset}.bin',data):return
                (destination/f'{asset}-format.json').write_text(json.dumps({'asset_id':asset,
                    'bytes':len(data),'prefix_hex':data[:16].hex()},indent=2))
                print(f'[LOCAL HEADSHOT INPUT] Saved selected rendering resource {asset}',flush=True)
            elif len(data)<=32*1024*1024 and data.startswith(b'<roblox'):
                (ROOT/f'{asset}.rbxm').write_bytes(data)
                (ROOT/f'{asset}-info.json').write_text(json.dumps({'asset_id':asset,'bytes':len(data),
                    'sha256':hashlib.sha256(data).hexdigest()},indent=2))
                print(f'[AVATAR MODEL] Saved model for {asset}',flush=True)
            else:
                SEEN.discard(asset)
        except Exception as error:
            SEEN.discard(asset)
            print(f'[AVATAR MODEL] Capture for {asset}: {type(error).__name__}',flush=True)
    threading.Thread(target=download,daemon=True).start()
