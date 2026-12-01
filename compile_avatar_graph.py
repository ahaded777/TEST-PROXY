"""Compile a Studio NPC visual graph against a recorded schema, offline only.

This creates a complete separate model candidate, not a live Player replacement.
No session keys are loaded, no packets are sent, and live plan paths are refused.
"""
import argparse
from collections import Counter
import copy
import json
from pathlib import Path

from build_game_skin_plan import make_instance,batch_records
from decode_game_instances import DecoderState
from local_clothing_preview import asset_id
from read_avatar_model import read_model

ROOT=Path(__file__).resolve().parent

from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
CONTENT_ALIASES={'MeshId':'MeshContent','TextureID':'TextureContent','TextureId':'TextureContent',
    'ShirtTemplate':'ShirtTemplateContent','PantsTemplate':'PantsTemplateContent',
    'CageMeshId':'CageMeshContent','ReferenceMeshId':'ReferenceMeshContent',
    'ColorMap':'ColorMapContent','NormalMap':'NormalMapContent','MetalnessMap':'MetalnessMapContent',
    'RoughnessMap':'RoughnessMapContent'}
RECOVERABLE={'SurfaceAppearance':{'ColorMap','NormalMap','MetalnessMap','RoughnessMap'},
             'WrapTarget':{'HSRAssetId'},'WrapLayer':{'HSRAssetId'}}
REF_REQUIREMENTS={'Motor6D':('Part0','Part1'),'Weld':('Part0','Part1'),
    'NoCollisionConstraint':('Part0','Part1'),'RigidConstraint':('Attachment0','Attachment1'),
    'AnimationConstraint':('Attachment0','Attachment1'),'BallSocketConstraint':('Attachment0','Attachment1')}
BODY_COLORS={'HeadColor':0,'TorsoColor':1,'LeftArmColor':2,'RightArmColor':3,'LeftLegColor':4,'RightLegColor':5}


def validate_graph(graph):
    if graph.get('scope')!='StudioNPCVisualGraph' or graph.get('format_version')!=1:
        raise ValueError('Expected a versioned Studio NPC visual graph')
    rows=graph.get('instances')
    if not isinstance(rows,list) or not 1<=len(rows)<=10000:raise ValueError('Invalid graph size')
    by={}
    for row in rows:
        identifier=row.get('id')
        if type(identifier)!=int or identifier<=0 or identifier in by:raise ValueError('Invalid/duplicate graph identifier')
        if not isinstance(row.get('properties'),dict):raise ValueError('Graph properties missing')
        if row.get('class') in ('Script','LocalScript','ModuleScript','Camera'):raise ValueError('Graph includes executable or camera nodes')
        by[identifier]=row
    roots=[r for r in rows if r.get('parent') is None]
    if len(roots)!=1 or roots[0]['class']!='Model':raise ValueError('Graph requires one Model root')
    root=roots[0]['id'];ordered=[];visited=set();active=set()
    def visit(identifier):
        if identifier in active:raise ValueError('Cyclic graph parentage')
        if identifier in visited:return
        if identifier not in by:raise ValueError('Missing graph parent')
        active.add(identifier);parent=by[identifier].get('parent')
        if parent is not None:visit(parent)
        active.remove(identifier);visited.add(identifier);ordered.append(by[identifier])
    for identifier in by:visit(identifier)
    for row in rows:
        for name,value in row['properties'].items():
            if isinstance(value,dict) and ('reference' in value or 'external' in value):
                if value.get('external') or value.get('reference') not in by:raise ValueError('Reference escapes the NPC graph')
        for name in REF_REQUIREMENTS.get(row['class'],()):
            value=row['properties'].get(name)
            if not isinstance(value,dict) or value.get('reference') not in by:raise ValueError(f'Unbound {row["class"]}.{name}')
    return ordered,by,root


def cached_fields(model_paths):
    """Index source visual fields by mesh identity, never by accessory order."""
    fields={}
    for path in model_paths:
        rows=read_model(path);by={r['id']:r for r in rows}
        for row in rows:
            if row['class'] not in RECOVERABLE:continue
            ancestor=by.get(row.get('parent'));seen=set()
            while ancestor and ancestor['class'] not in ('Part','MeshPart'):
                if ancestor['id'] in seen:raise ValueError('Cyclic cached asset hierarchy')
                seen.add(ancestor['id']);ancestor=by.get(ancestor.get('parent'))
            if not ancestor:continue
            prop=ancestor['properties'];mesh=prop.get('MeshId',prop.get('MeshContent'))
            if ancestor['class']=='Part':
                special=[r for r in rows if r['class']=='SpecialMesh' and r.get('parent')==ancestor['id']]
                if len(special)!=1:continue
                mesh=special[0]['properties'].get('MeshId',special[0]['properties'].get('MeshContent'))
            mesh_id=asset_id(mesh)
            if not mesh_id:continue
            for name in RECOVERABLE[row['class']]:
                # These URI properties default to empty in catalog model files.
                value=row['properties'].get(name,row['properties'].get(CONTENT_ALIASES.get(name,''),''))
                if not isinstance(value,str):raise ValueError('Object-backed cached visual content is unsupported')
                canonical=f'rbxassetid://{asset_id(value)}' if value and asset_id(value) else value
                values=fields.setdefault((mesh_id,row['class'],name),set());values.add(canonical)
    return fields


def recover_fields(graph,model_paths,*,strict=True):
    graph=copy.deepcopy(graph);rows=graph['instances'];by={r['id']:r for r in rows}
    fields=cached_fields(model_paths);recovered=[];unresolved=[]
    for missing in graph.get('unreadable',[]):
        row=by.get(missing['id'])
        if row is None:continue
        name=missing['property'];value=None;source=None
        if row['class']=='MeshPart' and name=='InitialSize':
            original=[r for r in rows if r.get('parent')==row['id'] and r['class']=='Vector3Value'
                      and r['properties'].get('Name')=='OriginalSize']
            if len(original)==1:
                value=original[0]['properties'].get('Value');source='native_OriginalSize_child'
        elif name in RECOVERABLE.get(row['class'],set()):
            parent=by.get(row.get('parent'));seen=set()
            while parent and parent['class'] not in ('Part','MeshPart'):
                if parent['id'] in seen:raise ValueError('Cyclic snapshot ancestry')
                seen.add(parent['id']);parent=by.get(parent.get('parent'))
            if parent:
                mesh=asset_id(parent['properties'].get('MeshId',parent['properties'].get('MeshContent')))
                candidates=fields.get((mesh,row['class'],name),set())
                if len(candidates)==1:value=next(iter(candidates));source='matching_cached_mesh_identity'
        if value is None:unresolved.append(missing)
        else:
            row['properties'][name]=value;recovered.append({**missing,'source':source})
    if unresolved and strict:raise ValueError('Unresolved visual fields: '+', '.join(sorted({x['class']+'.'+x['property'] for x in unresolved})))
    graph['unreadable']=unresolved
    return graph,recovered


def compile_graph(graph,schema,first_id=9000000,model_paths=()):
    graph=copy.deepcopy(graph)
    validate_graph(graph)
    graph,recovered=recover_fields(graph,model_paths)
    rows,by,root=validate_graph(graph)
    if type(first_id)!=int or first_id<=0 or first_id+len(rows)>0xffffffff:raise ValueError('Invalid candidate ID range')
    mapping={row['id']:first_id+i for i,row in enumerate(rows)}
    classes={c.name:c for c in schema.instances};records=[];omitted=[]
    for row in rows:
        cls=classes.get(row['class'])
        if cls is None:raise ValueError('Class is absent from recorded schema: '+row['class'])
        available={p.name:p for p in cls.properties};properties={}
        for name,value in row['properties'].items():
            if row['class']=='HumanoidDescription' and name in BODY_COLORS and name not in available:
                children=[r for r in rows if r.get('parent')==row['id'] and r['class']=='BodyPartDescription'
                          and r['properties'].get('BodyPart')==BODY_COLORS[name]]
                if len(children)!=1 or children[0]['properties'].get('Color')!=value:
                    raise ValueError('Description color has no matching replicated BodyPartDescription: '+name)
                omitted.append({'id':row['id'],'property':name,'reason':'color preserved by matching BodyPartDescription child'});continue
            if row['class']=='Bone' and name=='Transform':
                omitted.append({'id':row['id'],'property':name,'reason':'local animation state, not a replicated Bone property'});continue
            target='size' if name=='Size' else CONTENT_ALIASES.get(name,name)
            if row['class']=='Humanoid' and name=='Health':target='Health_XML'
            if name=='Color' and row['class'] in ('Part','MeshPart'):
                target='Color3uint8';value=[round(x*255) for x in value]
            if row['class']=='ShirtGraphic' and name=='Graphic':target='TextureContent'
            if row['class']=='Decal' and name=='Texture':target='TextureContent'
            if target not in available:raise ValueError(f'Unmapped visual field: {row["class"]}.{name}')
            prop=available[target]
            if prop.type_id==28:
                if value is None:continue
                if not isinstance(value,dict) or value.get('reference') not in mapping:raise ValueError('Invalid object reference')
                value=mapping[value['reference']]
            if prop.type_id==33 and isinstance(value,str) and value and asset_id(value):value=f'rbxassetid://{asset_id(value)}'
            if target in properties and properties[target]!=value:raise ValueError('Conflicting content aliases')
            properties[target]=value
        if 'numExpectedDirectChildren' in available:
            properties['numExpectedDirectChildren']=sum(r.get('parent')==row['id'] for r in rows)
        records.append(make_instance(schema,row['class'],mapping[row['id']],mapping.get(row.get('parent')),properties))
    batches=batch_records(records)
    counts=dict(Counter(r['class'] for r in rows))
    return {'enabled':False,'experimental':True,'execution_scope':'offline_full_avatar_graph',
        'replaces_existing_player':False,'wire_acceptance_verified':False,'visible_appearance_verified':False,
        'model_root_id':mapping[root],'instance_count':len(rows),'class_counts':counts,
        'payloads_hex':[b.hex() for b in batches],'constructor_round_trips_passed':len(records),
        'payload_bytes':sum(map(len,batches)),'recovered_fields':recovered,'omitted_fields':omitted,
        'added_body_parts':[{'name':r['properties']['Name'],'instance_id':mapping[r['id']]}
            for r in rows if r['class'] in ('Part','MeshPart') and r.get('parent')==root and r['properties'].get('Name')!='HumanoidRootPart']}


def inspect_graph(graph,schema,model_paths=()):
    """Check the available fields without inventing missing engine metadata.

    An inspection never exports packet bytes, even when all public fields
    round-trip. Missing internal fields still prevent the strict compiler.
    """
    validate_graph(graph)
    resolved,recovered=recover_fields(graph,model_paths,strict=False)
    unresolved=resolved['unreadable']
    resolved['unreadable']=[]
    candidate=compile_graph(resolved,schema)
    return {key:value for key,value in candidate.items() if key!='payloads_hex'} | {
        'artifact_kind':'inspection_only','visual_fields_complete':not unresolved,
        'unresolved_fields':unresolved,'recovered_fields':recovered,
        'limitations':['Constructor checks cover available fields only.',
            'No live character replacement or rendering has been verified.',
            'No replication payloads are exported by inspection.']}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('graph',type=Path);parser.add_argument('capture',type=Path)
    parser.add_argument('--model-root',type=Path,default=_data_root()/'avatar-models')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--inspect',action='store_true',help='Report unresolved fields without exporting any packet bytes')
    args=parser.parse_args()
    if args.output.resolve()==(_data_root()/'game-skin-plan.json').resolve():parser.error('Offline graph cannot replace the live plan')
    state=DecoderState();state.load_schema(args.capture/'network-schema.json')
    graph=json.loads(args.graph.read_text())
    # Use only current selected catalog models as metadata references.
    saved=json.loads((_data_root()/'local-inventory.json').read_text())
    avatar=saved['localAvatars'][str(saved['activeUserId'])]
    models=[args.model_root/f'{a["id"]}.rbxm' for a in avatar['assets'] if (args.model_root/f'{a["id"]}.rbxm').exists()]
    result=(inspect_graph if args.inspect else compile_graph)(graph,state.schema,model_paths=models)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k in ('enabled','execution_scope','instance_count','class_counts','constructor_round_trips_passed','payload_bytes')}))
