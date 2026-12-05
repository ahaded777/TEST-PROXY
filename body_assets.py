"""Rig-aware body asset interpretation. No ownership decisions or live writes."""
import copy
import math
from read_avatar_model import read_model

BODY_TYPES={17:'Head',27:'Torso',28:'RightArm',29:'LeftArm',30:'LeftLeg',31:'RightLeg',79:'Head'}
R6_ENUM={27:1,28:3,29:2,30:4,31:5}
R15_PARTS={17:('Head',),79:('Head',),27:('UpperTorso','LowerTorso'),
    28:('RightUpperArm','RightLowerArm','RightHand'),
    29:('LeftUpperArm','LeftLowerArm','LeftHand'),
    30:('LeftUpperLeg','LeftLowerLeg','LeftFoot'),
    31:('RightUpperLeg','RightLowerLeg','RightFoot')}
PRIMARY_ANCHOR={'UpperTorso':'WaistRigAttachment','LowerTorso':'RootRigAttachment',
    'Head':'NeckRigAttachment','RightUpperArm':'RightShoulderRigAttachment',
    'RightLowerArm':'RightElbowRigAttachment','RightHand':'RightWristRigAttachment',
    'LeftUpperArm':'LeftShoulderRigAttachment','LeftLowerArm':'LeftElbowRigAttachment',
    'LeftHand':'LeftWristRigAttachment','RightUpperLeg':'RightHipRigAttachment',
    'RightLowerLeg':'RightKneeRigAttachment','RightFoot':'RightAnkleRigAttachment',
    'LeftUpperLeg':'LeftHipRigAttachment','LeftLowerLeg':'LeftKneeRigAttachment',
    'LeftFoot':'LeftAnkleRigAttachment'}


def asset_type(asset):
    value=asset.get('assetType',asset.get('assetTypeId'))
    if isinstance(value,dict):value=value.get('id')
    try:return int(value)
    except (TypeError,ValueError):return None


def validate_selection(model):
    """Never silently choose one of two different assets for the same body slot."""
    slots={}
    for asset in model.get('assets',[]):
        if not isinstance(asset,dict):continue
        slot=BODY_TYPES.get(asset_type(asset))
        if slot is None:continue
        identifier=int(asset['id'])
        if slot in slots and slots[slot]!=identifier:
            raise ValueError(f'Multiple selected assets occupy body slot {slot}')
        slots[slot]=identifier
    return slots


def live_rig(rows,root):
    names={str(row.get('name','')).strip("'\"") for row in rows
           if row.get('parent')==root and row.get('class') in ('Part','MeshPart')}
    r15=set().union(*R15_PARTS.values())<=names
    r6={'Head','Torso','Right Arm','Left Arm','Right Leg','Left Leg'}<=names
    if r15==r6:raise ValueError('Incomplete, ambiguous, or custom character rig')
    return 'R15' if r15 else 'R6'


def classify_rig(rows,root):
    """Classify a character graph into R15, R6, CustomRig, or SlimShell without raising."""
    part_rows=[row for row in rows if row.get('parent')==root and row.get('class') in ('Part','MeshPart')]
    names={str(row.get('name','')).strip("'\"") for row in part_rows}
    r15_all=set().union(*R15_PARTS.values())
    r6_all={'Head','Torso','Right Arm','Left Arm','Right Leg','Left Leg'}
    r15=r15_all<=names
    r6=r6_all<=names
    has_motor=any(row.get('class')=='Motor6D' for row in rows)
    has_anim_constraint=any(row.get('class')=='AnimationConstraint' for row in rows)
    joint_mode=('Mixed' if has_motor and has_anim_constraint else
                'Motor6D' if has_motor else
                'AnimationConstraint' if has_anim_constraint else 'None')
    if not part_rows:
        rig_type='SlimShell'
        reason='No Part or MeshPart limbs replicated under character root (SLIM or external rig shell)'
        supported=False
    elif r15 and not r6:
        rig_type='R15'
        reason='Complete 15-segment R15 character rig'
        supported=joint_mode in ('Motor6D','Mixed')
    elif r6 and not r15:
        rig_type='R6'
        reason='Complete 6-segment R6 character rig'
        supported=False
    else:
        rig_type='CustomRig'
        reason='Partial or custom character segment hierarchy'
        supported=False
    return {
        'rig_type':rig_type,
        'joint_mode':joint_mode,
        'part_count':len(part_rows),
        'present_parts':sorted(names),
        'missing_r15_parts':sorted(r15_all-names),
        'missing_r6_parts':sorted(r6_all-names),
        'live_proxy_supported':supported,
        'reason':reason,
    }


def _vector(value,name,positive=False):
    if not isinstance(value,(list,tuple)) or len(value)!=3:
        raise ValueError(f'{name} must be a three-component vector')
    result=[float(v) for v in value]
    if not all(math.isfinite(v) and (not positive or v>0) for v in result):
        raise ValueError(f'Invalid {name}')
    return result


def _uri(value,name,allow_empty=False):
    if allow_empty and value in ('',0,None):return ''
    if isinstance(value,int) and not isinstance(value,bool) and value>0:return f'rbxassetid://{value}'
    if isinstance(value,str) and value.startswith(('rbxassetid://','https://assetdelivery.roblox.com/','https://www.roblox.com/asset','http://www.roblox.com/asset')):
        return value
    raise ValueError(f'Unsupported body {name} content')


def describe(path,kind,rig,variant='R15ArtistIntent',allow_empty_r6=False):
    if kind not in BODY_TYPES:raise ValueError('Asset is not a supported body category')
    rows=read_model(path)
    folder='R6' if rig=='R6' else variant if rig=='R15' else None
    if folder is None:raise ValueError('Unsupported character rig')
    folders=[r for r in rows if r['class']=='Folder' and r['properties'].get('Name')==folder]
    if len(folders)==1:
        children=[r for r in rows if r.get('parent')==folders[0]['id']]
    elif not folders and rig=='R15' and BODY_TYPES[kind]=='Head':
        # Current head delivery can be one MeshPart, or a classic/dynamic SpecialMesh
        # with Vector3Value attachment offsets, without an R15ArtistIntent folder.
        # Never select an R15Fixed/R6 variant implicitly.
        if any(r['class']=='Folder' and r['properties'].get('Name') in ('R6','R15Fixed','R15ArtistIntent') for r in rows):
            raise ValueError(f'Body asset requires one explicit {folder} folder')
        heads=[r for r in rows if r['class']=='MeshPart' and r['properties'].get('Name')=='Head']
        specials=[r for r in rows if r['class']=='SpecialMesh']
        by_id={r['id']:r for r in rows}
        if not heads and sum(r['class']=='MeshPart' for r in rows)==0 and len(specials)==1:
            if any(r['class'] in ('Accessory','CharacterMesh') for r in rows):
                raise ValueError('Standalone head contains unsupported class')
            mesh=specials[0];parent=by_id.get(mesh.get('parent'))
            if parent is not None and not (
                parent.get('parent') not in by_id and (
                    parent['class']=='Model' or (parent['class']=='Part' and parent['properties'].get('Name')=='Head'))):
                raise ValueError('Standalone head SpecialMesh must be a root item or a root Model/Head child')
            mprops=copy.deepcopy(mesh['properties'])
            mesh_type=int(mprops.get('MeshType',5))
            if mesh_type==5 or 'MeshId' in mprops or 'MeshContent' in mprops:
                mprops['MeshContent']=_uri(mprops.get('MeshContent',mprops.get('MeshId')),'Head mesh',mesh_type!=5)
            else:
                mprops['MeshContent']=''
            mprops['TextureContent']=_uri(mprops.get('TextureContent',mprops.get('TextureId',mprops.get('TextureID',''))),'Head texture',True)
            mprops['Scale']=_vector(mprops.get('Scale',[1.0,1.0,1.0]),'Head mesh scale',True)
            mprops['Offset']=_vector(mprops.get('Offset',[0.0,0.0,0.0]),'Head mesh offset')
            mprops['VertexColor']=_vector(mprops.get('VertexColor',[1.0,1.0,1.0]),'Head vertex color')
            mprops['MeshType']=mesh_type
            attachments={}
            for child in rows:
                if child.get('parent')==mesh['id'] and child['class']=='Vector3Value':
                    aname=child['properties'].get('Name')
                    if not aname:continue
                    if aname in attachments:raise ValueError('Duplicate body attachment name')
                    pos=_vector(child['properties'].get('Value'),f'Head {aname}')
                    attachments[aname]={'position':pos,'rotation':[1.0,0.0,0.0,0.0,1.0,0.0,0.0,0.0,1.0]}
                elif parent is not None and parent['class']=='Part' and child.get('parent')==parent['id'] and child['class']=='Attachment':
                    ap=child['properties'];aname=ap.get('Name')
                    if not aname:continue
                    if aname in attachments:raise ValueError('Duplicate body attachment name')
                    attachments[aname]=copy.deepcopy(ap.get('CFrame',{'position':[0.0,0.0,0.0],'rotation':[1.0,0.0,0.0,0.0,1.0,0.0,0.0,0.0,1.0]}))
            attachments.setdefault(PRIMARY_ANCHOR['Head'],{'position':[0.0,-0.5,0.0],'rotation':[1.0,0.0,0.0,0.0,1.0,0.0,0.0,0.0,1.0]})
            default_size=[2.0,1.0,1.0] if mesh_type!=5 else [1.2,1.2,1.2]
            if parent is not None and parent['class']=='Part' and parent['properties'].get('size') is not None:
                default_size=_vector(parent['properties'].get('size'),'Head size',True)
            part_props={'Name':'Head','size':default_size,'Transparency':0.0}
            return {'asset_type':kind,'slot':BODY_TYPES[kind],'rig':rig,'variant':'StandaloneSpecialMeshHead',
                    'head_kind':'special_mesh','server_ownership_changed':False,'skinned':False,
                    'parts':[{'name':'Head','part_class':'SpecialMeshPart','properties':part_props,
                              'special_mesh':mprops,'attachments':attachments,'primary_anchor':PRIMARY_ANCHOR['Head'],
                              'child_classes':['SpecialMesh'],'model_instance_id':mesh['id'],
                              'visual_descendants':[copy.deepcopy(mesh)]}]}
        if len(heads)!=1 or sum(r['class']=='MeshPart' for r in rows)!=1:
            raise ValueError('Standalone head requires one MeshPart named Head')
        parent=by_id.get(heads[0].get('parent'))
        if parent is not None and not (parent['class']=='Model' and parent.get('parent') not in by_id):
            raise ValueError('Standalone head must be a root part or a root Model child')
        children=heads;folder='StandaloneHead'
    else:raise ValueError(f'Body asset requires one explicit {folder} folder')
    result={'asset_type':kind,'slot':BODY_TYPES[kind],'rig':rig,'variant':folder,
            'server_ownership_changed':False}
    if rig=='R6':
        if kind not in R6_ENUM:raise ValueError('R6 head rendering requires a separate head/face implementation')
        meshes=[r for r in children if r['class']=='CharacterMesh' and r['properties'].get('BodyPart')==R6_ENUM[kind]]
        if not meshes and allow_empty_r6 and not any(r['class']=='CharacterMesh' for r in children):
            result['character_mesh']=None
            result['blocky_default']=True
            return result
        if len(meshes)!=1:raise ValueError('R6 CharacterMesh does not uniquely match the selected body slot')
        props=meshes[0]['properties']
        result['character_mesh']={'BodyPart':props['BodyPart'],
            'MeshContent':_uri(props.get('MeshContent',props.get('MeshId')),'mesh'),
            'BaseTextureContent':_uri(props.get('BaseTextureContent',props.get('BaseTextureId')),'base texture',True),
            'OverlayTextureContent':_uri(props.get('OverlayTextureContent',props.get('OverlayTextureId')),'overlay texture',True)}
        return result
    parts=[]
    for name in R15_PARTS[kind]:
        matches=[r for r in children if r['class']=='MeshPart' and r['properties'].get('Name')==name]
        if len(matches)!=1:raise ValueError(f'Body slot requires exactly one {name}')
        part=matches[0];props=copy.deepcopy(part['properties'])
        props['size']=_vector(props.get('size'),name+' size',True)
        props['InitialSize']=_vector(props.get('InitialSize',props['size']),name+' initial size',True)
        props['JointOffset']=_vector(props.get('JointOffset',[0,0,0]),name+' joint offset')
        props['MeshContent']=_uri(props.get('MeshContent',props.get('MeshId')),name+' mesh')
        props['TextureContent']=_uri(props.get('TextureContent',props.get('TextureID','')),name+' texture',True)
        transparency=float(props.get('Transparency',0))
        if not math.isfinite(transparency) or not 0<=transparency<=1:raise ValueError('Invalid body transparency')
        props['Transparency']=transparency
        attachments={}
        for child in rows:
            if child.get('parent')!=part['id'] or child['class']!='Attachment':continue
            ap=child['properties'];aname=ap.get('Name')
            if aname in attachments:raise ValueError('Duplicate body attachment name')
            attachments[aname]=copy.deepcopy(ap.get('CFrame',{'position':[0,0,0],'rotation':[1,0,0,0,1,0,0,0,1]}))
        primary=PRIMARY_ANCHOR[name]
        if primary not in attachments:raise ValueError(f'Body part requires {primary}')
        descendants=[r['class'] for r in rows if r.get('parent')==part['id']]
        # Keep cage, face, and bone metadata for complete graph construction.
        # The existing rigid preview still checks/rejects unsupported children.
        visual_descendants=[];pending=[part['id']];seen={part['id']}
        while pending:
            parent=pending.pop()
            for child in rows:
                if child.get('parent')!=parent:continue
                if child['id'] in seen:raise ValueError('Cyclic body model hierarchy')
                seen.add(child['id']);pending.append(child['id'])
                visual_descendants.append(copy.deepcopy(child))
        parts.append({'name':name,'properties':props,'attachments':attachments,'primary_anchor':primary,
                      'child_classes':descendants,'model_instance_id':part['id'],
                      'visual_descendants':visual_descendants})
    result['parts']=parts
    result['skinned']=any(p['properties'].get('HasSkinnedMesh',False) for p in parts)
    return result
