"""Local neutral head portraits from normally captured Roblox mesh/texture assets."""
import hashlib
import json
import re
import struct
import threading
import os
import subprocess
import sys
import time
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
RENDERER_VERSION=8
_wake=threading.Event()
_worker_lock=threading.Lock()
_worker=None
_ready=False
_linked=set()
_served=set()

def selection_changed():
    """Wake the portrait renderer after a persisted avatar change."""
    _wake.set()

def enabled():
    try:return json.loads((ROOT/'local-headshots.json').read_text()).get('enabled') is True
    except (OSError,ValueError):return False

def bust_enabled():
    try:return json.loads((ROOT/'local-headshots.json').read_text()).get('framing')=='bust'
    except (OSError,ValueError):return False

def observe_avatar_request(session,target,method,headers):
    if enabled() and bust_enabled():
        import avatar_portrait_preview
        if avatar_portrait_preview.observe_request(session,target,method,headers):_wake.set()

def ready():
    return _ready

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
    try:
        result=path.read_bytes()
        if path.name not in _served:
            _served.add(path.name)
            print('[LOCAL HEADSHOT] Served current portrait PNG',flush=True)
        return result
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
    if changed and (uid,key) not in _linked:
        _linked.add((uid,key))
        print('[LOCAL HEADSHOT] Linked selected portrait to own thumbnail response',flush=True)
    return result if changed else value

def start_worker():
    global _worker
    if not enabled():return
    def work():
        global _ready
        last_status=None
        failed_key=None
        retry_after=0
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
                if not enabled():
                    _ready=False
                    status({'phase':'disabled','account':uid})
                elif model:
                    key=fingerprint(model);path=ROOT/f'headshot-render/portraits/{uid}-{key}.png'
                    if not path.exists():
                        _ready=False
                        bust_mode=bust_enabled()
                        attempt_key=key
                        if bust_mode:
                            import avatar_portrait_preview
                            attempt_key=(uid,key,avatar_portrait_preview.context_revision())
                        if failed_key==attempt_key and time.monotonic()<retry_after:
                            _wake.wait(.5);_wake.clear();continue
                        failed_key=attempt_key
                        retry_after=time.monotonic()+(30 if bust_mode else 5)
                        if bust_mode:
                            stats=avatar_portrait_preview.render_isolated(model,path,int(uid))
                        else:
                            scene(model)
                            stats=render_offline(model,path)
                        failed_key=None
                        _ready=True
                        status({'phase':'rendered','account':uid,'fingerprint':key,**stats})
                        print('[LOCAL HEADSHOT] Rendered selected head and accessories',flush=True)
                    elif not last_status or last_status.get('fingerprint')!=key or last_status.get('account')!=uid:
                        _ready=True
                        status({'phase':'cached','account':uid,'fingerprint':key})
                else:
                    _ready=False
                    status({'phase':'no_local_avatar','account':uid})
            except Exception as error:
                _ready=False
                status({'phase':'waiting_for_inputs','error':type(error).__name__+': '+str(error)[:200]})
            _wake.wait(.5)
            _wake.clear()
    with _worker_lock:
        if _worker is not None and _worker.is_alive():return
        _worker=threading.Thread(target=work,daemon=True)
        _worker.start()


def render_offline(model,path):
    """Keep CPU-heavy rasterization outside the relay's networking process."""
    if getattr(sys,'frozen',False):
        return render(model,path)
    environment=os.environ.copy()
    environment['XMODZ_DIAGNOSTICS_DIR']=str(ROOT)
    result=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--render-stdin',str(path)],
        input=json.dumps(model),capture_output=True,text=True,env=environment,timeout=90,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
    if result.returncode:
        errors=result.stderr.strip().splitlines()
        raise ValueError('Portrait renderer failed: '+(errors[-1][:160] if errors else str(result.returncode)))
    return json.loads(result.stdout)

def fingerprint(model):
    payload={'rendererVersion':RENDERER_VERSION,'framing':'bust' if bust_enabled() else 'head','avatar':model}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def asset_number(uri):
    match=re.search(r'(?:rbxassetid://|[?&]id=)(\d+)',str(uri))
    if not match:raise ValueError('Missing Roblox mesh/texture asset ID')
    return int(match[1])

def texture(path):
    """Read normal images and the bounded 2D GPU textures delivered by Player.

    Container layout: https://registry.khronos.org/KTX/specs/2.0/ktxspec.v2.html
    """
    path=Path(path)
    with path.open('rb') as stream:magic=stream.read(12)
    if magic!=b'\xabKTX 20\xbb\r\n\x1a\n':
        with Image.open(path) as image:return np.asarray(image.convert('RGBA'))
    data=path.read_bytes()
    if len(data)<104:raise ValueError('Truncated KTX2 texture')
    fmt,unit,width,height,depth,layers,faces,levels,compression=struct.unpack_from('<9I',data,12)
    codecs={131:(1,'DXT1',8),132:(1,'DXT1',8),133:(1,'DXT1',8),134:(1,'DXT1',8),
            135:(2,'DXT3',16),136:(2,'DXT3',16),137:(3,'DXT5',16),138:(3,'DXT5',16),
            145:(7,'BC7',16),146:(7,'BC7',16)}
    if (fmt not in codecs or unit!=1 or not 0<width<=8192 or not 0<height<=8192
            or width*height>16777216 or depth not in (0,1) or layers not in (0,1)
            or faces!=1 or not 1<=levels<=15 or 80+24*levels>len(data)):
        raise ValueError('Unsupported KTX2 portrait texture')
    offset,length,uncompressed=struct.unpack_from('<3Q',data,80)
    codec,name,block_bytes=codecs[fmt]
    expected=((width+3)//4)*((height+3)//4)*block_bytes
    if offset<80+24*levels or offset+length>len(data) or uncompressed!=expected:
        raise ValueError('Invalid KTX2 level size')
    raw=data[offset:offset+length]
    if compression==2:
        import zstandard
        raw=zstandard.ZstdDecompressor().decompress(raw,max_output_size=expected)
    elif compression!=0:raise ValueError('Unsupported KTX2 compression')
    if len(raw)!=expected:raise ValueError('Truncated KTX2 image')
    image=Image.frombytes('RGBA',(width,height),raw,'bcn',(codec,name))
    if fmt in (131,132):image.putalpha(255)
    return np.asarray(image)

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
    # Neck accessories attach to UpperTorso. Express that anchor in the head's
    # coordinates through the matching rest-pose neck joint, not a guessed offset.
    if 'NeckAttachment' not in anchors and 'NeckRigAttachment' in anchors and any(
            a.get('assetType',{}).get('id')==43 for a in model['assets']):
        torso=next((a for a in model['assets'] if a.get('assetType',{}).get('id')==27),None)
        if torso:
            torso_anchors=head_anchors(read_model(ROOT/f'avatar-models/{torso["id"]}.rbxm'))
            if 'NeckRigAttachment' in torso_anchors and 'NeckAttachment' in torso_anchors:
                head_pos,head_rot=anchors['NeckRigAttachment']
                torso_pos,torso_rot=torso_anchors['NeckRigAttachment']
                neck_pos,neck_rot=torso_anchors['NeckAttachment']
                rotation=head_rot@torso_rot.T
                anchors['NeckAttachment']=(head_pos+rotation@(neck_pos-torso_pos),rotation@neck_rot)
    pieces=[]
    for asset in sorted(model['assets'],key=lambda a:a['id']!=head['id']):
        kind=asset.get('assetType',{}).get('id')
        if kind not in KINDS:continue
        instances=read_model(ROOT/f'avatar-models/{asset["id"]}.rbxm')
        geometry=next((i for i in instances if i['class'] in ('SpecialMesh','MeshPart')),None)
        if geometry is None:raise ValueError('Selected head accessory has no supported mesh')
        prop=geometry['properties']
        mid=asset_number(prop.get('MeshId',prop.get('MeshContent')))
        tid=asset_number(prop.get('TextureId',prop.get('TextureID',prop.get('TextureContent'))))
        vertices,faces,uv=mesh(ROOT/f'headshot-render/resources/{mid}.bin')
        pixels=texture(ROOT/f'headshot-render/resources/{tid}.bin')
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
        pieces.append((vertices,faces,uv,pixels,tint))
    return pieces

def render(model,path,size=420):
    return render_pieces(scene(model),path,size)

def render_pieces(pieces,path,size=420,framing='head',front_positive=False):
    # A portrait lens, slight turn and raised camera give the meshes depth.
    # Render above display resolution so native circular thumbnails stay smooth.
    final_size=size;size*=2
    yaw=np.pi if front_positive else 0.;pitch=0.
    rotation=np.array([[1,0,0],[0,np.cos(pitch),-np.sin(pitch)],[0,np.sin(pitch),np.cos(pitch)]])@np.array(
        [[np.cos(yaw),0,np.sin(yaw)],[0,1,0],[-np.sin(yaw),0,np.cos(yaw)]])
    transformed=[]
    for piece in pieces:
        v,f,uv,t,c=piece[:5]
        transformed.append((v@rotation.T,f,uv,t,c)+((piece[5]@rotation.T,) if len(piece)>5 else ()))
    pieces=transformed
    points=np.concatenate([p[0] for p in pieces])
    head_min,head_max=pieces[0][0].min(0),pieces[0][0].max(0)
    floor=(points[:,1].max()-(points[:,1].max()-points[:,1].min())*.42 if framing=='bust' else
        head_min[1]-(head_max[1]-head_min[1])*.45)
    framed=points[points[:,1]>=floor]
    minimum,maximum=framed.min(0),framed.max(0)
    minimum[1]=max(points[:,1].min(),floor)
    if framing=='bust':
        # Extended arms and cloaks must not shrink the face in a profile circle.
        height=maximum[1]-minimum[1]
        peak=points[points[:,1]>=points[:,1].max()-(points[:,1].max()-points[:,1].min())*.2]
        middle=(peak[:,0].min()+peak[:,0].max())/2
        minimum[0]=max(minimum[0],middle-height*.55)
        maximum[0]=min(maximum[0],middle+height*.55)
    center=(minimum+maximum)/2
    extent=max(maximum[0]-minimum[0],maximum[1]-minimum[1],1e-6)
    scale=size*(.88 if framing=='bust' else .82)/extent;distance=max(extent*3.2,float(np.max(np.abs(points[:,2]-center[2])))*2)
    output=np.zeros((size,size,4),dtype=np.uint8);depth=np.full((size,size),np.inf)
    key=np.array([-.45,.65,-.62]);key/=np.linalg.norm(key)
    fill=np.array([.65,.2,-.73]);fill/=np.linalg.norm(fill)
    view=np.array([0.,0.,-1.]);halfway=key+view;halfway/=np.linalg.norm(halfway)
    for piece in pieces:
        vertices,faces,uv,texture,tint=piece[:5]
        relative=vertices-center;z_camera=distance+relative[:,2]
        projected=np.column_stack((relative[:,0]*scale*distance/z_camera+size/2,
            -relative[:,1]*scale*distance/z_camera+size/2,z_camera))
        normals=np.array(piece[5],dtype=float,copy=True) if len(piece)>5 else np.zeros_like(vertices)
        if len(piece)==5:
            area=np.cross(vertices[faces[:,1]]-vertices[faces[:,0]],vertices[faces[:,2]]-vertices[faces[:,0]])
            for corner in range(3):np.add.at(normals,faces[:,corner],area)
        normals/=np.maximum(np.linalg.norm(normals,axis=1,keepdims=True),1e-12)
        linear=(texture[...,:3].astype(np.float32)/255.)**2.2
        rgba=np.concatenate((linear,texture[...,3:4].astype(np.float32)/255.),axis=2)
        for triangle in faces:
            p=projected[triangle];lo=np.maximum(np.floor(p[:,:2].min(0)).astype(int),0);hi=np.minimum(np.ceil(p[:,:2].max(0)).astype(int),size-1)
            if (hi<lo).any():continue
            x,y=np.meshgrid(np.arange(lo[0],hi[0]+1)+.5,np.arange(lo[1],hi[1]+1)+.5)
            denominator=(p[1,1]-p[2,1])*(p[0,0]-p[2,0])+(p[2,0]-p[1,0])*(p[0,1]-p[2,1])
            if abs(denominator)<1e-9:continue
            a=((p[1,1]-p[2,1])*(x-p[2,0])+(p[2,0]-p[1,0])*(y-p[2,1]))/denominator
            b=((p[2,1]-p[0,1])*(x-p[2,0])+(p[0,0]-p[2,0])*(y-p[2,1]))/denominator;c=1-a-b
            inverse=a/p[0,2]+b/p[1,2]+c/p[2,2]
            z=1/np.maximum(inverse,1e-12)
            section=depth[lo[1]:hi[1]+1,lo[0]:hi[0]+1];mask=(a>=0)&(b>=0)&(c>=0)&(z<section)
            if not mask.any():continue
            wa=a/p[0,2]/np.maximum(inverse,1e-12);wb=b/p[1,2]/np.maximum(inverse,1e-12);wc=1-wa-wb
            tex=wa[...,None]*uv[triangle[0]]+wb[...,None]*uv[triangle[1]]+wc[...,None]*uv[triangle[2]]
            tx=np.clip(tex[...,0],0,1)*(texture.shape[1]-1);ty=np.clip(tex[...,1],0,1)*(texture.shape[0]-1)
            x0=tx.astype(int);y0=ty.astype(int);x1=np.minimum(x0+1,texture.shape[1]-1);y1=np.minimum(y0+1,texture.shape[0]-1)
            dx=(tx-x0)[...,None];dy=(ty-y0)[...,None]
            sample=(rgba[y0,x0]*(1-dx)+rgba[y0,x1]*dx)*(1-dy)+(rgba[y1,x0]*(1-dx)+rgba[y1,x1]*dx)*dy
            normal=wa[...,None]*normals[triangle[0]]+wb[...,None]*normals[triangle[1]]+wc[...,None]*normals[triangle[2]]
            normal/=np.maximum(np.linalg.norm(normal,axis=2,keepdims=True),1e-12)
            light=.43+.07*(normal[...,1]+1)/2+.5*np.maximum(normal@key,0)+.13*np.maximum(normal@fill,0)
            highlight=.025*np.maximum(normal@halfway,0)**32
            shaded=sample[...,:3]*tint*light[...,None]+highlight[...,None]
            color=np.empty_like(sample,dtype=np.uint8)
            color[...,:3]=(np.clip(shaded,0,1)**(1/2.2)*255).astype(np.uint8)
            color[...,3]=(np.clip(sample[...,3],0,1)*255).astype(np.uint8)
            mask&=color[...,3]>96
            output[lo[1]:hi[1]+1,lo[0]:hi[0]+1][mask]=color[mask];section[mask]=z[mask]
    if not np.any(output[...,3]):raise ValueError('Empty portrait render')
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    image=Image.fromarray(output).resize((final_size,final_size),Image.Resampling.LANCZOS)
    temporary=path.with_suffix('.tmp');image.save(temporary,format='PNG');temporary.replace(path)
    return {'pieces':len(pieces),'visible_pixels':int(np.count_nonzero(np.asarray(image)[...,3])),
        'rendererVersion':RENDERER_VERSION,'supersampling':2}

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--render-stdin':
        print(json.dumps(render(json.load(sys.stdin),Path(sys.argv[2]))))
    else:
        state=json.loads((ROOT/'local-inventory.json').read_text());uid=str(state['activeUserId']);model=state['localAvatars'][uid]
        path=ROOT/f'headshot-render/portraits/{uid}-{fingerprint(model)}.png'
        print(json.dumps({'path':str(path),**render(model,path)},indent=2))
