"""Offline R6 meshes and rigid R15 visual candidates; original rig stays intact.

This is not an ownership grant or a replacement for server-authoritative bodies.
Skinned meshes, heads, layered clothing, and altered joint layouts are rejected.
"""
import copy
import struct
import numpy as np
import avatar_model
from body_assets import describe,live_rig,asset_type,validate_selection


def name(row):return str(row.get('name','')).strip("'\"")


def frame(encoded):
    from build_game_skin_plan import BuildReader,_read_physics_matrix
    raw=bytes(encoded)
    if len(raw)<13:raise ValueError('Truncated attachment frame')
    position=np.array(struct.unpack('<3f',raw[:12]))
    special=raw[12]
    if special:
        axes=np.concatenate([np.eye(3),-np.eye(3)])
        first,second=divmod(special-1,6)
        if first>=6 or second>=6 or abs(axes[first]@axes[second])>0.01:raise ValueError('Invalid attachment rotation')
        rotation=np.stack([axes[first],axes[second],np.cross(axes[first],axes[second])],axis=1)
        if len(raw)!=13:raise ValueError('Trailing attachment frame bytes')
    else:
        if len(raw)!=19:raise ValueError('Invalid compressed attachment frame length')
        rotation=np.array(_read_physics_matrix(BuildReader(raw[13:]))).reshape(3,3)
    return position,rotation


def relative(primary,secondary):
    p,r=primary;q,s=secondary
    return r.T@(q-p),r.T@s


def construct_r6(schema,own,root,avatar,model_root,next_id):
    """Offline R6 CharacterMesh candidate, not an accessory or rig conversion.

    Replacing existing CharacterMesh instances and live rollback are not yet
    validated. Such cases are rejected; colors/scales remain on the old rig.
    """
    from build_game_skin_plan import make_instance
    validate_selection(avatar)
    if live_rig(own,root)!='R6' or avatar.get('playerAvatarType','R6')!='R6':
        raise ValueError('R6 body preview requires a matching R6 character and selection')
    selected=[a for a in avatar.get('assets',[]) if asset_type(a) in (17,27,28,29,30,31,79)]
    if any(asset_type(a) in range(64,73) for a in avatar.get('assets',[])):
        raise ValueError('R6 layered clothing needs separate compatibility verification')
    occupied=set()
    for row in own:
        if row['class']!='CharacterMesh' or row.get('parent')!=root:continue
        value=next((p['value'] for p in row['properties'] if p['name']=='BodyPart'),'0')
        text=str(value).rsplit('=',1)[-1]
        if not text.isdigit():raise ValueError('Unrecognized existing R6 body slot')
        occupied.add(int(text))
    prepared=[]
    for asset in selected:
        manifest=describe(model_root/f'{asset["id"]}.rbxm',asset_type(asset),'R6')
        if manifest['character_mesh']['BodyPart'] in occupied:
            raise ValueError('Existing R6 CharacterMesh replacement/deletion is not validated')
        prepared.append((asset,manifest))
    records=[];added=[]
    identifiers={r.get('instance_id') for r in own}
    for asset,manifest in prepared:
        if next_id in identifiers:raise ValueError('R6 preview instance ID collision')
        props={**manifest['character_mesh'],'Name':'XmodzBodyPreview'+manifest['slot'],'SourceAssetId':asset['id']}
        records.append(make_instance(schema,'CharacterMesh',next_id,int(root.split('0x')[1],16),props))
        added.append({'asset_id':asset['id'],'asset_type':asset_type(asset),'part':manifest['slot'],
            'visual_instance_id':next_id,'variant':'R6','physics_rig_modified':False,
            'preserves_existing_body_colors':True,'scaling_modified':False,
            'rollback_requires_character_recreation':True,'appearance_verified':False})
        next_id+=1
    return records,added,next_id,[]


def construct(schema,own,root,avatar,model_root,next_id):
    from build_game_skin_plan import make_instance,typed,ref,attachment_frame,cframe
    validate_selection(avatar)
    if live_rig(own,root)!='R15' or avatar.get('playerAvatarType','R15')!='R15':
        raise ValueError('Rigid body preview requires matching R15 selection and character')
    selected=[a for a in avatar.get('assets',[]) if asset_type(a) in (17,27,28,29,30,31,79)]
    if not selected:return [],[],next_id,[]
    if any(asset_type(a) in range(64,73) for a in avatar.get('assets',[])):
        raise ValueError('Rigid body preview has no validated layered-clothing rebinding')
    scales=avatar.get('scales',{})
    scale=np.array([float(scales.get(k,1)) for k in ('width','height','depth')])
    if not np.isfinite(scale).all() or np.any(scale<=0) or np.any(scale>3):raise ValueError('Invalid body preview scale')
    if float(scales.get('bodyType',0))!=0:raise ValueError('Non-classic body proportion scaling is not verified')
    base={name(r):r for r in own if r.get('parent')==root and r['class'] in ('Part','MeshPart')}
    if len(base)!=sum(r.get('parent')==root and r['class'] in ('Part','MeshPart') for r in own):
        raise ValueError('Ambiguous duplicate character part names')
    records=[];added=[];rollback=[]
    folder=next_id;next_id+=1
    prepared=[]
    manifests=[]
    for asset in selected:
        manifest=describe(model_root/f'{asset["id"]}.rbxm',asset_type(asset),'R15')
        if manifest['slot']=='Head':raise ValueError('Head/facial replacement is not implemented')
        if manifest['skinned']:raise ValueError('Skinned body parts need bone/rig binding, not a rigid preview')
        for part in manifest['parts']:
            unknown=set(part['child_classes'])-{'Attachment','Vector3Value','StringValue','WrapTarget'}
            if unknown:raise ValueError('Unsupported body children: '+', '.join(sorted(unknown)))
        manifests.append((asset,manifest))
    selected_parts={p['name']:p for _,m in manifests for p in m['parts']}
    for asset,manifest in manifests:
        for part in manifest['parts']:
            if part['name'] not in base:raise ValueError('Selected body segment is absent from the live rig')
            original=base[part['name']]
            anchors={name(r):r for r in own if r['class']=='Attachment' and r['parent']==original['reference']}
            if part['primary_anchor'] not in anchors:raise ValueError('Live body primary attachment is missing')
            source=copy.deepcopy(part['attachments'][part['primary_anchor']])
            source['position']=(np.array(source['position'])*scale).tolist()
            source_cf=cframe(source);destination_cf=attachment_frame(anchors[part['primary_anchor']])
            # Where two visible segments meet, they must retain the existing
            # skeleton's relative attachment positions/rotations. No guessed
            # joint relocation or movement/controller modification is allowed.
            if part['properties']['Transparency']<1:
                for aname,source_secondary in part['attachments'].items():
                    if aname==part['primary_anchor'] or not aname.endswith('RigAttachment'):continue
                    # Include boundaries across separate body assets and
                    # unchanged visible limbs, not just this asset's children.
                    touching=[]
                    for other_name,other in base.items():
                        if other_name==part['name']:continue
                        if not any(r['class']=='Attachment' and r['parent']==other['reference'] and name(r)==aname for r in own):continue
                        selected_other=selected_parts.get(other_name)
                        opacity=(selected_other['properties']['Transparency'] if selected_other else
                            next((float(p['value']) for p in other['properties'] if p['name']=='Transparency'),0))
                        if opacity<1:touching.append(other_name)
                    if not touching:continue
                    if aname not in anchors:raise ValueError('Live secondary body attachment is missing')
                    secondary=copy.deepcopy(source_secondary)
                    secondary['position']=(np.array(secondary['position'])*scale).tolist()
                    a,b=relative(frame(source_cf),frame(cframe(secondary)))
                    x,y=relative(frame(destination_cf),frame(attachment_frame(anchors[aname])))
                    if np.max(abs(a-x))>.002 or np.max(abs(b-y))>.002:
                        raise ValueError('Selected body proportions require rebuilding the animation skeleton')
            prepared.append((asset,manifest,part,original,source_cf,destination_cf))
    records.append(make_instance(schema,'Model',folder,int(root.split('0x')[1],16),
        {'Name':'XmodzLocalBodyPreview','numExpectedDirectChildren':len(prepared)}))
    colors=avatar_model.rgb_colors(avatar)
    for asset,manifest,part,original,source_cf,destination_cf in prepared:
        props=part['properties'];visual=next_id;weld=next_id+1;next_id+=2
        color=colors.get(manifest['slot'][0].lower()+manifest['slot'][1:]+'Color')
        rgb=[int(color[i:i+2],16) for i in (0,2,4)] if color else props.get('Color3uint8',[255,255,255])
        part_props={'Name':part['name'],'Anchored':False,'CanCollide':False,'CanTouch':False,'CanQuery':False,
            'Massless':True,'RootPriority':-127,'MeshContent':props['MeshContent'],
            'TextureContent':props['TextureContent'],'size':(np.array(props['size'])*scale).tolist(),
            'InitialSize':props['InitialSize'],'HasJointOffset':bool(props.get('HasJointOffset',False)),
            'JointOffset':(np.array(props['JointOffset'])*scale).tolist(),'HasSkinnedMesh':False,
            'DoubleSided':props.get('DoubleSided',False),'Transparency':props['Transparency'],
            'Material':props.get('Material',256),'Reflectance':props.get('Reflectance',0),
            'Color3uint8':rgb,'SourceAssetId':int(asset['id']),
            'CFrame':{'position':[0,0,0],'rotation':np.eye(3).reshape(-1).tolist()},'numExpectedDirectChildren':1}
        records.append(make_instance(schema,'MeshPart',visual,folder,part_props))
        records.append(make_instance(schema,'Weld',weld,visual,{'Name':'BodyPreviewWeld','Enabled':True,
            'Part0':visual,'Part1':original['instance_id'],'C0':source_cf,'C1':destination_cf}))
        transparency=next(p for p in schema.properties if p.instance_name==original['class'] and p.name=='Transparency')
        if transparency.type_id!=11:raise ValueError('Unexpected transparency property type')
        update=lambda identifier,value:b'\x0d'+ref(identifier)+struct.pack('<H',transparency.network_id)+b'\x01'+typed(11,value)
        records.append(update(original['instance_id'],1))
        previous=next((float(p['value']) for p in original['properties'] if p['name']=='Transparency'),0)
        rollback.extend([update(original['instance_id'],previous),update(visual,1)])
        added.append({'asset_id':asset['id'],'asset_type':asset_type(asset),'part':part['name'],
            'original_reference':original['reference'],'visual_instance_id':visual,'weld_instance_id':weld,
            'transparency':props['Transparency'],'variant':manifest['variant'],
            'physics_rig_modified':False,'appearance_verified':False})
    return records,added,next_id,rollback
