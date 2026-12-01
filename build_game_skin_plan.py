"""Build and structurally verify a client-only accessory replication candidate."""
import argparse
import json
import struct
from pathlib import Path
import numpy as np
from read_avatar_model import read_model
from udp_capture import dominant_peer
from decode_game_instances import candidate, DecoderState
from decode_game_instances import BuildReader
from quaternion_wire import read_rotation as _read_physics_matrix

ROOT=Path(__file__).resolve().parent

from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
ACCESSORY_TYPES={8:1,41:2,42:3,43:4,44:5,45:6,46:7,47:8,
                 57:1,58:3,64:9,65:10,66:11,67:12,68:13,69:14,70:15,71:16,72:17,76:18,77:19}
CLASSIC_CLOTHING={2:('ShirtGraphic','Graphic','TextureContent'),
    11:('Shirt','ShirtTemplate','ShirtTemplateContent'),12:('Pants','PantsTemplate','PantsTemplateContent')}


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


def clothing_records(schema,own,root,asset,path,identifier):
    kind=asset.get('assetType',{}).get('id')
    cls,source,target=CLASSIC_CLOTHING[kind]
    value=clothing_template(path,cls,source)
    descriptor=next(c for c in schema.instances if c.name==cls)
    prop=next(p for p in descriptor.properties if p.name==target)
    if prop.type_id!=61:raise ValueError('Unexpected clothing content wire type')
    # Do not emit the unverified Content property-update encoding that caused
    # error 260. New instances use the separately round-tripped initial format.
    return [make_instance(schema,cls,identifier,root,{target:value,'Name':cls})]


class RecordPayload(bytearray):
    def __init__(self,data):super().__init__(data);self.records=[]
    def __iadd__(self,data):
        self.records.append(bytes(data));return super().__iadd__(data)


def batch_records(records,limit=900):
    batches=[];current=bytearray(b'\xc3')
    for record in records:
        if len(record)+2>limit:raise ValueError('An individual instance record exceeds the receive-side packet budget')
        if len(current)+len(record)+1>limit:
            batches.append(bytes(current)+b'\0');current=bytearray(b'\xc3')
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


def make_instance(schema,class_name,identifier,parent,properties):
    cls=next(x for x in schema.instances if x.name==class_name)
    fields={p.name:(index,p) for index,p in enumerate(cls.properties)}
    encoded=[]
    for name,value in properties.items():
        if name not in fields: raise ValueError(f'Property missing from schema: {class_name}.{name}')
        index,prop=fields[name]
        if prop.type_id==33 and not isinstance(value,bytes):
            prefixes=[(i,prefix) for i,prefix in enumerate(schema.content_prefixes) if value.startswith(prefix)]
            if not prefixes:raise ValueError(f'Content prefix is not negotiated: {name}')
            prefix_id,prefix=max(prefixes,key=lambda item:len(item[1]))
            wire=bytes([prefix_id<<1])+string(value[len(prefix):])
        else:wire=typed(prop.type_id,value)
        encoded.append((index,prop.type_id in (28,33,34),wire))
    result=b'\xc2'+ref(identifier)+struct.pack('<H',cls.network_id)
    # Reference properties are a distinct engine-validated priority group.
    for priority in (True,False):
        result+=b''.join(bytes([index])+value for index,group,value in sorted(encoded) if group==priority)+b'\xff'
    result+=ref(parent)
    # Check the writer against the independently read decoder and exact boundary.
    record=candidate(result,0,DecoderState(schema=schema))
    if record['record_end']!=len(result) or record['class']!=class_name:
        raise ValueError('Accessory record round-trip failed')
    return result


def equipped_emote_records(schema,own,emotes):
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
        records.append(b'\x0d'+ref(description['instance_id'])+struct.pack('<H',prop.network_id)+b'\x01'+string(value))
    return records,selected


def build(capture,avatar_override=None,write_output=True,defer_missing_models=False,clothing_mode=None,return_plan=False,body_preview_mode=None):
    if body_preview_mode not in (None,'rigid-r15','r6-character-mesh'):raise ValueError('Unknown body preview mode')
    if body_preview_mode and write_output:
        raise ValueError('Body preview plans are offline only; use write_output=False')
    capture=Path(capture)
    state=DecoderState(); state.load_schema(capture/'network-schema.json')
    own=json.loads((capture/'own-character-candidates.json').read_text())
    report=json.loads((capture/'replication-report.json').read_text())
    if not report['own_character_reference']:raise ValueError('Own character was not identified')
    root=int(report['own_character_reference'].split('0x')[1],16)
    all_instances=json.loads((capture/'instances-candidates.json').read_text())
    identifiers={item['instance_id'] for item in all_instances}
    next_id=max(identifiers)+1000000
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
    present={int(prop['value']) for item in own if item['class']=='AccessoryDescription'
             for prop in item['properties'] if prop['name']=='AssetId'}
    described=set(present)
    for item in own:
        if item['class'] not in ('HumanoidDescription','BodyPartDescription'):continue
        for prop in item['properties']:
            value=prop.get('value')
            if isinstance(value,str) and value.isdigit():described.add(int(value))
    # Native live decoding rejected the experimental clothing property update.
    # Keep it disabled until its wire format has independent live validation.
    if clothing_mode not in (None,'isolated-new-instances'):raise ValueError('Unknown clothing test mode')
    clothing_enabled=clothing_mode=='isolated-new-instances'
    unsupported=[{'asset_id':item['id'],'name':item.get('name'),'asset_type':item.get('assetType',{}).get('id'),
                  'reason':'Selected asset type does not have a game-side serializer yet'}
                 for item in avatar['assets'] if item['id'] not in described and item.get('assetType',{}).get('id') not in
                 (set(ACCESSORY_TYPES)| (set(CLASSIC_CLOTHING) if clothing_enabled else set()))]
    body_records=[];body_rollback=[];added_body=[];body_report=None
    if body_preview_mode:
        from body_assets import asset_type,BODY_TYPES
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
    assets=[item for item in avatar['assets'] if item.get('assetType',{}).get('id') in ACCESSORY_TYPES
            and item['id'] not in present]
    missing_models=[item['id'] for item in assets if not (_data_root()/f'avatar-models/{item["id"]}.rbxm').exists()]
    # Send independent emote updates while models are being acquired. Defer the
    # complete accessory batch to avoid recreating already-injected GUIDs later.
    if missing_models and defer_missing_models:assets=[]
    by_ref={item['reference']:item for item in own}
    payload=RecordPayload(b'\xc3'); added=[]
    if body_records and body_preview_mode=='rigid-r15':
        # Keep each mesh/weld/visibility group in one datagram batch. An
        # incomplete group must not hide a source limb before its visual exists.
        payload+=body_records[0]
        for index in range(1,len(body_records),3):payload+=b''.join(body_records[index:index+3])
    elif body_records:
        for record in body_records:payload+=record
    added_clothing=[]
    for asset in avatar['assets']:
        if not clothing_enabled:break
        if asset.get('assetType',{}).get('id') not in CLASSIC_CLOTHING:continue
        model_path=_data_root()/f'avatar-models/{asset["id"]}.rbxm'
        if not model_path.exists():
            if defer_missing_models:missing_models.append(asset['id']);continue
            raise ValueError('Selected clothing model is missing')
        records=clothing_records(state.schema,own,root,asset,model_path,next_id)
        next_id+=1
        for record in records:payload+=record
        added_clothing.append({'asset_id':asset['id'],'asset_type':asset['assetType']['id']})
    emotes=(avatar.get('emotes') if avatar_override is not None else
            saved.get('localAvatarConfigurations',{}).get(str(saved['activeUserId']),{}).get('emotes'))
    added_emotes=[];emote_update_count=0
    if emotes is not None:
        records,added_emotes=equipped_emote_records(state.schema,own,emotes)
        for record in records:payload+=record
        emote_update_count=len(records)
    for asset in assets:
        models=read_model(_data_root()/f'avatar-models/{asset["id"]}.rbxm')
        attachment=next(item for item in models if item['class']=='Attachment')
        mesh=next((item for item in models if item['class']=='SpecialMesh'),None)
        handle=next(item for item in models if item['class'] in ('Part','MeshPart') and item['properties'].get('Name')=='Handle')
        layers=[item for item in models if item['class']=='WrapLayer' and item.get('parent')==handle['id']]
        surfaces=[item for item in models if item['class']=='SurfaceAppearance' and item.get('parent')==handle['id']]
        accessory=next(item for item in models if item['class']=='Accessory')
        match=next((item for item in own if item['class']=='Attachment'
                    and (item['name'] or '').strip("'")==attachment['properties']['Name']
                    and by_ref.get(item['parent'],{}).get('class') in ('Part','MeshPart')
                    and by_ref.get(item['parent'],{}).get('parent')==report['own_character_reference']),None)
        if not match:raise ValueError(f'Character attachment missing: {attachment["properties"]["Name"]}')
        mount=by_ref[match['parent']]
        socket_cf=attachment_frame(match)
        mount_cf=next((prop for prop in mount['properties'] if prop['name']=='CFrame'),None)
        position=list(struct.unpack('<3f',bytes.fromhex(mount_cf['encoded_hex'])[:12])) if mount_cf else [0,0,0]
        scale=float(avatar.get('scales',{}).get('head',1)) if 'Hair' in attachment['properties']['Name'] or 'Hat' in attachment['properties']['Name'] else 1
        record_count=4+bool(mesh)+len(layers)+len(surfaces)
        ids=list(range(next_id,next_id+record_count));next_id+=record_count
        acc_id,handle_id,attach_id,weld_id=ids[:4]
        extras=iter(ids[4:]);mesh_id=next(extras) if mesh else None
        if identifiers.intersection(ids):raise ValueError('Instance ID collision')
        identifiers.update(ids)
        kind=ACCESSORY_TYPES[asset['assetType']['id']]
        asset_cf=attachment['properties']['CFrame']
        asset_cf={'position':[x*scale for x in asset_cf['position']],'rotation':asset_cf['rotation']}
        payload+=make_instance(state.schema,'Accessory',acc_id,root,{'AccessoryType':kind,
            'BackendAccoutrementState':4,'Name':accessory['properties']['Name'],
            'SourceAssetId':asset['id'],'numExpectedDirectChildren':1})
        part_props={'Anchored':False,
            'CanCollide':False,'CanQuery':False,'CanTouch':False,'Massless':True,'RootPriority':-127,
            'CFrame':{'position':position,'rotation':np.eye(3).reshape(-1).tolist()},
            'size':[x*scale for x in handle['properties']['size']],'Color3uint8':[255,255,255],
            'Name':'Handle','numExpectedDirectChildren':2+bool(mesh)+len(layers)+len(surfaces)}
        if handle['class']=='MeshPart':
            hp=handle['properties']
            part_props.update({'MeshContent':hp.get('MeshId',hp.get('MeshContent')),
                'TextureContent':hp.get('TextureID',hp.get('TextureId',hp.get('TextureContent',''))),
                'InitialSize':hp.get('InitialSize',hp['size']),'JointOffset':hp.get('JointOffset',[0,0,0]),
                'HasJointOffset':hp.get('HasJointOffset',False),'HasSkinnedMesh':hp.get('HasSkinnedMesh',False),
                'DoubleSided':hp.get('DoubleSided',False),'RenderFidelityReplicate':hp.get('RenderFidelity',0)})
        payload+=make_instance(state.schema,handle['class'],handle_id,acc_id,part_props)
        if mesh:
            mesh_props=mesh['properties']
            mesh_uri=mesh_props.get('MeshId',mesh_props.get('MeshContent'))
            texture_uri=mesh_props.get('TextureId',mesh_props.get('TextureContent',''))
            if not isinstance(mesh_uri,str) or not mesh_uri:
                raise ValueError('Accessory mesh must contain a URI')
            if not isinstance(texture_uri,str):
                raise ValueError('Object-backed accessory texture is unsupported')
            payload+=make_instance(state.schema,'SpecialMesh',mesh_id,handle_id,{'MeshType':5,
                'MeshContent':mesh_uri,'TextureContent':texture_uri,
                'Scale':[x*scale for x in mesh_props['Scale']],'Offset':mesh_props['Offset'],
                'VertexColor':mesh_props['VertexColor'],'Name':'SpecialMesh'})
        payload+=make_instance(state.schema,'Attachment',attach_id,handle_id,
            {'CFrame':asset_cf,'Name':attachment['properties']['Name']})
        payload+=make_instance(state.schema,'Weld',weld_id,handle_id,{'Part0':handle_id,
            'Part1':mount['instance_id'],'C0':asset_cf,'C1':socket_cf,
            'Enabled':True,'Name':'AccessoryWeld'})
        for layer in layers:
            lp=layer['properties']
            names={'AutoSkin','BindOffset','CageOrigin','Enabled','ImportOrigin','Order','Puffiness',
                   'ReferenceOrigin','ShrinkFactor','TargetShaping','Name'}
            mapped={name:value for name,value in lp.items() if name in names}
            for source,target in [('CageMeshId','CageMeshContent'),('ReferenceMeshId','ReferenceMeshContent'),
                                  ('RotateScaleDeformationMap','RotateUniformScaleContent'),
                                  ('ScaleOnlyDeformationMap','NonUniformScaleContent')]:
                if lp.get(source):mapped[target]=lp[source]
            if lp.get('HSRAssetId'):mapped['HSRAssetId']=lp['HSRAssetId']
            mapped['Order']=int(asset.get('meta',{}).get('order',lp.get('Order',1)))
            payload+=make_instance(state.schema,'WrapLayer',next(extras),handle_id,mapped)
        for surface in surfaces:
            sp=surface['properties'];mapped={name:sp[name] for name in ('Name','Color','AlphaMode') if name in sp}
            for name in ('ColorMap','NormalMap','MetalnessMap','RoughnessMap'):
                if sp.get(name):mapped[name+'Content']=sp[name]
                elif sp.get(name+'Content'):mapped[name+'Content']=sp[name+'Content']
            payload+=make_instance(state.schema,'SurfaceAppearance',next(extras),handle_id,mapped)
        added.append({'asset_id':asset['id'],'name':asset.get('name'),'attachment':attachment['properties']['Name'],
                      'instance_ids':ids,'model_type':handle['class'],'layered':bool(layers)})
    payload.append(0)
    batches=batch_records(payload.records)
    session=json.loads((capture/'quic-session.json').read_text())
    crypto_report=json.loads((capture/'quic-report.json').read_text())
    metadata=[json.loads(line) for line in (capture/'metadata.jsonl').read_text().splitlines()]
    from collections import Counter
    peer=dominant_peer(metadata)
    from aioquic.buffer import Buffer
    flows=Counter()
    for line in (capture/'payloads/datagrams.jsonl').read_text().splitlines():
        item=json.loads(line)
        if item['direction']!='server':continue
        data=Buffer(data=bytes.fromhex(item['data_hex']))
        flow=data.pull_uint_var();data.pull_uint_var();flags=data.pull_uint8()
        if not flags and data.pull_bytes(1)==b'\xc3':flows[flow]+=1
    plan={'enabled':False,'experimental':True,'peer':peer,'client_random':session['client_random'],
          'keys_file':str((capture/'quic-session.keys').resolve()),'expected_packet_numbers':crypto_report.get('next_expected_packet_numbers',{}),
          'payload_hex':batches[0].hex(),'payloads_hex':[part.hex() for part in batches],
          'added_accessories':added,'added_clothing':added_clothing,'added_emotes':added_emotes,'emote_update_count':emote_update_count,
          'deferred_model_assets':missing_models if defer_missing_models else [],
          'payload_bytes':sum(map(len,batches)),
          'character_reference':report['own_character_reference'],'source_capture':str(capture.resolve())}
    plan['avatar_source']=avatar_source
    plan['added_body_parts']=added_body
    plan['body_preview']=body_report
    if body_preview_mode:
        plan['execution_scope']='offline_body_preview'
        plan['rollback_payloads_hex']=[p.hex() for p in batch_records(body_rollback)] if body_rollback else []
    plan['unsupported_selected_assets']=unsupported
    plan['server_cid_length']=session['cid_lengths']['False']
    plan['cipher_suite']=next(iter(crypto_report['authenticated_cipher_suites']))
    plan['datagram_flow_id']=flows.most_common(1)[0][0]
    if write_output:
        path=_data_root()/'game-skin-plan.json'
        temporary=path.with_suffix('.prepare.tmp')
        temporary.write_text(json.dumps(plan,indent=2));temporary.replace(path)
        (capture/'skin-injection-candidate.bin').write_bytes(payload)
    result={'enabled':False,'avatar_source':avatar_source,'added_accessories':added,'added_clothing':added_clothing,'added_emotes':added_emotes,'emote_update_count':emote_update_count,
            'deferred_model_assets':missing_models if defer_missing_models else [],
            'unsupported_selected_assets':unsupported,
            'added_body_parts':added_body,'body_preview':body_report,
            'body_constructor_round_trips_passed':sum(r[:1]==b'\xc2' for r in body_records),
            'payload_bytes':sum(map(len,batches)),'payload_batch_count':len(batches),
            'structural_round_trips_passed':sum(len(x['instance_ids']) for x in added)}
    if return_plan:result['prepared_plan']=plan
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('capture',nargs='?',default='diagnostics/game-udp/20261127-225613')
    args=parser.parse_args(); print(json.dumps(build(args.capture),indent=2))
