"""Read geometry-relevant properties of local RBXM models; never execute scripts."""
import json
import struct
from pathlib import Path
import numpy as np
import lz4.block
import zstandard

class Reader:
    def __init__(self,data): self.data=data; self.pos=0
    def read(self,n):
        if n<0 or self.pos+n>len(self.data): raise ValueError('truncated model')
        out=self.data[self.pos:self.pos+n]; self.pos+=n; return out
    def u8(self): return self.read(1)[0]
    def u32(self): return struct.unpack('<I',self.read(4))[0]
    def string(self): return self.read(self.u32()).decode('utf-8',errors='replace')
    def integers(self,count,width=4):
        data=self.read(count*width)
        return [int.from_bytes(data[i::count],'big') for i in range(count)]
    def refs(self,count):
        result=[]; previous=0
        for value in self.integers(count):
            previous+=(value>>1)^-(value&1); result.append(previous)
        return result
    def floats(self,count):
        return [struct.unpack('<f',struct.pack('<I',((x>>1)|(x<<31))&0xffffffff))[0]
                for x in self.integers(count)]
    def vectors(self,count):
        axes=[self.floats(count) for _ in range(3)]
        return [[axis[i] for axis in axes] for i in range(count)]
    def cframes(self,count):
        matrices=[]
        directions=np.concatenate([np.eye(3),-np.eye(3)])
        for _ in range(count):
            kind=self.u8()
            if kind==0:
                matrix=list(struct.unpack('<9f',self.read(36)))
            else:
                first,second=divmod(kind-1,6)
                x,y=directions[first],directions[second]
                matrix=np.stack([x,y,np.cross(x,y)],axis=1).reshape(-1).tolist()
            matrices.append(matrix)
        return [{'position':p,'rotation':r} for p,r in zip(self.vectors(count),matrices)]

    def contents(self,count):
        kinds=self.integers(count)
        uris=[self.string() for _ in range(self.u32())]
        objects=self.refs(self.u32())
        external=self.refs(self.u32())
        # Recent observed models transform these discriminants as signed ints.
        # Accept a representation only when its types match all following arrays.
        for decoded in (kinds,[(x>>1)^-(x&1) for x in kinds]):
            if (all(x in (0,1,2) for x in decoded) and decoded.count(1)==len(uris)
                    and decoded.count(2)==len(objects)+len(external)):
                uri_iter=iter(uris);object_iter=iter(objects+external)
                return [next(uri_iter) if kind==1 else {'object_reference':next(object_iter)} if kind==2 else ''
                        for kind in decoded]
        raise ValueError('Content source types do not match URI/object arrays')


def read_model(path):
    return read_model_bytes(Path(path).read_bytes())


def read_model_bytes(raw):
    if raw[:14]!=b'<roblox!\x89\xff\r\n\x1a\n': raise ValueError('not binary RBXM')
    reader=Reader(raw); reader.pos=32
    classes={}; instances={}; ignored=set()
    while reader.pos<len(raw):
        tag=reader.read(4); compressed,size,reserved=reader.u32(),reader.u32(),reader.u32()
        if size>32*1024*1024: raise ValueError('model chunk too large')
        data=reader.read(compressed or size)
        if compressed:
            data=(zstandard.ZstdDecompressor().decompress(data,max_output_size=size)
                  if data[:4]==b'\x28\xb5\x2f\xfd' else lz4.block.decompress(data,uncompressed_size=size))
        if len(data)!=size: raise ValueError('model chunk size mismatch')
        chunk=Reader(data)
        if tag==b'INST':
            identifier,name=chunk.u32(),chunk.string()
            service,count=chunk.u8(),chunk.u32()
            refs=chunk.refs(count)
            classes[identifier]=(name,refs)
            for ref in refs: instances[ref]={'id':ref,'class':name,'properties':{}}
        elif tag==b'PROP':
            identifier,name,kind=chunk.u32(),chunk.string(),chunk.u8()
            class_name,refs=classes[identifier]; count=len(refs)
            # A strict whitelist of visual/attachment properties is sufficient.
            wanted={'Name','AccessoryType','AttachmentPoint','CFrame','Value','MeshId','TextureId','TextureID','MeshContent','TextureContent',
                    'Scale','Offset','VertexColor','size','Color3uint8','Transparency','Reflectance',
                    'MeshType','Material','SourceAssetId','Massless','CanCollide',
                    'HasJointOffset','HasSkinnedMesh','InitialSize','JointOffset','DoubleSided','RenderFidelity',
                    'AutoSkin','BindOffset','CageMeshId','CageOrigin','Enabled','HSRAssetId','ImportOrigin',
                    'Order','Puffiness','ReferenceMeshId','ReferenceOrigin','ShrinkFactor','TargetShaping',
                    'RotateScaleDeformationMap','ScaleOnlyDeformationMap',
                    'ColorMap','NormalMap','MetalnessMap','RoughnessMap','Color','AlphaMode',
                    'ShirtTemplate','PantsTemplate','Graphic','Texture','Face','AnimationId',
                    'BodyPart','BaseTextureId','OverlayTextureId'}
            if name not in wanted and not (class_name in ('MeshPart','SpecialMesh','CharacterMesh','SurfaceAppearance','WrapLayer','WrapTarget') and name.endswith('Content')): continue
            if kind==1: values=[chunk.string() for _ in refs]
            elif kind==2: values=[bool(chunk.u8()) for _ in refs]
            elif kind==3: values=[(x>>1)^-(x&1) for x in chunk.integers(count)]
            elif kind==4: values=chunk.floats(count)
            elif kind==5: values=list(struct.unpack('<'+'d'*count,chunk.read(8*count)))
            elif kind in (12,14): values=chunk.vectors(count)
            elif kind==16: values=chunk.cframes(count)
            elif kind==18: values=chunk.integers(count)
            elif kind==19: values=chunk.refs(count)
            elif kind==26:
                colors=[chunk.read(count) for _ in range(3)]
                values=[[color[i] for color in colors] for i in range(count)]
            elif kind==27: values=[(x>>1)^-(x&1) for x in chunk.integers(count,8)]
            elif kind==34: values=chunk.contents(count)
            else:
                ignored.add((name,kind)); continue
            if chunk.pos!=len(data): raise ValueError(f'unconsumed property {class_name}.{name}')
            for ref,value in zip(refs,values): instances[ref]['properties'][name]=value
        elif tag==b'PRNT':
            if chunk.u8()!=0: raise ValueError('parent format unsupported')
            count=chunk.u32(); children,parents=chunk.refs(count),chunk.refs(count)
            for child,parent in zip(children,parents): instances[child]['parent']=parent
        elif tag==b'END\0': break
    if ignored: raise ValueError(f'visual properties unsupported: {sorted(ignored)}')
    return list(instances.values())


if __name__=='__main__':
    from xmodz_paths import diagnostics_root
    root=diagnostics_root()/'avatar-models'
    for asset in (70628516537542,108400620530298):
        result=read_model(root/f'{asset}.rbxm')
        (root/f'{asset}-decoded.json').write_text(json.dumps(result,indent=2))
        print(json.dumps({'asset':asset,'instances':len(result),'visuals':[x for x in result
              if x['class'] in ('Accessory','Attachment','SpecialMesh')]},indent=2))
