"""Read-only, bounded inspection of installed UI model and thumbnail literals."""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
import lz4.block
import zstandard
from read_avatar_model import Reader
from roblox_runtime import resource_directory,installed_binaries

ROOT=Path(__file__).resolve().parent

from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
INSTALL=resource_directory()
TERMS=re.compile(r'headshot|thumbnail|avatar.?changed|invalidate|redraw',re.I)

def inspect_model(path):
    raw=path.read_bytes();reader=Reader(raw);reader.pos=32
    classes={};instances={};properties=Counter();chunks=[];sources=[]
    while reader.pos<len(raw):
        tag=reader.read(4);compressed,size,reserved=reader.u32(),reader.u32(),reader.u32()
        if max(compressed,size)>128*1024*1024:raise ValueError(f'Oversized chunk: {size} bytes')
        data=reader.read(compressed or size)
        if compressed:
            data=(zstandard.ZstdDecompressor().decompress(data,max_output_size=size)
                  if data[:4]==b'\x28\xb5\x2f\xfd' else lz4.block.decompress(data,uncompressed_size=size))
        if len(data)!=size:raise ValueError('Invalid chunk length')
        chunks.append((tag.decode(errors='replace'),size));chunk=Reader(data)
        if tag==b'INST':
            cid,name=chunk.u32(),chunk.string();chunk.u8();refs=chunk.refs(chunk.u32())
            classes[cid]=(name,refs)
            for ref in refs:instances[ref]={'class':name}
        elif tag==b'PROP':
            cid,name,kind=chunk.u32(),chunk.string(),chunk.u8();cls,refs=classes[cid]
            properties[f'{cls}.{name}:type{kind}']+=len(refs)
            if name=='Name' and kind==1:
                for ref in refs:instances[ref]['name']=chunk.string()
            elif name in ('Source','Bytecode','LinkedSource'):
                entry={'class':cls,'property':name,'kind':kind,'instances':len(refs),'bytes':len(data)-chunk.pos}
                if kind==1:
                    for ref in refs:
                        value=chunk.string()
                        sources.append({'ref':ref,'characters':len(value),'snippets':
                            [value[max(0,m.start()-100):m.end()+180] for m in list(TERMS.finditer(value))[:20]]})
                else:
                    entry['note']='Opaque serialized property; not decoded as source'
                    if kind==29:
                        entry['prefix_hex']=data[chunk.pos:chunk.pos+32].hex()
                        for ref in refs:
                            blob=chunk.read(chunk.u32())
                            sources.append({'ref':ref,'encoding':'opaque script bytes','bytes':len(blob),
                                'prefix_hex':blob[:16].hex(),'sha256':hashlib.sha256(blob).hexdigest(),
                                'strings':[s.decode()[:250] for s in re.findall(rb'[\x20-\x7e]{5,}',blob)][:400]})
                        if chunk.pos!=len(data):raise ValueError('Unconsumed script bytes')
                sources.append(entry)
        elif tag==b'PRNT':
            chunk.u8();n=chunk.u32()
            for child,parent in zip(chunk.refs(n),chunk.refs(n)):
                instances[child]['parent']=parent
        elif tag==b'END\0':break
    def model_path(ref):
        parts=[];seen=set()
        while ref in instances and ref not in seen:
            seen.add(ref);row=instances[ref];parts.append(row.get('name',row['class']));ref=row.get('parent')
        return '/'.join(reversed(parts))
    for source in sources:
        if 'ref' in source:source['path']=model_path(source.pop('ref'))
    return {'path':str(path),'sha256':hashlib.sha256(raw).hexdigest(),'instances':len(instances),
        'classes':dict(Counter(row['class'] for row in instances.values())),
        'script_properties':{k:v for k,v in properties.items() if any(t in k for t in ('Source','Bytecode'))},
        'relevant_names':[model_path(ref) for ref,row in instances.items() if TERMS.search(row.get('name',''))],
        'refresh_candidates':[{'path':s.get('path'),'symbols':[v for v in s.get('strings',[]) if re.search(r'timestamp|refresh|invalidate|changed|redraw|version',v,re.I)]}
            for s in sources if s.get('encoding') and
            any(re.search(r'headshot|thumbnail|rbxthumb',v,re.I) for v in s.get('strings',[])) and
            any(re.search(r'timestamp|refresh|invalidate|avatarChanged|redraw',v,re.I) for v in s.get('strings',[]))],
        'sources':[s for s in sources if s.get('snippets') or 'kind' in s or TERMS.search(s.get('path','')) or
            any(re.search(r'AvatarHeadShot|rbxthumb://|GetUserThumbnailAsync|[Ii]nvalidate.*[Tt]humbnail|[Tt]humbnail.*[Ii]nvalidate|[Aa]vatar[Cc]hanged|[Rr]edraw[Tt]humbnail',v) for v in s.get('strings',[]))],
        'total_source_records':len(sources)}

def main():
    report={'method':'Static read-only inspection; no binary edits or process injection','models':[], 'binary_literals':[]}
    for relative in ('ExtraContent/models/UniversalApp/UniversalApp.rbxm','ExtraContent/models/InExperience/InExperience.rbxm'):
        try:report['models'].append(inspect_model(INSTALL/relative))
        except (ValueError,OSError) as error:report['models'].append({'path':relative,'inspection_error':str(error)})
    literals=[b'AvatarHeadShot',b'rbxthumb://',b'redraw-thumbnail',b'InvalidateThumbnail',b'AvatarChanged',b'GetUserThumbnailAsync',b'ThumbnailCache',b'ClearContentCache']
    for path in installed_binaries():
        name=path.name;raw=path.read_bytes()
        report['binary_literals'].append({'name':name,'matches':[{'text':t.decode(),'count':raw.count(t),'first_file_offset':hex(raw.find(t))} for t in literals if t in raw]})
    report['historical_windows_findings']=[
        {'evidence':'UserLib/Utils/AvatarThumbnailRequests contains HOME_HEADER_USER and HeadShot constants.',
         'scope':'Static script string extraction; calling branch not decompiled.'},
        {'evidence':'UserLib/Utils/getRbxthumbWithTypeSizeAndOptions contains rbxthumb URL formatting and &timestamp=.',
         'inference':'A timestamp option may enable a distinct image identity; its caller and conditions remain unverified.'},
        {'evidence':'SocialLibraries/User/getUserAvatarImage contains rbxthumb://type=AvatarHeadShot&id=%s&w=150&h=150.',
         'inference':'This helper alone provides no per-equipment revision in that URL template.'}]
    report['limits']=['Names and binary literals do not establish call flow.',
        'Opaque script properties have not been decompiled.',
        'No verified proxy-controlled refresh timestamp or client invalidation mechanism was recovered.',
        'No installed application files were changed.']
    output=_data_root()/'reverse-engineering/headshot-refresh-audit.json';output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,indent=2),encoding='utf8')
    print(json.dumps(report,indent=2))

if __name__=='__main__':main()
