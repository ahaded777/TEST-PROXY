"""Export a separate Studio NPC test place. Never submits account/avatar writes."""
import argparse
import copy
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
import avatar_model
from body_assets import asset_type,validate_selection,describe,BODY_TYPES,live_rig
from read_avatar_model import read_model

ROOT=Path(__file__).resolve().parent

from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
SCALARS={2:'GraphicTShirt',11:'Shirt',12:'Pants',17:'Head',18:'Face',27:'Torso',
    28:'RightArm',29:'LeftArm',30:'LeftLeg',31:'RightLeg',79:'Head',48:'ClimbAnimation',
    50:'FallAnimation',51:'IdleAnimation',52:'JumpAnimation',53:'RunAnimation',54:'SwimAnimation',55:'WalkAnimation',78:'MoodAnimation'}
ACCESSORIES={8:'Hat',41:'Hair',42:'Face',43:'Neck',44:'Shoulder',45:'Front',46:'Back',47:'Waist',
    64:'TShirt',65:'Shirt',66:'Pants',67:'Jacket',68:'Sweater',69:'Shorts',70:'LeftShoe',71:'RightShoe',
    72:'DressSkirt',76:'Eyebrow',77:'Eyelash'}
SCALES={'height':'HeightScale','width':'WidthScale','depth':'DepthScale','head':'HeadScale',
    'bodyType':'BodyTypeScale','proportion':'ProportionScale'}


def adjustment_vector(value, field):
    if isinstance(value, dict):
        if set(value)=={'x','y','z'}:value=[value[k] for k in ('x','y','z')]
        elif set(value)=={'X','Y','Z'}:value=[value[k] for k in ('X','Y','Z')]
        else:raise ValueError('Invalid accessory adjustment vector')
    if not isinstance(value,(list,tuple)) or len(value)!=3:
        raise ValueError('Accessory adjustment requires three coordinates')
    result=[]
    for number in value:
        if isinstance(number,bool) or not isinstance(number,(int,float)) or not math.isfinite(number):
            raise ValueError('Invalid accessory adjustment coordinate')
        if (field=='scale' and not 0<number<=10) or (field!='scale' and abs(number)>1000):
            raise ValueError('Accessory adjustment is outside supported bounds')
        result.append(float(number))
    return result


def description(model,layering=None):
    model=avatar_model.canonical(model);validate_selection(model)
    result={'properties':{},'colors':{},'accessories':[],'unsupported':[],'metadata_notes':[]}
    for asset in model.get('assets',[]):
        kind=asset_type(asset);identifier=asset.get('id')
        if type(identifier) is not int or identifier<=0:raise ValueError('Fixture assets require positive integer IDs')
        meta=asset.get('meta',{})
        if not isinstance(meta,dict):raise ValueError('Invalid asset metadata')
        # Roblox's cached official AssetMetaModelV1 schema identifies version
        # as the metadata format version (default 1), not a spatial transform
        # or asset revision. Unknown versions still need explicit coverage.
        if meta.get('version',1)!=1:
            result['unsupported'].append({'asset_id':identifier,'reason':'Unknown metadata format version'})
        interpreted={'version'}
        if kind in SCALARS:
            prop=SCALARS[kind]
            if prop in result['properties']:raise ValueError('Conflicting scalar avatar assets')
            result['properties'][prop]=identifier
        elif kind in ACCESSORIES:
            item={'AssetId':identifier,'AccessoryType':ACCESSORIES[kind]}
            for field in ('position','rotation','scale'):
                if field in meta:
                    item[field.capitalize()]=adjustment_vector(meta[field],field)
                    interpreted.add(field)
            has_layer=(layering or {}).get(identifier)
            layered=64<=kind<=72 or has_layer is True
            if has_layer is False and 64<=kind<=72:
                result['unsupported'].append({'asset_id':identifier,'reason':'Layered category model has no WrapLayer'})
            if not layered and ('order' in meta or 'puffiness' in meta):
                interpreted.update(('order','puffiness'))
                if has_layer is False:
                    result['metadata_notes'].append({'asset_id':identifier,'reason':'Inactive order/puffiness on observed rigid model; source metadata retained in fixture'})
                else:result['unsupported'].append({'asset_id':identifier,'reason':'Layering metadata needs model evidence'})
            if layered:
                if any(field in meta for field in ('position','rotation','scale')):
                    result['unsupported'].append({'asset_id':identifier,'reason':'Layered accessory adjustments are not supported'})
                interpreted.update(('order','puffiness'))
                order=meta.get('order',len(result['accessories'])+1)
                if type(order) is not int or order<0:raise ValueError('Invalid layered accessory order')
                item.update(IsLayered=True,Order=order)
                if 'puffiness' in meta:
                    puff=float(meta['puffiness'])
                    if not math.isfinite(puff):raise ValueError('Invalid layered accessory puffiness')
                    item['Puffiness']=puff
            result['accessories'].append(item)
        else:result['unsupported'].append({'asset_id':identifier,'asset_type':kind,'reason':'No supported Studio fixture projection'})
        other=set(meta)-interpreted
        if other:result['unsupported'].append({'asset_id':identifier,'reason':'Asset metadata requires separate verification','fields':sorted(other)})
    for key,value in model.get('scales',{}).items():
        if key not in SCALES:raise ValueError('Unknown avatar scale field')
        if isinstance(value,bool):raise ValueError('Invalid scale')
        scalar=float(value)
        if not math.isfinite(scalar) or not 0<=scalar<=3:raise ValueError('Invalid scale')
        result['properties'][SCALES[key]]=scalar
    for key,value in avatar_model.rgb_colors(model).items():
        result['colors'][key[0].upper()+key[1:]]=[int(value[i:i+2],16) for i in (0,2,4)]
    return result


def fixture(model,origin,model_root=None):
    model=avatar_model.canonical(model)
    layering={}
    if model_root is not None:
        for asset in model.get('assets',[]):
            if asset_type(asset) not in ACCESSORIES:continue
            path=Path(model_root)/f'{asset["id"]}.rbxm'
            if not path.exists():continue
            try:rows=read_model(path)
            except ValueError:continue
            handles={r['id'] for r in rows if r['class'] in ('Part','MeshPart') and r['properties'].get('Name')=='Handle'}
            layering[asset['id']]=any(r['class']=='WrapLayer' and r.get('parent') in handles for r in rows)
    full=description(model,layering)
    cases=[{'name':'FullAvatar','description':full,'rigs':['R15','R6']}]
    previews=[];unavailable=[]
    for asset in model.get('assets',[]):
        kind=asset_type(asset)
        if kind not in BODY_TYPES:continue
        isolated={k:copy.deepcopy(model[k]) for k in ('scales','bodyColors') if k in model}
        isolated['assets']=[asset]
        cases.append({'name':f'BodyType{kind}','description':description(isolated),'rigs':['R15','R6']})
        if model_root is not None and kind in (27,28,29,30,31):
            try:
                manifest=describe(Path(model_root)/f'{asset["id"]}.rbxm',kind,'R15')
                if manifest['skinned']:raise ValueError('Skinned body preview is not implemented')
                manifest['asset_id']=asset['id'];previews.append(manifest)
            except (ValueError,OSError) as error:unavailable.append({'asset_id':asset['id'],'reason':str(error)})
    return {'format_version':1,'origin':origin,'avatar_fingerprint':avatar_model.fingerprint(model),
        'source_model':model,'accessory_layering':layering,'cases':cases,'body_previews':previews,'unavailable_previews':unavailable,
        'ownership_asserted':False,'account_writes':False,'proxy_transport_tested':False,'npc_recreations':2}


def recorded_animation_samples(capture):
    """Read public animation IDs, never keys or account credentials."""
    capture=Path(capture)
    own=json.loads((capture/'own-character-candidates.json').read_text())
    report=json.loads((capture/'replication-report.json').read_text())
    rig=live_rig(own,report['own_character_reference'])
    rows=json.loads((capture/'instances-candidates.json').read_text());byref={r['reference']:r for r in rows}
    names={'walk':'WalkAnimation','run':'RunAnimation','jump':'JumpAnimation','idle':'IdleAnimation'}
    found={}
    for row in rows:
        if row['class']!='Animation':continue
        parent=str(byref.get(row.get('parent'),{}).get('name','')).strip("'\"").lower()
        key=names.get(parent)
        if not key:continue
        props={p['name']:p['value'] for p in row['properties']}
        value=props.get('AnimationContent',props.get('AnimationId',''))
        if isinstance(value,dict):value=value.get('uri','')
        match=re.search(r'(?:rbxassetid://|[?&]id=)(\d+)',str(value))
        if match:found.setdefault(key,set()).add(int(match[1]))
    return {rig:{key:min(values) for key,values in found.items()}}


def add_cached_body_cases(data,metadata,model_root):
    """Independent creator-preview fixtures, never account inventory grants."""
    root=Path(model_root);seen={a['id'] for a in data['source_model'].get('assets',[])}
    choices={};unavailable=[]
    for meta in sorted(metadata.values(),key=lambda m:int(m.get('id',0))):
        kind=asset_type(meta);identifier=meta.get('id')
        if kind not in BODY_TYPES or kind in choices or identifier in seen or not (root/f'{identifier}.rbxm').exists():continue
        try:manifest=describe(root/f'{identifier}.rbxm',kind,'R15')
        except (OSError,ValueError) as error:
            unavailable.append({'asset_id':identifier,'asset_type':kind,'reason':str(error)});continue
        # The two head asset categories describe the same slot.
        if BODY_TYPES[kind]=='Head' and any(BODY_TYPES[k]=='Head' for k in choices):continue
        choices[kind]={'id':identifier,'assetType':{'id':kind}}
        isolated={k:copy.deepcopy(data['source_model'][k]) for k in ('scales','bodyColors') if k in data['source_model']}
        isolated['assets']=[choices[kind]]
        rigs=['R15'];unsupported={}
        r6=None
        try:r6=describe(root/f'{identifier}.rbxm',kind,'R6');rigs.append('R6')
        except ValueError as error:unsupported['R6']=str(error)
        data['cases'].append({'name':f'CachedBody{kind}','origin':'cached_model_local_preview',
            'description':description(isolated),'rigs':rigs,'unsupported_rigs':unsupported,
            'body_manifest':manifest,'r6_manifest':r6})
    if choices:
        combined=copy.deepcopy(data['source_model'])
        slots={BODY_TYPES[k] for k in choices}
        combined['assets']=[a for a in combined.get('assets',[]) if BODY_TYPES.get(asset_type(a)) not in slots]+list(choices.values())
        data['cases'].append({'name':'CachedFullBodyCombination','origin':'cached_model_local_preview',
            'description':description(combined,{int(k):v for k,v in data.get('accessory_layering',{}).items()}),'rigs':['R15']})
    data['unavailable_cached_models']=unavailable


def add_rig_adapter_cases(data,model_root=None):
    """Attach rig-adapted cases for R15, R6, Custom AnimationConstraint, and SLIM."""
    from avatar_rig_adapter import build_compatibility_matrix
    matrix=build_compatibility_matrix(data['source_model'],model_root=model_root)
    adapted_cases=[]
    for target,entry in matrix['targets'].items():
        adapted_cases.append({
            'name':f'RigAdapter_{target}',
            'target':target,
            'label':entry['label'],
            'rig':entry['engine_rig'],
            'joint_mode':entry['joint_mode'],
            'requires_initial_spawn_only':entry['requires_initial_spawn_only'],
            'description':entry['description'],
            'omitted_assets':entry['omitted_assets'],
            'omitted_scales':entry['omitted_scales'],
            'r6_manifests':entry['r6_manifests'],
        })
    data['rig_adapter_cases']=adapted_cases
    return data


def _item(parent,cls,referent,name):
    item=ET.SubElement(parent,'Item',{'class':cls,'referent':referent})
    props=ET.SubElement(item,'Properties');ET.SubElement(props,'string',{'name':'Name'}).text=name
    return item,props


def place(data,output):
    root=ET.Element('roblox',{'version':'4'})
    for value in ('null','nil'):ET.SubElement(root,'External').text=value
    workspace,_=_item(root,'Workspace','WORKSPACE','Workspace')
    ground,props=_item(workspace,'Part','GROUND','Baseplate')
    ET.SubElement(props,'bool',{'name':'Anchored'}).text='true'
    size=ET.SubElement(props,'Vector3',{'name':'size'})
    for axis,value in zip(('X','Y','Z'),(512,1,256)):ET.SubElement(size,axis).text=str(value)
    frame=ET.SubElement(props,'CoordinateFrame',{'name':'CFrame'})
    for key,value in [('X',48),('Y',-.5),('Z',0)]+[(f'R{r}{c}',int(r==c)) for r in range(3) for c in range(3)]:ET.SubElement(frame,key).text=str(value)
    storage,_=_item(root,'ReplicatedStorage','STORAGE','ReplicatedStorage')
    value,props=_item(storage,'StringValue','FIXTURE','AvatarBodyFixture')
    ET.SubElement(props,'string',{'name':'Value'}).text=json.dumps(data,separators=(',',':'))
    snapshot_source=ROOT/'studio/AvatarGraphSnapshot.luau'
    if snapshot_source.is_file():
        module,props=_item(storage,'ModuleScript','SNAPSHOT','AvatarGraphSnapshot')
        ET.SubElement(props,'ProtectedString',{'name':'Source'}).text=snapshot_source.read_text(encoding='utf8')
    service,_=_item(root,'ServerScriptService','SCRIPTS','ServerScriptService')
    script,props=_item(service,'Script','TESTS','AvatarBodyTests')
    ET.SubElement(props,'ProtectedString',{'name':'Source'}).text=(ROOT/'studio/AvatarBodyTests.server.luau').read_text(encoding='utf8')
    ET.SubElement(props,'bool',{'name':'Disabled'}).text='false'
    output=Path(output);output.parent.mkdir(parents=True,exist_ok=True)
    ET.ElementTree(root).write(output,encoding='utf-8',xml_declaration=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',required=True,choices=['observed','local'])
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--animation-capture',type=Path,help='Optional recorded animation samples, isolated by observed rig type')
    parser.add_argument('--cached-body-cases',action='store_true',help='Add explicitly labeled independent creator-preview cases from known cached body models')
    parser.add_argument('--all-rigs',action='store_true',help='Add rig-adapted Studio test cases for R15, converted R6, Custom AnimationConstraint, and SLIM initial-spawn')
    parser.add_argument('--inspection-only',action='store_true',help='Run the full R15 source avatar and the retained Korblox comparison only')
    args=parser.parse_args()
    state=json.loads((_data_root()/'local-inventory.json').read_text());uid=str(state['activeUserId'])
    if args.source=='observed':model=state.get('avatarBaselines',{}).get(uid,{}).get('avatarModel')
    else:model=state.get('localAvatars',{}).get(uid)
    if not model:raise SystemExit('No selected source for the active account; no other account is substituted')
    result=fixture(model,'observed_server_avatar' if args.source=='observed' else 'local_preview',_data_root()/'avatar-models')
    if args.animation_capture:result['recorded_animation_samples']=recorded_animation_samples(args.animation_capture)
    if args.cached_body_cases:add_cached_body_cases(result,state.get('metadata',{}),_data_root()/'avatar-models')
    if args.all_rigs:add_rig_adapter_cases(result,_data_root()/'avatar-models')
    if args.inspection_only:
        result['cases']=result['cases'][:1];result['cases'][0]['rigs']=['R15']
    place(result,args.output)
    print(json.dumps({'place':str(args.output),'cases':len(result['cases']),'rig_adapter_cases':len(result.get('rig_adapter_cases',[])),'rigs':sorted({r for c in result['cases'] for r in c['rigs']}),
        'ownership_asserted':False,'proxy_transport_tested':False,'account_writes':False},indent=2))
