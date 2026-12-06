"""Build and structurally verify a client-only accessory replication candidate."""
import argparse
import json
import struct
from pathlib import Path
import numpy as np
from aioquic.buffer import Buffer
from avatar_model import rgb_colors
from body_assets import BODY_TYPES
from read_avatar_model import read_model
from udp_capture import dominant_peer
from decode_game_instances import candidate, DecoderState, BuildReader, decompress_transport_packet
from quaternion_wire import read_rotation as _read_physics_matrix

ROOT=Path(__file__).resolve().parent

from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
ACCESSORY_TYPES={8:1,41:2,42:3,43:4,44:5,45:6,46:7,47:8,
                 57:1,58:3,64:9,65:10,66:11,67:12,68:13,69:14,70:15,71:16,72:17,76:18,77:19}
CLASSIC_CLOTHING={2:('ShirtGraphic','Graphic','TextureContent'),
    11:('Shirt','ShirtTemplate','ShirtTemplateContent'),12:('Pants','PantsTemplate','PantsTemplateContent')}
ANIMATION_TYPES={48:'ClimbAnimation',49:'FallAnimation',50:'IdleAnimation',51:'JumpAnimation',
    52:'RunAnimation',53:'SwimAnimation',54:'WalkAnimation',78:'MoodAnimation'}
BODY_COLOR_PROPS=(('HeadColor3','headColor'),('TorsoColor3','torsoColor'),
    ('LeftArmColor3','leftArmColor'),('RightArmColor3','rightArmColor'),
    ('LeftLegColor3','leftLegColor'),('RightLegColor3','rightLegColor'))
LIMB_COLOR_REGION={
    'Head':'headColor',
    'Torso':'torsoColor','UpperTorso':'torsoColor','LowerTorso':'torsoColor',
    'Left Arm':'leftArmColor','LeftUpperArm':'leftArmColor','LeftLowerArm':'leftArmColor','LeftHand':'leftArmColor',
    'Right Arm':'rightArmColor','RightUpperArm':'rightArmColor','RightLowerArm':'rightArmColor','RightHand':'rightArmColor',
    'Left Leg':'leftLegColor','LeftUpperLeg':'leftLegColor','LeftLowerLeg':'leftLegColor','LeftFoot':'leftLegColor',
    'Right Leg':'rightLegColor','RightUpperLeg':'rightLegColor','RightLowerLeg':'rightLegColor','RightFoot':'rightLegColor'}


def capture_protocol(capture,report=None):
    capture=Path(capture)
    if report is None and (capture/'replication-report.json').exists():
        report=json.loads((capture/'replication-report.json').read_text())
    if isinstance(report,dict) and report.get('replication_protocol') in ('ea_lz4','c3'):
        return report['replication_protocol']
    datagrams=capture/'payloads/datagrams.jsonl'
    if datagrams.is_file():
        for line in datagrams.read_text().splitlines():
            row=json.loads(line)
            if row.get('direction')!='server':continue
            data=Buffer(data=bytes.fromhex(row['data_hex']))
            data.pull_uint_var();data.pull_uint_var();flags=data.pull_uint8()
            if flags:continue
            app=bytes.fromhex(row['data_hex'])[data.tell():]
            try:app=decompress_transport_packet(app)
            except Exception:continue
            if app[:1]==b'\xea':return 'ea_lz4'
            if app[:1]==b'\xc3':return 'c3'
    return 'c3'


def clothing_template(path,class_name,property_name):
    raw=Path(path).read_bytes()
    if raw.startswith(b'<roblox!'):
        models=read_model(path)
        item=next((i for i in models if i['class']==class_name),None)
        if not item:raise ValueError('Clothing model has no expected class')
        value=item['properties'].get(property_name,item['properties'].get(property_name+'Content'))
    else:
        import xml.etree.ElementTree as ET
        if len(raw)>2*1024*1024 or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
            raise ValueError('Unsupported clothing XML')
        root=ET.fromstring(raw)
        item=root.find(f'.//Item[@class="{class_name}"]')
        prop=item.find(f'Properties/Content[@name="{property_name}"]/url') if item is not None else None
        value=prop.text if prop is not None else None
    if not isinstance(value,str) or not value.startswith(('rbxassetid://','http://www.roblox.com/asset/','https://www.roblox.com/asset/')):
        raise ValueError('Clothing template is not a Roblox asset URI')
    return value


def clothing_records(schema,own,root,asset,path,identifier,new_tag=0xc2,protocol=None):
    kind=asset.get('assetType',{}).get('id')
    cls,source,target=CLASSIC_CLOTHING[kind]
    value=clothing_template(path,cls,source)
    descriptor=next(c for c in schema.instances if c.name==cls)
    prop=next(p for p in descriptor.properties if p.name==target)
    if prop.type_id!=61:raise ValueError('Unexpected clothing content wire type')
    # Do not emit the unverified Content property-update encoding that caused
    # error 260. New instances use the separately round-tripped initial format.
    return [make_instance(schema,cls,identifier,root,{target:value,'Name':cls},new_tag=new_tag,protocol=protocol)]


class RecordPayload(bytearray):
    def __init__(self,data):super().__init__(data);self.records=[]
    def __iadd__(self,data):
        self.records.append(bytes(data));return super().__iadd__(data)


def batch_records(records,limit=900,envelope=b'\xc3'):
    batches=[];current=bytearray(envelope)
    for record in records:
        if len(record)+2>limit:raise ValueError('An individual instance record exceeds the receive-side packet budget')
        if len(current)+len(record)+1>limit:
            batches.append(bytes(current)+b'\0');current=bytearray(envelope)
        current.extend(record)
    if len(current)>1 or not batches:batches.append(bytes(current)+b'\0')
    return batches


def varuint(value):
    out=bytearray()
    while value>=128: out.append((value&127)|128); value>>=7
    out.append(value)
    return bytes(out)


def ref(value): return b'\x00' if value is None else b'\x01'+int(value).to_bytes(4,'little')
def string(value):
    data=value.encode(); return varuint(len(data))+data


def cframe(value):
    matrix=np.array(value['rotation']).reshape(3,3)
    axes=np.concatenate([np.eye(3),-np.eye(3)])
    for first in range(6):
        for second in range(6):
            x,y=axes[first],axes[second]
            if abs(float(x@y))>0.01: continue
            rotation=np.stack([x,y,np.cross(x,y)],axis=1)
            if np.max(abs(rotation-matrix))<1e-5:
                return struct.pack('<3f',*value['position'])+bytes([first*6+second+1])
    if not np.isfinite(matrix).all() or np.max(abs(matrix.T@matrix-np.eye(3)))>1e-4 or abs(np.linalg.det(matrix)-1)>1e-4:
        raise ValueError('Accessory rotation is not a finite orthonormal matrix')
    a=matrix
    # Extract xyzw quaternion using the largest eigenvector; this remains stable
    # for the hat's 180-degree rotation, where trace-based division is singular.
    k=np.array([
        [a[0,0]-a[1,1]-a[2,2],a[0,1]+a[1,0],a[0,2]+a[2,0],a[2,1]-a[1,2]],
        [a[0,1]+a[1,0],a[1,1]-a[0,0]-a[2,2],a[1,2]+a[2,1],a[0,2]-a[2,0]],
        [a[0,2]+a[2,0],a[1,2]+a[2,1],a[2,2]-a[0,0]-a[1,1],a[1,0]-a[0,1]],
        [a[2,1]-a[1,2],a[0,2]-a[2,0],a[1,0]-a[0,1],np.trace(a)]])
    _,vectors=np.linalg.eigh(k);quaternion=vectors[:,-1]
    largest=int(np.argmax(abs(quaternion)))
    if quaternion[largest]<0:quaternion=-quaternion
    components=[int(round(float(quaternion[i])*16383*np.sqrt(2))) for i in range(4) if i!=largest]
    first,second,third=[component&0x7fff for component in components]
    packed=struct.pack('>HI',first,(largest<<30)|(second<<15)|third)
    decoded=np.array(_read_physics_matrix(BuildReader(packed))).reshape(3,3)
    if np.max(abs(decoded-matrix))>2e-4:
        raise ValueError('Accessory rotation exceeds quaternion quantization tolerance')
    return struct.pack('<3f',*value['position'])+b'\0'+packed


def attachment_frame(record):
    """Creation records omit properties left at their constructor default."""
    prop=next((p for p in record['properties'] if p['name']=='CFrame'),None)
    if prop is None:
        return cframe({'position':[0,0,0],'rotation':np.eye(3).reshape(-1).tolist()})
    encoded=bytes.fromhex(prop['encoded_hex'])
    if len(encoded)<13:raise ValueError('Captured attachment CFrame is truncated')
    return encoded


def typed(kind,value):
    if isinstance(value,bytes): return value
    if kind==9:return bytes([bool(value)])
    if kind in (10,44):return varuint((int(value)<<1)^(int(value)>>63))
    if kind in (7,34,55):return varuint(int(value))
    if kind==11:return struct.pack('<f',float(value))
    if kind==12:return struct.pack('<d',float(value))
    if kind in (19,22):return struct.pack('<3f',*value)
    if kind==20:return bytes(value)
    if kind==27:return cframe(value)
    if kind==28:return ref(value)
    if kind==2:return string(value)
    if kind==49:
        data=value.encode(); return (bytes([len(data)]) if len(data)<127 else b'\x7f'+varuint(len(data)))+data
    if kind==61:return b'\x01'+string(value) if value else b'\x00'
    raise ValueError(f'Unsupported serialization type {kind}')


def _encode_prop(schema,prop,value):
    if prop.type_id==33 and not isinstance(value,bytes):
        prefixes=[(i,prefix) for i,prefix in enumerate(schema.content_prefixes) if value.startswith(prefix)]
        if not prefixes:raise ValueError(f'Content prefix is not negotiated: {prop.name}')
        prefix_id,prefix=max(prefixes,key=lambda item:len(item[1]))
        return bytes([prefix_id<<1])+string(value[len(prefix):])
    return typed(prop.type_id,value)


def make_instance(schema,class_name,identifier,parent,properties,new_tag=0xc2,protocol=None):
    cls=next(x for x in schema.instances if x.name==class_name)
    fields={p.name:(index,p) for index,p in enumerate(cls.properties)}
    encoded=[]
    for name,value in properties.items():
        if name not in fields: raise ValueError(f'Property missing from schema: {class_name}.{name}')
        index,prop=fields[name]
        wire=_encode_prop(schema,prop,value)
        encoded.append((index,prop.type_id in (28,33,34),wire))
    result=bytes([new_tag])+ref(identifier)+struct.pack('<H',cls.network_id)
    # Reference properties are a distinct engine-validated priority group.
    for priority in (True,False):
        result+=b''.join(bytes([index])+value for index,group,value in sorted(encoded) if group==priority)+b'\xff'
    result+=ref(parent)
    # Check the writer against the independently read decoder and exact boundary.
    cand_protocol=protocol if protocol is not None else ('ea' if new_tag==0xe1 else None)
    record=candidate(result,0,DecoderState(schema=schema),protocol=cand_protocol)
    if record['record_end']!=len(result) or record['class']!=class_name:
        raise ValueError('Accessory record round-trip failed')
    return result


def make_prop_update(schema,instance_id,class_name,prop_name,value,prop_tag=0x0d):
    prop=next(p for p in schema.properties if p.instance_name==class_name and p.name==prop_name)
    if prop.type_id==61:
        raise ValueError(f'Content property updates are unverified and disabled to prevent Error 260: {class_name}.{prop_name}')
    return bytes([prop_tag])+ref(instance_id)+struct.pack('<H',prop.network_id)+b'\x01'+_encode_prop(schema,prop,value)


def make_delete_instance(instance_id,delete_tag=0x64):
    return bytes([delete_tag])+ref(instance_id)


def _hex_rgb(value):
    return int(value[0:2],16),int(value[2:4],16),int(value[4:6],16)


def equipped_emote_records(schema,own,emotes,prop_tag=0x0d):
    """Serialize the two observed HumanoidDescription emote string properties."""
    humanoids={item['reference'] for item in own if item['class']=='Humanoid'}
    description=next((item for item in own if item['class']=='HumanoidDescription'
                      and item['parent'] in humanoids),None)
    if description is None:raise ValueError('Character HumanoidDescription missing for emotes')
    if not isinstance(emotes,list) or len(emotes)>8:raise ValueError('Invalid equipped emote list')
    selected=[];slots=set();names=set()
    for item in sorted(emotes,key=lambda item:item['position']):
        slot=item['position'];asset=item['assetId']
        if type(slot)!=int or not 1<=slot<=8 or slot in slots or type(asset)!=int or asset<=0:
            raise ValueError('Invalid equipped emote slot or asset')
        name=item.get('assetName',f'Emote {asset}')
        # The observed internal format uses ^ and backslash as delimiters.
        # Bound names so eight emotes fit within the receive-side record budget.
        if not isinstance(name,str) or not name or any(c in name for c in '^\\\0') or len(name.encode())>64 or name in names:
            name=f'Emote {asset} slot {slot}'
        slots.add(slot);names.add(name)
        selected.append({'position':slot,'assetId':asset,'assetName':name})
    values={
        'EmotesDataInternal':''.join(f'{e["assetName"]}^{e["assetId"]}^\\' for e in sorted(selected,key=lambda e:e['assetName'])),
        'EquippedEmotesDataInternal':''.join(f'{e["position"]}^{e["assetName"]}\\' for e in selected)}
    records=[]
    for name,value in values.items():
        prop=next(p for p in schema.properties if p.instance_name=='HumanoidDescription' and p.name==name)
        if prop.type_id!=2:raise ValueError('Unexpected emote property wire type')
        records.append(bytes([prop_tag])+ref(description['instance_id'])+struct.pack('<H',prop.network_id)+b'\x01'+string(value))
    return records,selected


def _find_companion_character(all_instances,own,root_ref,saved):
    from body_assets import classify_rig
    uid=saved.get('activeUserId')
    if not uid:
        for item in all_instances:
            if item.get('class')!='Player':continue
            props={p['name']:p.get('value') for p in item.get('properties',())}
            if props.get('Character')==root_ref and str(props.get('UserId','')).isdigit():
                uid=int(props['UserId']);break
    if not uid:return None,None,None
    expected=f'user_{uid}'
    model=next((item for item in all_instances if item.get('class')=='Model'
                and item.get('reference')!=root_ref
                and (item.get('name') or '').strip("'\"")==expected),None)
    if model is None:return None,None,None
    comp_ref=model['reference']
    by_parent={}
    for item in all_instances:
        by_parent.setdefault(item.get('parent'),[]).append(item)
    comp_own=[];pending=[comp_ref];seen={comp_ref}
    while pending:
        cur=pending.pop()
        for child in by_parent.get(cur,()):
            comp_own.append(child)
            cref=child['reference']
            if cref not in seen:
                seen.add(cref);pending.append(cref)
    info=classify_rig(comp_own,comp_ref)
    if info['rig_type'] not in ('R15','R6'):return None,None,None
    return comp_ref,comp_own,info


def _present_accessory_ids(target_own,target_root_ref):
    """A description is a request, not proof of a physical Accessory instance."""
    physical={item['reference']:item for item in target_own
              if item['class']=='Accessory' and item.get('parent')==target_root_ref}
    present=set()
    for item in physical.values():
        for prop in item.get('properties',()):
            if prop['name']=='SourceAssetId' and str(prop.get('value','')).isdigit():
                aid=int(prop['value'])
                if aid>0:present.add(aid)
    for item in target_own:
        if item['class']!='AccessoryDescription':continue
        props={p['name']:p.get('value') for p in item.get('properties',())}
        instance=str(props.get('Instance','')).split()
        if instance and instance[0] in physical and str(props.get('AssetId','')).isdigit():
            aid=int(props['AssetId'])
            if aid>0:present.add(aid)
    return present


def _removed_accessories_for(target_own,target_root_ref,selected_ids,replace_server):
    removed=[]
    unlinked_present=set()
    if not replace_server:return removed,unlinked_present
    linked_desc={}
    for desc_item in target_own:
        if desc_item['class']!='AccessoryDescription':continue
        aid_prop=next((p for p in desc_item['properties'] if p['name']=='AssetId'),None)
        if not aid_prop or not str(aid_prop.get('value','')).isdigit():continue
        aid=int(aid_prop['value'])
        inst_prop=next((p for p in desc_item['properties'] if p['name']=='Instance'),None)
        if inst_prop and isinstance(inst_prop.get('value'),str) and inst_prop['value'].startswith('p:0x'):
            linked_desc[inst_prop['value'].split()[0]]=aid
        else:unlinked_present.add(aid)
    clear_unlinked=bool(unlinked_present-selected_ids)
    for acc in target_own:
        if acc['class']!='Accessory' or acc['parent']!=target_root_ref:continue
        src_prop=next((p for p in acc['properties'] if p['name']=='SourceAssetId'),None)
        acc_aid=linked_desc.get(acc['reference'])
        if acc_aid is None and src_prop is not None and str(src_prop.get('value','')).lstrip('-').isdigit():
            val=int(src_prop['value'])
            if val>0:acc_aid=val
        if acc_aid is not None:
            if acc_aid not in selected_ids:removed.append(acc)
        elif clear_unlinked:
            removed.append(acc)
    return removed,(unlinked_present if clear_unlinked else set())


def _apply_clothing_and_colors(schema,target_own,target_root_ref,target_root_int,avatar,selected_classic,replace_server,clothing_enabled,new_tag,prop_tag,delete_tag,cand_protocol,next_id,payload,recreate_body_colors=False,identifiers=None):
    removed_clothing=[];added_clothing=[];updated_body_colors=[]
    if clothing_enabled:
        existing_classic=[item for item in target_own if item['parent']==target_root_ref and item['class'] in ('Shirt','Pants','ShirtGraphic')]
        if replace_server:
            for item in existing_classic:
                payload+=make_delete_instance(item['instance_id'],delete_tag=delete_tag)
                removed_clothing.append({'class':item['class'],'reference':item['reference']})
        for asset,model_path,cls,_tpl in selected_classic:
            records=clothing_records(schema,target_own,target_root_int,asset,model_path,next_id,new_tag=new_tag,protocol=cand_protocol)
            if identifiers is not None:
                if next_id in identifiers:raise ValueError('Instance ID collision')
                identifiers.add(next_id)
            next_id+=1
            for record in records:payload+=record
            added_clothing.append({'asset_id':asset['id'],'asset_type':asset['assetType']['id'],
                                   'instance_id':next_id-1,'class':cls})
    if replace_server:
        colors=rgb_colors(avatar)
        if colors:
            body_colors_inst=next((item for item in target_own if item['class']=='BodyColors' and item['parent']==target_root_ref),None)
            if body_colors_inst is not None and recreate_body_colors:
                bc_schema_cls=next((c for c in schema.instances if c.name=='BodyColors'),None)
                bc_schema_props={p.name for p in bc_schema_cls.properties} if bc_schema_cls else set()
                bc_props={}
                for prop_name,color_key in BODY_COLOR_PROPS:
                    hex_val=colors.get(color_key)
                    if not hex_val or prop_name not in bc_schema_props:continue
                    rgb=_hex_rgb(hex_val)
                    bc_props[prop_name]=[c/255.0 for c in rgb]
                    updated_body_colors.append({'target':'BodyColors','property':prop_name,'hex':hex_val})
                if bc_props:
                    if 'Name' in bc_schema_props:bc_props['Name']='Body Colors'
                    payload+=make_delete_instance(body_colors_inst['instance_id'],delete_tag=delete_tag)
                    new_bc_id=next_id;next_id+=1
                    if identifiers is not None:
                        if new_bc_id in identifiers:raise ValueError('Instance ID collision')
                        identifiers.add(new_bc_id)
                    payload+=make_instance(schema,'BodyColors',new_bc_id,target_root_int,bc_props,new_tag=new_tag,protocol=cand_protocol)
            elif body_colors_inst is not None:
                bc_props={p['name']:p for p in body_colors_inst['properties']}
                for prop_name,color_key in BODY_COLOR_PROPS:
                    hex_val=colors.get(color_key)
                    if not hex_val:continue
                    rgb=_hex_rgb(hex_val)
                    cur=bc_props.get(prop_name,{}).get('encoded_hex','')
                    if len(cur)==24 and tuple(round(c*255) for c in struct.unpack('<3f',bytes.fromhex(cur)))==rgb:
                        continue
                    payload+=make_prop_update(schema,body_colors_inst['instance_id'],'BodyColors',prop_name,[c/255.0 for c in rgb],prop_tag=prop_tag)
                    updated_body_colors.append({'target':'BodyColors','property':prop_name,'hex':hex_val})
            for item in target_own:
                if item['parent']!=target_root_ref or item['class'] not in ('Part','MeshPart'):continue
                region=LIMB_COLOR_REGION.get((item.get('name') or '').strip("'\""))
                hex_val=colors.get(region) if region else None
                if not hex_val:continue
                rgb=_hex_rgb(hex_val)
                cur=next((p.get('encoded_hex','') for p in item['properties'] if p['name']=='Color3uint8'),'')
                if len(cur)==6 and tuple(bytes.fromhex(cur))==rgb:
                    continue
                payload+=make_prop_update(schema,item['instance_id'],item['class'],'Color3uint8',bytes(rgb),prop_tag=prop_tag)
                updated_body_colors.append({'target':(item.get('name') or '').strip("'\""),'property':'Color3uint8','hex':hex_val})
    return next_id,removed_clothing,added_clothing,updated_body_colors


def _root_world_position(root_item):
    if not isinstance(root_item,dict):
        return [0.0,0.0,0.0]
    pivot=next((p.get('value','') for p in root_item.get('properties',()) if p.get('name')=='WorldPivotData'),'')
    if isinstance(pivot,str) and 'PositionLE=(' in pivot:
        part=pivot.split('PositionLE=(',1)[1].split(')',1)[0]
        coords=[float(x.strip()) for x in part.split(',')]
        if len(coords)==3:
            return coords
    return [0.0,0.0,0.0]


def _slim_primary_mounts(own,root_ref,companion_own,companion_ref):
    """Bind rigid cosmetics to the captured PrimaryPart using companion socket frames.

    SLIM can omit limb instances while still supplying a real PrimaryPart
    reference. This fallback follows that part, not individual limb animation.
    Never infer instance IDs or invent a rig when these inputs are missing.
    """
    if not companion_own:return {}
    from body_0749 import _parse_cframe, _prop_map, _cf_matrix
    root=next((r for r in own if r['reference']==root_ref),None)
    primary=next((p.get('value') for p in (root or {}).get('properties',()) if p['name']=='PrimaryPart'),None)
    if not isinstance(primary,str) or not primary.startswith('p:0x'):return {}
    primary=primary.split()[0]
    try:primary_id=int(primary.split('0x')[1],16)
    except ValueError:return {}
    if primary_id<=0:return {}
    parts={r['reference']:r for r in companion_own
           if r['class'] in ('Part','MeshPart') and r.get('parent')==companion_ref}
    roots=[r for r in parts.values() if (r.get('name') or '').strip("'\"")=='HumanoidRootPart']
    if len(roots)!=1:return {}
    root_frame=_parse_cframe(_prop_map(roots[0]))
    # Imported companion roots can be flipped while their visible bind pose
    # is upright. The live Humanoid PrimaryPart uses the body's upright axes.
    # Use the torso basis and the root's position rather than that hidden flip.
    torsos=[r for r in parts.values() if (r.get('name') or '').strip("'\"") in ('LowerTorso','Torso')]
    if len(torsos)==1:
        root_frame['rotation']=_parse_cframe(_prop_map(torsos[0]))['rotation']
    inverse_root=np.linalg.inv(_cf_matrix(root_frame))
    mounts={}
    for attachment in companion_own:
        if attachment['class']!='Attachment' or attachment.get('parent') not in parts:continue
        name=(attachment.get('name') or '').strip("'\"")
        if not name or name.endswith('RigAttachment'):continue
        part=parts[attachment['parent']]
        frame=inverse_root@_cf_matrix(_parse_cframe(_prop_map(part)))@_cf_matrix(_parse_cframe(_prop_map(attachment)))
        if not np.isfinite(frame).all():raise ValueError('Non-finite companion accessory socket')
        if name in mounts:raise ValueError('Ambiguous companion accessory socket: '+name)
        mounts[name]={'part':{'reference':primary,'instance_id':primary_id,'name':"'PrimaryPart'",'properties':[]},
                      'frame':{'position':frame[:3,3].tolist(),'rotation':frame[:3,:3].reshape(-1).tolist()}}
    return mounts


def _append_physical_accessories(schema,target_own,target_root_ref,target_root_int,avatar,acc_assets,socket_attachments,identifiers,next_id,new_tag,cand_protocol,payload,primary_mounts=None):
    if not acc_assets:
        return next_id,[]
    by_ref={item['reference']:item for item in target_own}
    root_pos=_root_world_position(by_ref.get(target_root_ref))
    added=[]
    from body_0749 import surface_appearance_properties
    wrap_cls=next((c for c in schema.instances if c.name=='WrapLayer'),None)
    wrap_schema={p.name for p in wrap_cls.properties} if wrap_cls else set()
    acc_cls=next((c for c in schema.instances if c.name=='Accessory'),None)
    acc_schema={p.name for p in acc_cls.properties} if acc_cls else set()
    for asset in acc_assets:
        models=read_model(_data_root()/f'avatar-models/{asset["id"]}.rbxm')
        handle=next(item for item in models if item['class'] in ('Part','MeshPart') and item['properties'].get('Name')=='Handle')
        attachment=next(item for item in models if item['class']=='Attachment' and item.get('parent')==handle['id'])
        mesh=next((item for item in models if item['class']=='SpecialMesh' and item.get('parent')==handle['id']),None)
        layers=[item for item in models if item['class']=='WrapLayer' and item.get('parent')==handle['id']]
        surfaces=[mapped for item in models if item['class']=='SurfaceAppearance' and item.get('parent')==handle['id']
                  for mapped in [surface_appearance_properties(schema,item['properties'])] if mapped is not None]
        accessory=next(item for item in models if item['class']=='Accessory')
        match=next((item for item in target_own if item['class']=='Attachment'
                    and (item['name'] or '').strip("'")==attachment['properties']['Name']
                    and by_ref.get(item['parent'],{}).get('class') in ('Part','MeshPart')
                    and by_ref.get(item['parent'],{}).get('parent')==target_root_ref),None)
        att_name=attachment['properties']['Name']
        # A replacement head/body can introduce sockets absent from the old
        # server mesh. Its validated local socket is sufficient for a Weld;
        # requiring an old Attachment discards otherwise compatible accessories.
        replacement_mount=None
        if match is None:
            replacement_mount=next((item for item in target_own
                if item['class'] in ('Part','MeshPart') and item.get('parent')==target_root_ref
                and att_name in socket_attachments.get((item.get('name') or '').strip("'\""),{})),None)
        primary_mount=(primary_mounts or {}).get(att_name)
        if match is None and replacement_mount is None and primary_mount is None:
            raise ValueError(f'Character attachment missing: {att_name}')
        if match is not None:
            mount=by_ref[match['parent']]
        else:
            mount=replacement_mount
        if mount is not None:
            mount_name=(mount.get('name') or '').strip("'\"")
            if mount_name in socket_attachments and att_name in socket_attachments[mount_name]:
                socket_cf=cframe(socket_attachments[mount_name][att_name])
            else:
                socket_cf=attachment_frame(match)
            mount_cf=next((prop for prop in mount['properties'] if prop['name']=='CFrame'),None)
            position=list(struct.unpack('<3f',bytes.fromhex(mount_cf['encoded_hex'])[:12])) if mount_cf else root_pos
        else:
            if layers or asset['assetType']['id'] in range(64,73):
                raise ValueError('Layered accessories require a limb socket; PrimaryPart fallback is rigid-only')
            mount=primary_mount['part'];socket_cf=cframe(primary_mount['frame']);position=list(root_pos)
        head_socket=att_name in ('HairAttachment','HatAttachment','FaceCenterAttachment','FaceFrontAttachment')
        scale=float(avatar.get('scales',{}).get('head',1)) if head_socket else 1
        if not np.isfinite(scale) or scale<=0:raise ValueError('Invalid accessory head scale')
        record_count=4+bool(mesh)+len(layers)+len(surfaces)
        ids=list(range(next_id,next_id+record_count));next_id+=record_count
        acc_id,handle_id,attach_id,weld_id=ids[:4]
        extras=iter(ids[4:])
        mesh_id=next(extras) if mesh else None
        if identifiers.intersection(ids):raise ValueError('Instance ID collision')
        identifiers.update(ids)
        kind=ACCESSORY_TYPES[asset['assetType']['id']]
        asset_cf=attachment['properties']['CFrame']
        asset_cf={'position':[x*scale for x in asset_cf['position']],'rotation':asset_cf['rotation']}
        acc_props={'AccessoryType':kind,'Name':accessory['properties']['Name'],
                   'SourceAssetId':asset['id'],'numExpectedDirectChildren':1}
        if 'AttachmentPoint' in acc_schema:
            acc_props['AttachmentPoint']=asset_cf
        if 'BackendAccoutrementState' in acc_schema:
            acc_props['BackendAccoutrementState']=4
        payload+=make_instance(schema,'Accessory',acc_id,target_root_int,acc_props,new_tag=new_tag,protocol=cand_protocol)
        part_props={'Anchored':False,
            'CanCollide':False,'CanQuery':False,'CanTouch':False,'Massless':True,'RootPriority':-127,
            'CFrame':{'position':position,'rotation':np.eye(3).reshape(-1).tolist()},
            'size':[x*scale for x in handle['properties']['size']],'Color3uint8':[255,255,255],
            'Name':'Handle','numExpectedDirectChildren':2+bool(mesh)+len(layers)+len(surfaces)}
        # Asset tint, transparency and material are part of the appearance.
        # Replacing every Handle with opaque white loses hair shades, neon and
        # transparent details even when its mesh and texture load correctly.
        handle_schema={p.name for cls in schema.instances if cls.name==handle['class'] for p in cls.properties}
        for key in ('Color3uint8','Transparency','Reflectance','Material'):
            if key in handle['properties'] and key in handle_schema:
                part_props[key]=handle['properties'][key]
        if handle['class']=='MeshPart':
            hp=handle['properties']
            part_props.update({'MeshContent':hp.get('MeshId',hp.get('MeshContent')) or '',
                'TextureContent':hp.get('TextureID',hp.get('TextureId',hp.get('TextureContent',''))) or '',
                'InitialSize':hp.get('InitialSize',hp['size']),'JointOffset':hp.get('JointOffset',[0,0,0]),
                'HasJointOffset':hp.get('HasJointOffset',False),'HasSkinnedMesh':hp.get('HasSkinnedMesh',False),
                'DoubleSided':hp.get('DoubleSided',False),'RenderFidelityReplicate':hp.get('RenderFidelity',0)})
        payload+=make_instance(schema,handle['class'],handle_id,acc_id,part_props,new_tag=new_tag,protocol=cand_protocol)
        if mesh:
            mesh_props=mesh['properties']
            mesh_uri=mesh_props.get('MeshId',mesh_props.get('MeshContent'))
            texture_uri=mesh_props.get('TextureId',mesh_props.get('TextureID',mesh_props.get('TextureContent',''))) or ''
            if not isinstance(mesh_uri,str) or not mesh_uri:
                raise ValueError('Accessory mesh must contain a URI')
            if not isinstance(texture_uri,str):
                raise ValueError('Object-backed accessory texture is unsupported')
            payload+=make_instance(schema,'SpecialMesh',mesh_id,handle_id,{'MeshType':5,
                'MeshContent':mesh_uri,'TextureContent':texture_uri,
                'Scale':[x*scale for x in mesh_props['Scale']],'Offset':mesh_props['Offset'],
                'VertexColor':mesh_props['VertexColor'],'Name':'SpecialMesh'},new_tag=new_tag,protocol=cand_protocol)
        payload+=make_instance(schema,'Attachment',attach_id,handle_id,
            {'CFrame':asset_cf,'Name':att_name},new_tag=new_tag,protocol=cand_protocol)
        payload+=make_instance(schema,'Weld',weld_id,handle_id,{'Part0':handle_id,
            'Part1':mount['instance_id'],'C0':asset_cf,'C1':socket_cf,
            'Enabled':True,'Name':'AccessoryWeld'},new_tag=new_tag,protocol=cand_protocol)
        for layer in layers:
            lp=layer['properties']
            names={'AutoSkin','BindOffset','CageMeshContent','CageOrigin','Enabled','ImportOrigin',
                   'NonUniformScaleContent','Order','Puffiness','ReferenceMeshContent','ReferenceOrigin',
                   'RotateUniformScaleContent','ShrinkFactor','TargetShaping','UniformScaleContent','Name'}
            mapped={name:value for name,value in lp.items() if name in names and name in wrap_schema and (value!='' or name=='Name')}
            for source,target in [('CageMeshId','CageMeshContent'),('ReferenceMeshId','ReferenceMeshContent'),
                                  ('RotateScaleDeformationMap','RotateUniformScaleContent'),
                                  ('ScaleOnlyDeformationMap','NonUniformScaleContent'),
                                  ('TemporaryCageMeshContent','TemporaryCageMeshId'),
                                  ('TemporaryReferenceMeshContent','TemporaryReferenceId')]:
                if lp.get(source) and target in wrap_schema and target not in mapped:mapped[target]=lp[source]
            hsr=lp.get('HSRAssetId') or lp.get('HSRContent')
            if hsr:mapped['HSRAssetId']=hsr
            mapped['Order']=int(asset.get('meta',{}).get('order',lp.get('Order',1)))
            payload+=make_instance(schema,'WrapLayer',next(extras),handle_id,mapped,new_tag=new_tag,protocol=cand_protocol)
        for mapped in surfaces:
            payload+=make_instance(schema,'SurfaceAppearance',next(extras),handle_id,mapped,new_tag=new_tag,protocol=cand_protocol)
        added.append({'asset_id':asset['id'],'name':asset.get('name'),'attachment':att_name,
                      'instance_ids':ids,'model_type':handle['class'],'layered':bool(layers),
                      'mount_reference':mount['reference'],
                      'mount_mode':'primary_part_relative' if match is None and replacement_mount is None else 'limb_socket'})
    return next_id,added


def build(capture,avatar_override=None,write_output=True,defer_missing_models=False,clothing_mode=None,return_plan=False,body_preview_mode=None,allow_server_body_fallback=False,replace_server_appearance=None,live_body_mode=None,live_socket_snapshot=None):
    if body_preview_mode not in (None,'rigid-r15','r6-character-mesh'):raise ValueError('Unknown body preview mode')
    if live_body_mode not in (None,'r15-0749'):raise ValueError('Unknown live body mode')
    if body_preview_mode and live_body_mode:raise ValueError('Cannot combine offline body preview and live body modes')
    if body_preview_mode and write_output:
        raise ValueError('Body preview plans are offline only; use write_output=False')
    capture=Path(capture)
    state=DecoderState(); state.load_schema(capture/'network-schema.json')
    own=json.loads((capture/'own-character-candidates.json').read_text())
    report=json.loads((capture/'replication-report.json').read_text())
    if not report['own_character_reference']:raise ValueError('Own character was not identified')
    root_ref=report['own_character_reference']
    native_sockets={}
    native_new_generation=False
    if live_socket_snapshot is not None:
        from live_accessory_mounts import merge_native_parts,current_character_rows,reference
        current_ref=reference(live_socket_snapshot['character_id'])
        if current_ref!=root_ref:
            if (not live_socket_snapshot.get('scope_verified') or
                live_socket_snapshot.get('capture_character_reference')!=root_ref or
                live_socket_snapshot.get('source_capture')!=str(capture.resolve())):
                raise ValueError('Unverified current character generation')
            own=current_character_rows(live_socket_snapshot)
            root_ref=current_ref;report={**report,'own_character_reference':root_ref}
            native_new_generation=True
        own=merge_native_parts(own,root_ref,live_socket_snapshot)
        native_sockets={name:dict(sockets) for name,sockets in live_socket_snapshot['part_sockets'].items()
                        if name!='HumanoidRootPart'}
    from body_assets import classify_rig
    server_rig_info=classify_rig(own,root_ref)
    root=int(root_ref.split('0x')[1],16)
    protocol=capture_protocol(capture,report)
    envelope_tag=b'\xea' if protocol=='ea_lz4' else b'\xc3'
    cand_protocol='ea' if protocol=='ea_lz4' else None
    new_tag=0xe1 if protocol=='ea_lz4' else 0xc2
    prop_tag=0xe7 if protocol=='ea_lz4' else 0x0d
    delete_tag=0x64
    if live_socket_snapshot is not None and server_rig_info['rig_type'] in ('R6','R15'):
        from live_accessory_mounts import compact_capture_rows
        all_instances=compact_capture_rows(capture,report)
    else:all_instances=json.loads((capture/'instances-candidates.json').read_text())
    identifiers={item['instance_id'] for item in all_instances}
    prior_session_plan={}
    if live_socket_snapshot is not None:
        identifiers.update(live_socket_snapshot.get('observed_ids',()))
        try:
            old=json.loads((_data_root()/'game-skin-plan.json').read_text())
            if (Path(old.get('source_capture','')).resolve()==capture.resolve() and
                not str(old.get('execution_scope','')).startswith('offline')):
                prior_session_plan=old
                identifiers.update((old.get('runtime_details') or {}).get('instance_ids',()))
                identifiers.update(identifier for a in old.get('added_accessories',[]) for identifier in a['instance_ids'])
        except (OSError,ValueError):pass
    next_id=max(identifiers)+1000000
    if next_id>=0x70000000:raise ValueError('Receive-side instance ID allocation exhausted')
    saved=json.loads((_data_root()/'local-inventory.json').read_text())
    if avatar_override is not None:
        avatar=avatar_override;avatar_source='explicit_override'
    else:
        uid=str(saved.get('activeUserId'))
        avatar=saved.get('localAvatars',{}).get(uid)
        avatar_source='local_selection'
        if avatar is None:
            avatar=saved.get('avatarBaselines',{}).get(uid,{}).get('avatarModel')
            avatar_source='observed_server_avatar'
        if not isinstance(avatar,dict) or not isinstance(avatar.get('assets'),list):
            raise ValueError('Waiting for a complete selected or observed avatar model for this account')
    replace_server=(avatar_source=='local_selection') if replace_server_appearance is None else bool(replace_server_appearance)
    humanoids={item['reference'] for item in own if item['class']=='Humanoid'}
    description=next((item for item in own if item['class']=='HumanoidDescription'
                      and item['parent'] in humanoids),None)
    present=_present_accessory_ids(own,root_ref)
    described={int(prop['value']) for item in own if item['class']=='AccessoryDescription'
               for prop in item['properties'] if prop['name']=='AssetId'}
    for item in own:
        if item['class'] not in ('HumanoidDescription','BodyPartDescription'):continue
        for prop in item['properties']:
            value=prop.get('value')
            if isinstance(value,str) and value.isdigit():described.add(int(value))
    # Native live decoding rejected the experimental clothing property update.
    # Keep it disabled until its wire format has independent live validation.
    if clothing_mode not in (None,'isolated-new-instances'):raise ValueError('Unknown clothing test mode')
    clothing_enabled=clothing_mode=='isolated-new-instances'
    selected_ids={int(item['id']) for item in avatar['assets'] if isinstance(item,dict) and 'id' in item}
    handled_types=set(ACCESSORY_TYPES)|(set(CLASSIC_CLOTHING) if clothing_enabled else set())|(set(ANIMATION_TYPES) if description is not None else set())
    if allow_server_body_fallback and not body_preview_mode and not live_body_mode:
        handled_types|=set(BODY_TYPES)
    unsupported=[{'asset_id':item['id'],'name':item.get('name'),'asset_type':item.get('assetType',{}).get('id'),
                  'reason':'Selected asset type does not have a game-side serializer yet'}
                 for item in avatar['assets'] if item['id'] not in described and item.get('assetType',{}).get('id') not in handled_types]
    omitted_body=[{'asset_id':item['id'],'name':item.get('name'),'asset_type':item.get('assetType',{}).get('id'),
                   'reason':'Retaining server character body rig; offline body preview is disabled for live sessions'}
                  for item in avatar['assets'] if allow_server_body_fallback and not body_preview_mode and not live_body_mode
                  and item['id'] not in described and item.get('assetType',{}).get('id') in BODY_TYPES]
    body_records=[];body_rollback=[];added_body=[];body_report=None;replaced_body=[];socket_attachments={};missing_body_models=[];live_body_rig_adapted=None
    native_details=None;native_runtime_details=None;native_details_reused=False
    slim_mode=False;slim_accessories=[];companion_ref=None;companion_own=None;companion_rig=None;companion_body_records=[];companion_socket_atts={}
    if live_body_mode=='r15-0749':
        from body_assets import asset_type, describe as describe_body_asset
        from body_0749 import construct_0749_r15_body, construct_0749_r6_body, construct_0749_slim_description
        body_assets=[a for a in avatar['assets'] if asset_type(a) in BODY_TYPES]
        pending=[a for a in body_assets if a['id'] not in described]
        missing_body_models=[a['id'] for a in pending if not (_data_root()/f'avatar-models/{a["id"]}.rbxm').exists()]
        target_rig=server_rig_info['rig_type']
        if live_socket_snapshot is not None and target_rig in ('R6','R15') and not (missing_body_models and defer_missing_models):
            from live_accessory_mounts import compile_details,detail_records
            native_details=compile_details(avatar,_data_root()/'avatar-models',live_socket_snapshot)
            previous_runtime=prior_session_plan if prior_session_plan.get('character_reference')==root_ref else {}
            # Reuse the respawn renderer from the first plan, so there is one
            # body model, aligned to actual limbs, with no animation-joint edits.
            body_records,native_runtime_details,next_id=detail_records(
                previous_runtime,live_socket_snapshot,avatar,state.schema,native_details,next_id,include_native_clothing=False)
            native_details_reused=not body_records and bool(native_runtime_details.get('instance_ids'))
            replaced_body=list(native_runtime_details['items'])
            if not native_details_reused and any(x.get('part_name')=='Head' for x in replaced_body):
                head_refs={row['reference'] for row in own if row.get('parent')==root_ref and row['class'] in ('Part','MeshPart') and (row.get('name') or '').strip("'\"")=='Head'}
                for row in own:
                    if row.get('class')=='Decal' and row.get('parent') in head_refs:
                        body_records.append(make_delete_instance(row['instance_id'],delete_tag=delete_tag))
            socket_attachments=native_details['sockets']
            failures={a['asset_id']:a['reason'] for a in native_details['unsupported']}
            handled={a['id'] for a in body_assets}-failures.keys()
            unsupported=[a for a in unsupported if a['asset_id'] not in handled]
            for item in unsupported:
                if item['asset_id'] in failures:item['reason']=failures[item['asset_id']]
            if avatar.get('playerAvatarType',target_rig)!=target_rig:
                live_body_rig_adapted={'from':avatar['playerAvatarType'],'to':target_rig}
        elif target_rig=='SlimShell':
            try:
                if protocol!='ea_lz4':raise ValueError(f'0.749 live Slim replacement requires ea_lz4 replication, got {protocol}')
                body_records,replaced_body,slim_accessories,next_id=construct_0749_slim_description(
                    state.schema,own,root_ref,avatar,next_id,
                    make_instance,make_prop_update,
                    lambda inst_id: make_delete_instance(inst_id,delete_tag=delete_tag),
                    ACCESSORY_TYPES,replace_server=replace_server)
                slim_mode=True
                missing_body_models=[]
                handled_slim_ids={a['asset_id'] for a in replaced_body}|{a['asset_id'] for a in slim_accessories}
                unsupported=[a for a in unsupported if a['asset_id'] not in handled_slim_ids]
            except (ValueError,FileNotFoundError,KeyError,StopIteration) as error:
                reason=type(error).__name__+': '+str(error)
                for item in unsupported:
                    if item['asset_type'] in BODY_TYPES:item['reason']=reason
            if slim_mode:
                companion_ref,companion_own,companion_rig=_find_companion_character(all_instances,own,root_ref,saved)
                if companion_ref and companion_rig and companion_own:
                    comp_missing_body=[a['id'] for a in body_assets if not (_data_root()/f'avatar-models/{a["id"]}.rbxm').exists()]
                    if not comp_missing_body and body_assets:
                        comp_target=companion_rig['rig_type']
                        comp_source=avatar.get('playerAvatarType',comp_target)
                        try:
                            if comp_target=='R15':
                                compat_comp=[]
                                for asset in body_assets:
                                    try:
                                        describe_body_asset(_data_root()/f'avatar-models/{asset["id"]}.rbxm',asset_type(asset),'R15')
                                        compat_comp.append(asset)
                                    except (ValueError,FileNotFoundError,KeyError):
                                        pass
                                if compat_comp:
                                    comp_sel={**avatar,'playerAvatarType':'R15','assets':[a for a in avatar['assets'] if asset_type(a) not in BODY_TYPES]+compat_comp}
                                    companion_body_records,_comp_repl,companion_socket_atts,next_id=construct_0749_r15_body(
                                        state.schema,companion_own,companion_ref,comp_sel,
                                        _data_root()/'avatar-models',next_id,make_instance,make_prop_update)
                            elif comp_target=='R6':
                                compat_comp=[]
                                for asset in body_assets:
                                    k=asset_type(asset)
                                    if k in (17,79):
                                        try:
                                            hm=describe_body_asset(_data_root()/f'avatar-models/{asset["id"]}.rbxm',k,'R15')
                                            if len(hm.get('parts',()))==1 and hm['parts'][0]['name']=='Head':compat_comp.append(asset)
                                        except (ValueError,FileNotFoundError,KeyError):pass
                                    else:
                                        try:
                                            describe_body_asset(_data_root()/f'avatar-models/{asset["id"]}.rbxm',k,'R6',allow_empty_r6=True)
                                            compat_comp.append(asset)
                                        except (ValueError,FileNotFoundError,KeyError):pass
                                comp_sel={**avatar,'playerAvatarType':'R6','assets':[a for a in avatar['assets'] if asset_type(a) not in BODY_TYPES]+compat_comp}
                                companion_body_records,_comp_repl,companion_socket_atts,next_id=construct_0749_r6_body(
                                    state.schema,companion_own,companion_ref,comp_sel,
                                    _data_root()/'avatar-models',next_id,make_instance,
                                    make_delete_instance=lambda inst_id: make_delete_instance(inst_id,delete_tag=delete_tag),
                                    replace_server=replace_server,make_prop_update=make_prop_update)
                        except (ValueError,FileNotFoundError,KeyError,StopIteration):
                            companion_body_records=[];companion_socket_atts={}
        elif target_rig=='R6' and not (missing_body_models and defer_missing_models):
            try:
                if protocol!='ea_lz4':raise ValueError(f'0.749 live body replacement requires ea_lz4 replication, got {protocol}')
                source_rig=avatar.get('playerAvatarType','R6')
                compatible_pending=list(pending)
                if source_rig!='R6':
                    compatible_pending=[]
                    for asset in pending:
                        kind=asset_type(asset)
                        if kind in (17,79):
                            try:
                                head_manifest=describe_body_asset(_data_root()/f'avatar-models/{asset["id"]}.rbxm',kind,'R15')
                                if len(head_manifest.get('parts',()))==1 and head_manifest['parts'][0]['name']=='Head':
                                    compatible_pending.append(asset)
                                    continue
                            except (ValueError,FileNotFoundError,KeyError):
                                pass
                            for item in unsupported:
                                if item['asset_id']==asset['id']:
                                    item['reason']='0.749 live R6 server character cannot apply R15 DynamicHead'
                            continue
                        try:
                            describe_body_asset(_data_root()/f'avatar-models/{asset["id"]}.rbxm',kind,'R6',allow_empty_r6=True)
                            compatible_pending.append(asset)
                        except (ValueError,FileNotFoundError,KeyError) as err:
                            for item in unsupported:
                                if item['asset_id']==asset['id']:
                                    item['reason']=f'No R6 CharacterMesh equivalent ({err})'
                selected={**avatar,'playerAvatarType':'R6','assets':[a for a in avatar['assets'] if asset_type(a) not in BODY_TYPES]+compatible_pending}
                if source_rig!='R6' and compatible_pending:
                    live_body_rig_adapted={'from':source_rig,'to':'R6'}
                body_records,replaced_body,socket_attachments,next_id=construct_0749_r6_body(
                    state.schema,own,report['own_character_reference'],selected,
                    _data_root()/'avatar-models',next_id,make_instance,
                    make_delete_instance=lambda inst_id: make_delete_instance(inst_id,delete_tag=delete_tag),
                    replace_server=replace_server,
                    make_prop_update=make_prop_update)
                replaced_ids={a['asset_id'] for a in replaced_body}
                unsupported=[a for a in unsupported if a['asset_id'] not in replaced_ids]
            except (ValueError,FileNotFoundError,KeyError,StopIteration) as error:
                reason=type(error).__name__+': '+str(error)
                for item in unsupported:
                    if item['asset_type'] in BODY_TYPES:item['reason']=reason
        elif pending and not (missing_body_models and defer_missing_models):
            source_rig=avatar.get('playerAvatarType','R15')
            compatible_pending=list(pending)
            try:
                if protocol!='ea_lz4':raise ValueError(f'0.749 live body replacement requires ea_lz4 replication, got {protocol}')
                if target_rig=='R15' and source_rig=='R6':
                    compatible_pending=[]
                    for asset in pending:
                        kind=asset_type(asset)
                        try:
                            describe_body_asset(_data_root()/f'avatar-models/{asset["id"]}.rbxm',kind,'R15')
                            compatible_pending.append(asset)
                        except (ValueError,FileNotFoundError,KeyError) as err:
                            for item in unsupported:
                                if item['asset_id']==asset['id']:
                                    item['reason']=f'R6 selection has no R15 body model ({err})'
                    if compatible_pending:
                        live_body_rig_adapted={'from':'R6','to':'R15'}
                if compatible_pending:
                    selected={**avatar,'playerAvatarType':'R15' if target_rig=='R15' and source_rig=='R6' else source_rig,
                              'assets':[a for a in avatar['assets'] if asset_type(a) not in BODY_TYPES]+compatible_pending}
                    body_records,replaced_body,socket_attachments,next_id=construct_0749_r15_body(
                        state.schema,own,report['own_character_reference'],selected,
                        _data_root()/'avatar-models',next_id,make_instance,make_prop_update)
                    replaced_ids={a['asset_id'] for a in replaced_body}
                    unsupported=[a for a in unsupported if a['asset_id'] not in replaced_ids]
            except (ValueError,FileNotFoundError,KeyError,StopIteration) as error:
                reason=type(error).__name__+': '+str(error)
                for item in unsupported:
                    if item['asset_type'] in BODY_TYPES:item['reason']=reason
    if body_preview_mode:
        from body_assets import asset_type
        from body_preview import construct,construct_r6
        body_assets=[a for a in avatar['assets'] if asset_type(a) in BODY_TYPES]
        already=[a['id'] for a in body_assets if a['id'] in described]
        pending=[a for a in body_assets if a['id'] not in described]
        body_report={'mode':body_preview_mode,'execution_scope':'offline_body_preview',
            'requires_live_approval':True,'appearance_verified':False,
            'already_in_captured_description':already,'pending_asset_ids':[a['id'] for a in pending],
            'source_capture_character':report['own_character_reference']}
        if pending:
            selected={**avatar,'assets':[a for a in avatar['assets'] if asset_type(a) not in BODY_TYPES]+pending}
            try:
                constructor=construct_r6 if body_preview_mode=='r6-character-mesh' else construct
                body_records,added_body,next_id,body_rollback=constructor(state.schema,own,report['own_character_reference'],
                    selected,_data_root()/'avatar-models',next_id)
                supported={a['asset_id'] for a in added_body}
                unsupported=[a for a in unsupported if a['asset_id'] not in supported]
            except (ValueError,FileNotFoundError,KeyError,StopIteration) as error:
                body_report['blocked_reason']=type(error).__name__+': '+str(error)
        body_report['prepared_asset_ids']=sorted({a['asset_id'] for a in added_body})
    # Retain observed sockets omitted from the wire. Selected replacement body
    # frames take precedence so hair and masks follow the selected head shape.
    socket_attachments={name:{**native_sockets.get(name,{}),**socket_attachments.get(name,{})}
                        for name in native_sockets.keys()|socket_attachments.keys()}
    # Decide which server accessories are removed vs kept before creating accessories.
    removed_accessories,_=_removed_accessories_for(own,root_ref,selected_ids,replace_server)
    if native_new_generation and replace_server:
        removed_accessories=[r for r in own if r['class']=='Accessory' and r.get('parent')==root_ref]
    assets=[item for item in avatar['assets'] if item.get('assetType',{}).get('id') in ACCESSORY_TYPES
            and item['id'] not in present]
    if server_rig_info['rig_type']=='R6' and not slim_mode:
        def _is_r6_layered_accessory(item):
            kind=(item.get('assetType') or {}).get('id')
            if kind in range(64,73):return True
            model_path=_data_root()/f'avatar-models/{item["id"]}.rbxm'
            if model_path.is_file():
                try:
                    rows=read_model(model_path)
                    handles={r['id'] for r in rows if r['class'] in ('Part','MeshPart') and r['properties'].get('Name')=='Handle'}
                    return any(r['class']=='WrapLayer' and r.get('parent') in handles for r in rows)
                except ValueError:return False
            return False
        kept_r6_assets=[]
        for item in assets:
            if _is_r6_layered_accessory(item):
                omitted_body.append({'asset_id':item['id'],'name':item.get('name'),
                    'asset_type':(item.get('assetType') or {}).get('id'),
                    'reason':'Layered clothing / WrapLayer requires an R15 rig'})
            else:
                kept_r6_assets.append(item)
        assets=kept_r6_assets
    missing_models=[item['id'] for item in assets if not (_data_root()/f'avatar-models/{item["id"]}.rbxm').exists()]
    if clothing_enabled:
        for asset in avatar['assets']:
            if asset.get('assetType',{}).get('id') in CLASSIC_CLOTHING:
                if not (_data_root()/f'avatar-models/{asset["id"]}.rbxm').exists():
                    missing_models.append(asset['id'])
    if missing_body_models:
        missing_models.extend(aid for aid in missing_body_models if aid not in missing_models)
    # Send independent emote updates while models are being acquired. Defer the
    # complete accessory batch to avoid recreating already-injected GUIDs later.
    if missing_models and defer_missing_models:
        assets=[]
        removed_accessories=[]
    payload=RecordPayload(envelope_tag); added=list(slim_accessories)
    if body_records and body_preview_mode=='rigid-r15':
        # Keep each mesh/weld/visibility group in one datagram batch. An
        # incomplete group must not hide a source limb before its visual exists.
        payload+=body_records[0]
        for index in range(1,len(body_records),3):payload+=b''.join(body_records[index:index+3])
    elif body_records:
        for record in body_records:payload+=record
    for record in companion_body_records:
        payload+=record
    for acc in removed_accessories:
        payload+=make_delete_instance(acc['instance_id'],delete_tag=delete_tag)
    selected_classic=[]
    if clothing_enabled and not (missing_models and defer_missing_models):
        for asset in avatar['assets']:
            if asset.get('assetType',{}).get('id') not in CLASSIC_CLOTHING:continue
            model_path=_data_root()/f'avatar-models/{asset["id"]}.rbxm'
            if not model_path.exists():
                if defer_missing_models:continue
                raise ValueError('Selected clothing model is missing')
            cls,source,_target=CLASSIC_CLOTHING[asset['assetType']['id']]
            selected_classic.append((asset,model_path,cls,clothing_template(model_path,cls,source)))
    next_id,removed_clothing,added_clothing,updated_body_colors=_apply_clothing_and_colors(
        state.schema,own,root_ref,root,avatar,selected_classic,
        replace_server and not (missing_models and defer_missing_models),
        clothing_enabled and not native_details_reused and not (missing_models and defer_missing_models),
        new_tag,prop_tag,delete_tag,cand_protocol,next_id,payload,
        recreate_body_colors=slim_mode,identifiers=identifiers)
    if native_details_reused and clothing_enabled:
        types={a['id']:a.get('assetType',{}).get('id') for a in avatar['assets']}
        added_clothing=[{**g,'asset_type':types[g['asset_id']]} for g in native_runtime_details['clothing']
                        if g.get('parent_reference')==root_ref]
    updated_animations=[]
    if description is not None and not (missing_models and defer_missing_models):
        desc_props={p['name']:str(p.get('value','')) for p in description['properties']}
        for asset in avatar['assets']:
            kind=asset.get('assetType',{}).get('id')
            if kind not in ANIMATION_TYPES:continue
            prop_name=ANIMATION_TYPES[kind]
            if desc_props.get(prop_name)==str(asset['id']):continue
            payload+=make_prop_update(state.schema,description['instance_id'],'HumanoidDescription',prop_name,int(asset['id']),prop_tag=prop_tag)
            updated_animations.append({'asset_id':asset['id'],'asset_type':kind,'property':prop_name})
    emotes=(avatar.get('emotes') if avatar_override is not None else
            saved.get('localAvatarConfigurations',{}).get(str(saved['activeUserId']),{}).get('emotes'))
    added_emotes=[];emote_update_count=0
    if emotes is not None and (description is not None or avatar_override is not None):
        records,added_emotes=equipped_emote_records(state.schema,own,emotes,prop_tag=prop_tag)
        for record in records:payload+=record
        emote_update_count=len(records)
    physical_start=len(payload.records)
    next_id,physical_added=_append_physical_accessories(
        state.schema,own,root_ref,root,avatar,assets,socket_attachments,identifiers,next_id,new_tag,cand_protocol,payload,
        primary_mounts=_slim_primary_mounts(own,root_ref,companion_own,companion_ref) if slim_mode else None)
    physical_records=payload.records[physical_start:]
    cursor=0;physical_groups=[]
    for accessory in physical_added:
        end=cursor+len(accessory['instance_ids'])
        physical_groups.append(b''.join(physical_records[cursor:end]));cursor=end
    if cursor!=len(physical_records):raise ValueError('Accessory record group is incomplete')
    payload.records[physical_start:]=physical_groups
    if slim_mode and physical_added:
        phys_ids={x['asset_id'] for x in physical_added}
        added=[x for x in added if x['asset_id'] not in phys_ids]+physical_added
    else:
        added.extend(physical_added)
    if slim_mode and companion_ref and companion_own and not (missing_models and defer_missing_models):
        comp_root_int=int(companion_ref.split('0x')[1],16)
        comp_present=_present_accessory_ids(companion_own,companion_ref)
        comp_removed,_=_removed_accessories_for(companion_own,companion_ref,selected_ids,replace_server)
        for acc in comp_removed:
            payload+=make_delete_instance(acc['instance_id'],delete_tag=delete_tag)
        next_id,_rc,_ac,_bc=_apply_clothing_and_colors(
            state.schema,companion_own,companion_ref,comp_root_int,avatar,selected_classic,
            replace_server,clothing_enabled,new_tag,prop_tag,delete_tag,cand_protocol,next_id,payload,
            identifiers=identifiers)
        comp_acc=[item for item in avatar['assets'] if item.get('assetType',{}).get('id') in ACCESSORY_TYPES
                  and item['id'] not in comp_present and (_data_root()/f'avatar-models/{item["id"]}.rbxm').exists()]
        try:
            next_id,_comp_added=_append_physical_accessories(
                state.schema,companion_own,companion_ref,comp_root_int,avatar,comp_acc,companion_socket_atts,identifiers,next_id,new_tag,cand_protocol,payload)
        except ValueError as error:
            # Returning a plan here used to arm an outfit after only a prefix
            # of its companion accessories had been built.
            raise ValueError('Companion character accessories incomplete: '+str(error)) from error
    payload.append(0)
    batches=batch_records(payload.records,envelope=envelope_tag)
    session=json.loads((capture/'quic-session.json').read_text())
    crypto_report=json.loads((capture/'quic-report.json').read_text())
    metadata=[json.loads(line) for line in (capture/'metadata.jsonl').read_text().splitlines()]
    from collections import Counter
    peer=dominant_peer(metadata)
    flows=Counter()
    for line in (capture/'payloads/datagrams.jsonl').read_text().splitlines():
        item=json.loads(line)
        if item['direction']!='server':continue
        raw_dgram=bytes.fromhex(item['data_hex'])
        data=Buffer(data=raw_dgram)
        flow=data.pull_uint_var();data.pull_uint_var();flags=data.pull_uint8()
        if flags:continue
        app=raw_dgram[data.tell():]
        try:unwrapped=decompress_transport_packet(app)
        except Exception:continue
        if unwrapped[:1]==envelope_tag:flows[flow]+=1
    plan={'enabled':False,'experimental':True,'replication_protocol':protocol,'peer':peer,'client_random':session['client_random'],
          'keys_file':str((capture/'quic-session.keys').resolve()),'expected_packet_numbers':crypto_report.get('next_expected_packet_numbers',{}),
          'payload_hex':batches[0].hex(),'payloads_hex':[part.hex() for part in batches],
          'added_accessories':added,'removed_accessories':[{'reference':x['reference'],'name':x.get('name')} for x in removed_accessories],
          'added_clothing':added_clothing,'removed_clothing':removed_clothing,
          'updated_body_colors':updated_body_colors,'updated_animations':updated_animations,
          'added_emotes':added_emotes,'emote_update_count':emote_update_count,
          'deferred_model_assets':missing_models if defer_missing_models else [],
          'omitted_body_assets':omitted_body,
          'payload_bytes':sum(map(len,batches)),
          'character_reference':report['own_character_reference'],'source_capture':str(capture.resolve())}
    plan['avatar_source']=avatar_source
    plan['server_rig_classification']=server_rig_info
    if live_socket_snapshot is not None:
        plan['native_socket_bootstrap']={'character_reference':root_ref,'memory_written':False,
                                       'part_count':len(live_socket_snapshot['parts'])}
    if native_runtime_details is not None:
        from live_accessory_mounts import DETAIL_REVISION
        garments={g['asset_id']:g for g in native_details['clothing']}
        if not native_details_reused:
            native_runtime_details['clothing'].extend({**garments[g['asset_id']],**g,'parent_reference':root_ref} for g in added_clothing)
            native_runtime_details['instance_ids'].extend(g['instance_id'] for g in added_clothing)
        plan['runtime_details']=native_runtime_details
        plan['detail_revision']=DETAIL_REVISION
    plan['added_body_parts']=added_body
    plan['replaced_body_parts']=replaced_body
    plan['body_preview']=body_report
    if slim_mode:
        plan['execution_scope']='live_0749_slim_description'
        plan['live_body_mode']=live_body_mode
        if companion_ref:plan['companion_character_reference']=companion_ref
    elif replaced_body or (body_records and server_rig_info['rig_type']=='R6'):
        plan['execution_scope']='live_0749_r15_body' if server_rig_info['rig_type']=='R15' else 'live_0749_r6_body'
        plan['live_body_mode']=live_body_mode
    if live_body_rig_adapted is not None:
        plan['live_body_rig_adapted']=live_body_rig_adapted
    if body_preview_mode:
        plan['execution_scope']='offline_body_preview'
        plan['rollback_payloads_hex']=[p.hex() for p in batch_records(body_rollback,envelope=envelope_tag)] if body_rollback else []
    plan['unsupported_selected_assets']=unsupported
    plan['server_cid_length']=session['cid_lengths']['False']
    plan['cipher_suite']=next(iter(crypto_report['authenticated_cipher_suites']))
    plan['datagram_flow_id']=flows.most_common(1)[0][0] if flows else 5
    if write_output:
        path=_data_root()/'game-skin-plan.json'
        temporary=path.with_suffix('.prepare.tmp')
        temporary.write_text(json.dumps(plan,indent=2));temporary.replace(path)
        (capture/'skin-injection-candidate.bin').write_bytes(payload)
    r6_compat=None
    if server_rig_info['rig_type']=='R6':
        from r6_avatar_builder import build_r6_character
        r6_compat=build_r6_character(avatar,_data_root()/'avatar-models')
    result={'enabled':False,'replication_protocol':protocol,'avatar_source':avatar_source,'server_rig_classification':server_rig_info,'r6_compatibility':r6_compat,'companion_character_reference':companion_ref,'added_accessories':added,'added_clothing':added_clothing,'added_emotes':added_emotes,'emote_update_count':emote_update_count,
            'removed_accessories':plan['removed_accessories'],'removed_clothing':removed_clothing,
            'updated_body_colors':updated_body_colors,'updated_animations':updated_animations,
            'deferred_model_assets':missing_models if defer_missing_models else [],
            'omitted_body_assets':omitted_body,
            'unsupported_selected_assets':unsupported,
            'added_body_parts':added_body,'replaced_body_parts':replaced_body,
            'body_preview':body_report,'live_body_mode':live_body_mode,'live_body_rig_adapted':live_body_rig_adapted,
            'body_constructor_round_trips_passed':sum(r[:1] in (b'\xc2',b'\xe1') for r in body_records),
            'payload_bytes':sum(map(len,batches)),'payload_batch_count':len(batches),
            'structural_round_trips_passed':sum(len(x['instance_ids']) for x in added)}
    if return_plan:result['prepared_plan']=plan
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('capture',nargs='?',default='diagnostics/game-udp/20261127-225613')
    args=parser.parse_args(); print(json.dumps(build(args.capture),indent=2))
