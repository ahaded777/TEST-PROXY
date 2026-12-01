"""Local neutral head portraits from normally captured Roblox mesh/texture assets."""
import hashlib
import json
import re
import struct
import threading
from pathlib import Path
from urllib.parse import parse_qs
from proxy_urls import split_target as urlsplit
import numpy as np
from PIL import Image
from read_avatar_model import read_model
import avatar_model
from xmodz_paths import diagnostics_root

ROOT=diagnostics_root()
KINDS={17,79,8,41,42,43,57,58}
RENDERER_VERSION=4
_wake=threading.Event()
_worker_lock=threading.Lock()
_worker=None

def selection_changed():
    """Wake the portrait renderer after a persisted avatar change."""
    _wake.set()

def enabled():
    try:return json.loads((ROOT/'local-headshots.json').read_text()).get('enabled') is True
    except (OSError,ValueError):return False

def image_route(host,target):
    return host=='thumbnails.roblox.com' and bool(re.fullmatch(r'/xmodz-local-headshots/\d+/[0-9a-f]{64}\.png',urlsplit(target).path))

def image_payload(inventory,host,target):
    if not enabled() or not image_route(host,target):return None
    _,_,uid,name=urlsplit(target).path.split('/')
    if uid!=str(inventory.data.get('activeUserId')):return None
    model=inventory.data.get('localAvatars',{}).get(uid)
    if not model:return None
    # The app can keep its previous thumbnail URL after an equipment change.
    # Resolve that URL to the current selection, never to an obsolete portrait.
    path=ROOT/f'headshot-render/portraits/{uid}-{fingerprint(model)}.png'
    try:return path.read_bytes()
    except OSError:return None

def merge(inventory,host,target,value):
    if not enabled() or host!='thumbnails.roblox.com' or not isinstance(value,dict) or not isinstance(value.get('data'),list):return value
    uid=inventory.data.get('activeUserId');model=inventory.data.get('localAvatars',{}).get(str(uid))
    if not uid or not model:return value
    key=fingerprint(model)
    if not (ROOT/f'headshot-render/portraits/{uid}-{key}.png').exists():return value
    import copy
    result=copy.deepcopy(value);changed=False
    for row in result['data']:
        if str(row.get('targetId'))!=str(uid):continue
        request=parse_qs(row.get('requestId',''))
        kind=request.get('type',[''])[0].lower()
        if urlsplit(target).path!='/v1/users/avatar-headshot' and kind!='avatarheadshot':continue
        row.update(state='Completed',imageUrl=f'https://thumbnails.roblox.com/xmodz-local-headshots/{uid}/{key}.png',errorCode=0,errorMessage='')
        changed=True
    return result if changed else value

def start_worker():
    global _worker
    if not enabled():return
    def work():
        last_status=None
        def status(value):
            nonlocal last_status
            if value==last_status:return
            folder=ROOT/'headshot-render';folder.mkdir(parents=True,exist_ok=True)
            temporary=folder/'status.tmp'
            temporary.write_text(json.dumps(value,indent=2),encoding='utf8')
            temporary.replace(folder/'status.json');last_status=value
        while True:
            try:
                state=json.loads((ROOT/'local-inventory.json').read_text());uid=str(state['activeUserId'])
                model=state.get('localAvatars',{}).get(uid)
                if not enabled():status({'phase':'disabled','account':uid})
                elif model:
                    key=fingerprint(model);path=ROOT/f'headshot-render/portraits/{uid}-{key}.png'
                    if not path.exists():
                        stats=render(model,path)
                        status({'phase':'rendered','account':uid,'fingerprint':key,**stats})
                        print('[LOCAL HEADSHOT] Rendered selected head and accessories',flush=True)
                    elif not last_status or last_status.get('fingerprint')!=key or last_status.get('account')!=uid:
                        status({'phase':'cached','account':uid,'fingerprint':key})
                else:status({'phase':'no_local_avatar','account':uid})
            except Exception as error:
                status({'phase':'waiting_for_inputs','error':type(error).__name__+': '+str(error)[:200]})
            _wake.wait(.5)
            _wake.clear()
    with _worker_lock:
        if _worker is not None and _worker.is_alive():return
        _worker=threading.Thread(target=work,daemon=True)
        _worker.start()

def fingerprint(model):
    payload={'rendererVersion':RENDERER_VERSION,'avatar':model}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def asset_number(uri):
    match=re.search(r'(?:rbxassetid://|[?&]id=)(\d+)',str(uri))
    if not match:raise ValueError('Missing Roblox mesh/texture asset ID')
    return int(match[1])

def mesh(path):
    data=Path(path).read_bytes();version=data[:12]
    if version in (b'version 1.00',b'version 1.01'):
        lines=data.decode('ascii').split('\n',2)
        nf=int(lines[1])
        if not 0<nf<=400000:raise ValueError('Invalid text mesh face count')
        vectors=re.findall(r'\[([^\[\]]+)\]',lines[2])
        if len(vectors)!=nf*9:raise ValueError('Text mesh vector count mismatch')
        values=np.array([[float(n) for n in vector.split(',')] for vector in vectors],dtype=float)
        if values.shape!=(nf*9,3):raise ValueError('Invalid text mesh vectors')
        points=values[0::3]*(.5 if version==b'version 1.00' else 1)
        uv=values[2::3,:2].copy();uv[:,1]=1-uv[:,1]
        faces=np.arange(nf*3,dtype=np.uint32).reshape(-1,3)
    elif version==b'version 7.00':
        import DracoPy
        offset=13;decoded=None;lod=None
        # Header includes its newline at byte 12 for legacy versions? Locate it
        # explicitly rather than assuming header width across mesh generations.
        offset=data.index(b'\n')+1
        while offset<len(data):
            name,kind,size=struct.unpack_from('<8sII',data,offset);offset+=16
            chunk=data[offset:offset+size];offset+=size
            if len(chunk)!=size:raise ValueError('Truncated mesh chunk')
            if name==b'COREMESH' and kind==2:
                length=struct.unpack_from('<I',chunk)[0]
                if length>len(chunk)-4:raise ValueError('Invalid Draco stream length')
                decoded=DracoPy.decode(chunk[4:4+length])
            if name.rstrip(b'\0')==b'LODS' and len(chunk)>=11:
                count=struct.unpack_from('<I',chunk,3)[0]
                if count>=2 and len(chunk)>=7+count*4:lod=np.frombuffer(chunk,dtype='<u4',count=count,offset=7)
        if decoded is None or decoded.tex_coord is None:raise ValueError('Mesh has no textured core')
        faces=np.asarray(decoded.faces)
        if lod is not None and 0<=lod[0]<lod[1]<=len(faces):faces=faces[lod[0]:lod[1]]
        points=np.asarray(decoded.points);uv=np.asarray(decoded.tex_coord)
    elif version in (b'version 2.00',b'version 3.00',b'version 3.01'):
        offset=data.index(b'\n')+1
        size,stride,face_stride=struct.unpack_from('<HBB',data,offset)
        if version==b'version 2.00':
            nv,nf=struct.unpack_from('<II',data,offset+4);nlod=0;expected_size=12
        else:
            lod_stride,nlod,nv,nf=struct.unpack_from('<HHII',data,offset+4);expected_size=16
            if lod_stride!=4:raise ValueError('Unsupported LOD stride')
        if size!=expected_size or stride not in (36,40) or face_stride!=12 or nv>200000 or nf>400000:
            raise ValueError('Unsupported legacy mesh header')
        offset+=size
        vertices=np.frombuffer(data,dtype=np.dtype({'names':['p','uv'],'formats':[('<f4',3),('<f4',2)],'offsets':[0,24],'itemsize':stride}),count=nv,offset=offset)
        points=vertices['p'].copy();uv=vertices['uv'].copy();offset+=stride*nv
        faces=np.frombuffer(data,dtype='<u4',count=nf*3,offset=offset).reshape(-1,3)
        if nlod>=2:
            lod=np.frombuffer(data,dtype='<u4',count=nlod,offset=offset+nf*12)
            if 0<=lod[0]<lod[1]<=nf:faces=faces[lod[0]:lod[1]]
    elif version in (b'version 4.00',b'version 4.01',b'version 5.00'):
        offset=data.index(b'\n')+1
        size,_,nv,nf,nlod,nbones=struct.unpack_from('<HHIIHH',data,offset)
        expected_size=32 if version==b'version 5.00' else 24
        if size!=expected_size or nv>200000 or nf>400000:raise ValueError('Unsupported mesh header')
        offset+=size
        vertices=np.frombuffer(data,dtype=np.dtype({'names':['p','uv'],'formats':[('<f4',3),('<f4',2)],'offsets':[0,24],'itemsize':40}),count=nv,offset=offset)
        points=vertices['p'].copy();uv=vertices['uv'].copy();offset+=40*nv+(8*nv if nbones else 0)
        faces=np.frombuffer(data,dtype='<u4',count=nf*3,offset=offset).reshape(-1,3)
        if nlod>=2:
            lod=np.frombuffer(data,dtype='<u4',count=nlod,offset=offset+nf*12)
            if 0<=lod[0]<lod[1]<=nf:faces=faces[lod[0]:lod[1]]
    else:raise ValueError(f'Unsupported portrait mesh format {version!r}')
    if not np.isfinite(points).all() or not np.isfinite(uv).all() or faces.max(initial=0)>=len(points):raise ValueError('Invalid mesh geometry')
    return points.astype(float),faces,uv

def head_anchors(instances):
    anchors={}
    for instance in instances:
        prop=instance['properties'];kind=instance['class']
        value=prop.get('CFrame') if kind=='Attachment' else prop.get('Value')
        if kind=='Vector3Value' and isinstance(value,list) and len(value)==3:
            anchors[prop['Name']]=(np.array(value,dtype=float),np.eye(3))
        elif kind in ('Attachment','CFrameValue') and isinstance(value,dict):
            position=np.array(value['position'],dtype=float);rotation=np.array(value['rotation'],dtype=float).reshape(3,3)
            if position.shape!=(3,) or not np.isfinite(position).all() or not np.isfinite(rotation).all():
                raise ValueError('Invalid captured head attachment')
            anchors[prop['Name']]=(position,rotation)
    return anchors


def scene(model):
    model=avatar_model.canonical(model)
    head=next((a for a in model.get('assets',[]) if a.get('assetType',{}).get('id') in (17,79)),None)
    if head is None:raise ValueError('Selected avatar has no captured head asset')
    head_model=read_model(ROOT/f'avatar-models/{head["id"]}.rbxm')
    anchors=head_anchors(head_model)
    pieces=[]
    for asset in model['assets']:
        kind=asset.get('assetType',{}).get('id')
        if kind not in KINDS:continue
        instances=read_model(ROOT/f'avatar-models/{asset["id"]}.rbxm')
        geometry=next((i for i in instances if i['class'] in ('SpecialMesh','MeshPart')),None)
        if geometry is None:raise ValueError('Selected head accessory has no supported mesh')
        prop=geometry['properties']
        mid=asset_number(prop.get('MeshId',prop.get('MeshContent')))
        tid=asset_number(prop.get('TextureId',prop.get('TextureID',prop.get('TextureContent'))))
        vertices,faces,uv=mesh(ROOT/f'headshot-render/resources/{mid}.bin')
        texture=np.asarray(Image.open(ROOT/f'headshot-render/resources/{tid}.bin').convert('RGBA'))
        vertices=vertices*np.array(prop.get('Scale',[1,1,1]))+np.array(prop.get('Offset',[0,0,0]))
        if kind not in (17,79):
            attachment=next((i['properties'] for i in instances if i['class']=='Attachment'),None)
            if not attachment or attachment['Name'] not in anchors:
                if kind==43:
                    continue
                raise ValueError('Head accessory attachment not available')
            cf=attachment['CFrame'];rotation=np.array(cf['rotation']).reshape(3,3).T
            head_position,head_rotation=anchors[attachment['Name']]
            vertices=((vertices-np.array(cf['position']))@rotation.T)@head_rotation.T+head_position
        tint=np.array(prop.get('VertexColor',[1,1,1]),dtype=float)
        if kind in (17,79):
            color=model.get('bodyColors',{}).get('headColor')
            if isinstance(color,str) and re.fullmatch(r'#?[0-9a-fA-F]{6}',color):tint*=np.array([int(color.lstrip('#')[i:i+2],16)/255 for i in (0,2,4)])
        pieces.append((vertices,faces,uv,texture,tint))
    return pieces

def render(model,path,size=420):
    pieces=scene(model)
    # Roblox faces -Z. Use a small three-quarter rotation toward that side.
    angle=0.16;rotation=np.array([[np.cos(angle),0,np.sin(angle)],[0,1,0],[-np.sin(angle),0,np.cos(angle)]])
    pieces=[(v@rotation.T,f,uv,t,c) for v,f,uv,t,c in pieces]
    points=np.concatenate([p[0] for p in pieces]);minimum,maximum=points.min(0),points.max(0)
    center=(minimum+maximum)/2;scale=(size*.86)/max(maximum[0]-minimum[0],maximum[1]-minimum[1])
    output=np.zeros((size,size,4),dtype=np.uint8);depth=np.full((size,size),np.inf)
    for vertices,faces,uv,texture,tint in pieces:
        projected=(vertices-center)*np.array([scale,-scale,1])+np.array([size/2,size/2,0])
        for triangle in faces:
            p=projected[triangle];lo=np.maximum(np.floor(p[:,:2].min(0)).astype(int),0);hi=np.minimum(np.ceil(p[:,:2].max(0)).astype(int),size-1)
            if (hi<lo).any():continue
            x,y=np.meshgrid(np.arange(lo[0],hi[0]+1)+.5,np.arange(lo[1],hi[1]+1)+.5)
            denominator=(p[1,1]-p[2,1])*(p[0,0]-p[2,0])+(p[2,0]-p[1,0])*(p[0,1]-p[2,1])
            if abs(denominator)<1e-9:continue
            a=((p[1,1]-p[2,1])*(x-p[2,0])+(p[2,0]-p[1,0])*(y-p[2,1]))/denominator
            b=((p[2,1]-p[0,1])*(x-p[2,0])+(p[0,0]-p[2,0])*(y-p[2,1]))/denominator;c=1-a-b
            z=a*p[0,2]+b*p[1,2]+c*p[2,2]
            section=depth[lo[1]:hi[1]+1,lo[0]:hi[0]+1];mask=(a>=0)&(b>=0)&(c>=0)&(z<section)
            if not mask.any():continue
            tex=a[...,None]*uv[triangle[0]]+b[...,None]*uv[triangle[1]]+c[...,None]*uv[triangle[2]]
            color=texture[(np.clip(tex[...,1],0,1)*(texture.shape[0]-1)).astype(int),(np.clip(tex[...,0],0,1)*(texture.shape[1]-1)).astype(int)].copy()
            normal=np.cross(vertices[triangle[1]]-vertices[triangle[0]],vertices[triangle[2]]-vertices[triangle[0]])
            normal/=max(np.linalg.norm(normal),1e-9)
            light=.76+.24*abs(float(normal@np.array([-.3,.6,-.74])))
            color[...,:3]=np.clip(color[...,:3].astype(float)*tint*light,0,255).astype(np.uint8)
            mask&=color[...,3]>96
            output[lo[1]:hi[1]+1,lo[0]:hi[0]+1][mask]=color[mask];section[mask]=z[mask]
    if not np.any(output[...,3]):raise ValueError('Empty portrait render')
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp');Image.fromarray(output).save(temporary,format='PNG');temporary.replace(path)
    return {'pieces':len(pieces),'visible_pixels':int(np.count_nonzero(output[...,3]))}

if __name__=='__main__':
    state=json.loads((ROOT/'local-inventory.json').read_text());uid=str(state['activeUserId']);model=state['localAvatars'][uid]
    path=ROOT/f'headshot-render/portraits/{uid}-{fingerprint(model)}.png'
    print(json.dumps({'path':str(path),**render(model,path)},indent=2))
