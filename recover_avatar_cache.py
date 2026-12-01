"""Recover a selected accessory model from normally readable local Roblox cache."""
import argparse
import hashlib
import json
import os
import struct
from pathlib import Path
from read_avatar_model import read_model_bytes

ROOT=Path(__file__).resolve().parent



from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
def recover(asset,limit=5000):
    state=json.loads((_data_root()/'local-inventory.json').read_text())
    uid=str(state['activeUserId'])
    selected=next((item for item in state.get('localAvatars',{}).get(uid,{}).get('assets',[])
                   if item['id']==asset),None)
    if selected is None:raise ValueError('Asset is not selected on the current account')
    name=selected.get('name','').strip().casefold()
    cache=Path(os.environ['LOCALAPPDATA'])/'Roblox/rbx-storage'
    files=[]
    for directory in cache.iterdir():
        if not directory.is_dir():continue
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_file():
                    stat=entry.stat()
                    if 64<stat.st_size<=1024*1024:
                        files.append((stat.st_mtime,Path(entry.path)))
    examined=0;near=[]
    for _,path in sorted(files,reverse=True)[:limit]:
        try:
            with path.open('rb') as source:prefix=source.read(128)
            offset=prefix.find(b'<roblox!\x89\xff\r\n\x1a\n')
            if offset<0:continue
            classes,instances=struct.unpack_from('<II',prefix,offset+16)
            if classes>50 or instances>128:continue
            raw=path.read_bytes()[offset:]
            model=read_model_bytes(raw);examined+=1
            accessories=[item for item in model if item['class']=='Accessory']
            for item in accessories:
                props=item['properties'];model_name=props.get('Name','')
                identity=props.get('SourceAssetId')
                if any(word in model_name.casefold() for word in ('cowboy','western')):
                    near.append({'name':model_name,'source_asset':identity})
                if identity!=asset and (identity not in (None,0) or not name or model_name.strip().casefold()!=name):continue
                if not any(x['class']=='Attachment' for x in model):continue
                output=_data_root()/'avatar-models';output.mkdir(exist_ok=True)
                (output/f'{asset}.rbxm').write_bytes(raw)
                (output/f'{asset}-info.json').write_text(json.dumps({'asset_id':asset,'bytes':len(raw),
                    'sha256':hashlib.sha256(raw).hexdigest(),'source':'local_cache',
                    'identity_match':'SourceAssetId' if identity==asset else 'exact_selected_accessory_name'},indent=2))
                return {'recovered':True,'asset':asset,'model_name':model_name,'models_examined':examined}
        except (OSError,ValueError,EOFError,IndexError,KeyError,OverflowError):continue
    return {'recovered':False,'asset':asset,'models_examined':examined,'nearby_names':near[:12]}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('asset',type=int);args=parser.parse_args()
    print(json.dumps(recover(args.asset)))
