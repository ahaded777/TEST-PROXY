"""Use the same-origin try-on renderer; never save an avatar or a purchase.

Authentication stays in RAM, comes from the current client's normal avatar GET,
and is sent only to the fixed avatar/render endpoint. CDN reads are anonymous.
"""
import io
import json
import math
import re
import threading
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image
import avatar_model

ENDPOINT='https://avatar.roblox.com/v1/avatar/render'
_lock=threading.Lock()
_identity=None
_headers={}
_revision=0


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):return None


def observe_request(session,target,method,headers):
    global _identity,_headers,_revision
    if getattr(session,'host',None)!='avatar.roblox.com' or method!='GET':return False
    inventory=getattr(session,'inventory',None)
    if inventory is None:return False
    uid=inventory.data.get('activeUserId')
    wallet=getattr(session,'native_wallet',None)
    if type(uid) is not int or uid<=0 or wallet is None or wallet.wallet_user!=uid:return False
    if target.split('?',1)[0].rstrip('/') not in ('/v1/avatar',f'/v4/avatar/users/{uid}'):
        return False
    selected={k.lower():v for k,v in headers if k.lower() in ('cookie','authorization','user-agent','x-csrf-token')}
    if not any(k in selected for k in ('cookie','authorization')):return False
    with _lock:
        if _identity!=uid or _headers!=selected:_revision+=1
        _identity=uid;_headers=selected
    return True

def context_revision():
    with _lock:return _revision


def definition(model):
    model=avatar_model.canonical(model)
    assets=[]
    for asset in model.get('assets',[]):
        if type(asset.get('id')) is not int or asset['id']<=0:raise ValueError('Invalid preview asset')
        row={'id':asset['id']}
        if isinstance(asset.get('meta'),dict):row['meta']=asset['meta']
        assets.append(row)
    scales={k:float(v) for k,v in model.get('scales',{}).items()}
    if any(not math.isfinite(v) or v<0 or v>5 for v in scales.values()):raise ValueError('Invalid preview scale')
    rig=model.get('playerAvatarType','R15')
    if isinstance(rig,dict):rig=rig.get('playerAvatarType',rig.get('name','R15'))
    if rig not in ('R6','R15'):raise ValueError('Unsupported preview rig')
    return {'assets':assets,'scales':scales,'playerAvatarType':{'playerAvatarType':rig},
        'bodyColors':{k:'#'+v for k,v in avatar_model.rgb_colors(model).items()}}


def cdn_reference_url(value):
    if not isinstance(value,str):raise ValueError('Invalid preview resource')
    if value.startswith('https://'):
        parsed=urllib.parse.urlsplit(value)
        if ((parsed.hostname or '').endswith('.rbxcdn.com') and parsed.username is None
                and parsed.port in (None,443)):
            return value
        raise ValueError('Invalid preview CDN host')
    if not re.fullmatch(r'(?:[1-9][0-9]*DAY-)?(?:[A-Za-z]+-)?[a-fA-F0-9]{32,64}(?:-[A-Za-z]+)?',value):
        raise ValueError('Invalid preview resource')
    shard=31
    for character in value:shard^=ord(character)
    return f'https://t{shard%8}.rbxcdn.com/'+value


def render(model,path,uid):
    with _lock:
        if _identity!=uid:raise ValueError('Waiting for current authenticated avatar preview context')
        headers=dict(_headers)
    headers['Content-Type']='application/json'
    payload={'thumbnailConfig':{'thumbnailId':1,'size':'420x420','thumbnailType':'3d'},
        'avatarDefinition':definition(model)}
    opener=urllib.request.build_opener(NoRedirects())
    result=None
    for attempt in range(8):
        request=urllib.request.Request(ENDPOINT,data=json.dumps(payload).encode(),headers=headers,method='POST')
        try:
            with opener.open(request,timeout=10) as response:
                raw=response.read(262145)
                if len(raw)>262144:raise ValueError('Avatar preview response too large')
                result=json.loads(raw)
        except urllib.error.HTTPError as error:
            token=error.headers.get('x-csrf-token')
            if error.code==403 and token and 'X-CSRF-TOKEN' not in headers:
                headers['X-CSRF-TOKEN']=token
                continue
            try:
                details=json.loads(error.read(4096))
                notes='; '.join(str(e.get('message',''))[:140] for e in details.get('errors',[])[:2])
            except (ValueError,AttributeError):notes=''
            raise ValueError(f'Avatar preview rejected ({error.code}): {notes}') from None
        if result.get('state')=='Completed':break
        if result.get('state') not in ('Pending','InReview'):raise ValueError('Avatar preview is unavailable')
        time.sleep(1)
    else:raise ValueError('Avatar preview is still pending')
    def download(url):
        parsed=urllib.parse.urlsplit(url)
        if (parsed.scheme!='https' or not (parsed.hostname or '').endswith('.rbxcdn.com')
                or parsed.username is not None or parsed.port not in (None,443)):
            raise ValueError('Avatar preview did not return a Roblox CDN resource')
        # CDN reads never have account cookies, Authorization or CSRF headers.
        try:
            with opener.open(urllib.request.Request(url),timeout=15) as response:raw=response.read(32*1024*1024+1)
        except urllib.error.HTTPError as error:
            raise ValueError(f'Preview CDN {parsed.hostname} rejected {parsed.path.rsplit("/",1)[-1][:60]} ({error.code})') from None
        if len(raw)>32*1024*1024:raise ValueError('Avatar preview resource too large')
        if raw.startswith(b'\x1f\x8b'):
            import gzip
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:raw=stream.read(32*1024*1024+1)
        elif raw.startswith(b'\x28\xb5\x2f\xfd'):
            import zstandard
            raw=zstandard.ZstdDecompressor().decompress(raw,max_output_size=32*1024*1024)
        if len(raw)>32*1024*1024:raise ValueError('Avatar preview resource too large')
        return raw
    manifest=json.loads(download(result.get('imageUrl','')))
    path=Path(path);job=path.parent/'preview-models'/path.stem;job.mkdir(parents=True,exist_ok=True)
    (job/'manifest.json').write_text(json.dumps(manifest),encoding='utf8')
    (job/'model.obj').write_bytes(download(cdn_reference_url(manifest['obj'])))
    (job/'model.mtl').write_bytes(download(cdn_reference_url(manifest['mtl'])))
    textures=manifest.get('textures',[])
    if not isinstance(textures,list) or len(textures)>32:raise ValueError('Invalid preview texture list')
    mapping={};total=0
    for index,value in enumerate(textures):
        raw=download(cdn_reference_url(value));total+=len(raw)
        if total>96*1024*1024:raise ValueError('Avatar preview textures too large')
        filename=f'texture-{index}.png';(job/filename).write_bytes(raw)
        mapping[value]=filename
    (job/'textures.json').write_text(json.dumps(mapping),encoding='utf8')
    output=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--raster',str(job),str(path)],
        capture_output=True,text=True,timeout=120,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
    if output.returncode:
        notes=output.stderr.strip().splitlines()
        raise ValueError('Bust renderer failed: '+(notes[-1][:160] if notes else str(output.returncode)))
    return json.loads(output.stdout)


def render_isolated(model,path,uid):
    """Pass temporary auth only over stdin; keep all preview work off the relay."""
    with _lock:
        if _identity!=uid:raise ValueError('Waiting for current authenticated avatar preview context')
        context={'user':uid,'headers':dict(_headers),'model':model}
    output=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--preview',str(path)],
        input=json.dumps(context),capture_output=True,text=True,timeout=300,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
    if output.returncode:
        notes=output.stderr.strip().splitlines()
        raise ValueError('Avatar preview failed: '+(notes[-1][:160] if notes else str(output.returncode)))
    return json.loads(output.stdout)


def raster(job,path):
    """Render the baked try-on mesh facing the camera, including its clothing."""
    import local_headshots
    job=Path(job);mapping=json.loads((job/'textures.json').read_text())
    materials={};material=None
    for line in (job/'model.mtl').read_text().splitlines():
        fields=line.split()
        if not fields:continue
        if fields[0]=='newmtl':material=fields[1];materials[material]={'color':[1.,1.,1.]}
        elif material and fields[0]=='Kd':materials[material]['color']=[float(v) for v in fields[1:4]]
        elif material and fields[0]=='map_Kd':materials[material]['texture']=fields[-1]
    vertices=[];uvs=[];normals=[];groups={};material=None
    for line in (job/'model.obj').read_text().splitlines():
        fields=line.split()
        if not fields:continue
        tag=fields[0]
        if tag=='v':vertices.append([float(v) for v in fields[1:4]])
        elif tag=='vt':uvs.append([float(fields[1]),1-float(fields[2])])
        elif tag=='vn':normals.append([float(v) for v in fields[1:4]])
        elif tag=='usemtl':material=fields[1]
        elif tag=='f':
            face=[tuple(int(v) if v else 0 for v in field.split('/')) for field in fields[1:]]
            for n in range(1,len(face)-1):groups.setdefault(material,[]).extend((face[0],face[n],face[n+1]))
        if len(vertices)>1000000:raise ValueError('Preview mesh too large')
    v=np.asarray(vertices);t=np.asarray(uvs);n=np.asarray(normals);pieces=[]
    if not len(v) or not np.isfinite(v).all():raise ValueError('Invalid preview geometry')
    for name,corners in groups.items():
        if len(corners)>3000000:raise ValueError('Preview mesh too large')
        indices=np.array([c[0]-1 if c[0]>0 else len(v)+c[0] for c in corners])
        tex=np.array([c[1]-1 if len(c)>1 and c[1]>0 else len(t)+c[1] if len(c)>1 and c[1]<0 else 0 for c in corners])
        normal=np.array([c[2]-1 if len(c)>2 and c[2]>0 else len(n)+c[2] if len(c)>2 and c[2]<0 else 0 for c in corners])
        props=materials.get(name,{})
        target=props.get('texture');filename=mapping.get(target)
        if target and not filename:raise ValueError('Preview texture mapping unavailable: '+str(target)[:100])
        if filename:
            with Image.open(job/filename) as image:pixels=np.asarray(image.convert('RGBA'))
        else:pixels=np.full((1,1,4),255,dtype=np.uint8)
        piece=(v[indices],np.arange(len(indices)).reshape(-1,3),t[tex] if len(t) else np.zeros((len(indices),2)),
            pixels,np.asarray(props.get('color',[1,1,1]),dtype=float))
        if len(n):piece=piece+(n[normal],)
        pieces.append(piece)
    manifest=json.loads((job/'manifest.json').read_text());camera=manifest.get('camera',{}).get('position',{})
    front_positive=float(camera.get('z',-1))>float((v[:,2].min()+v[:,2].max())/2)
    stats=local_headshots.render_pieces(pieces,Path(path),framing='bust',front_positive=front_positive)
    return {**stats,'source':'Roblox try-on 3D model','framing':'front-head-shoulders-chest','yawDegrees':0,'pitchDegrees':0}


if __name__=='__main__' and len(sys.argv)==4 and sys.argv[1]=='--raster':
    print(json.dumps(raster(sys.argv[2],sys.argv[3])))
elif __name__=='__main__' and len(sys.argv)==3 and sys.argv[1]=='--preview':
    context=json.load(sys.stdin)
    _identity=context['user'];_headers=context['headers']
    print(json.dumps(render(context['model'],sys.argv[2],context['user'])))
