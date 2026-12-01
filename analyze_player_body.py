"""Read-only audit of installed Player files and private avatar captures."""
import hashlib
import json
from collections import Counter
from pathlib import Path
import sys
from roblox_runtime import installed_binaries,resource_directory
from read_avatar_model import read_model

ROOT=Path(__file__).resolve().parent

from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
INSTALL=resource_directory()
terms=['HumanoidDescription','BodyPartDescription','ApplyDescriptionAsync',
    'Humanoid::ApplyDescription() can only be called by the backend server',
    'Humanoid::ApplyDescription() on a server-created Humanoid can only be called on the server',
    'ShirtTemplateContent','PhysicalConfigData','AnimationConstraint','HasSkinnedMesh',
    'WrapTarget','FaceControls','InitDeserializedChangePropertyItemFields']
report={'method':'static files, recorded JSON schemas and authenticated capture comparison',
    'executable_modified':False,'process_memory_written':False,'traffic_modified':False,
    'binaries':[],'local_models':[],'captures':[],'response_shapes':{}}
for path in installed_binaries():
    name=path.name;data=path.read_bytes();pe=None
    if sys.platform=='win32':
        import pefile
        pe=pefile.PE(data=data,fast_load=True)
    literals=[]
    for term in terms:
        pos=data.find(term.encode())
        if pos>=0:literals.append({'literal':term,'file_offset':hex(pos),'rva':hex(pe.get_rva_from_offset(pos)) if pe else None,
            'occurrences':data.count(term.encode())})
    report['binaries'].append({'name':name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),
        'literals':literals,'literal_presence_does_not_prove_execution':True})
for relative in ('content/avatar/characterR15.rbxm','content/avatar/characterR15DynamicHeadV2.rbxm',
                 'content/avatar/unification/R15.rbxm','content/avatar/defaultDynamicHead.rbxm'):
    path=INSTALL/relative
    if not path.exists():continue
    entry={'file':relative,'bytes':path.stat().st_size}
    try:
        rows=read_model(path)
        entry['classes']=dict(Counter(x['class'] for x in rows))
        entry['geometry_parts']=[{'class':x['class'],'name':x['properties'].get('Name'),
            'skinned':x['properties'].get('HasSkinnedMesh')} for x in rows if x['class'] in ('Part','MeshPart','SpecialMesh')]
    except Exception as e:entry['decoder_error']=type(e).__name__+': '+str(e)
    report['local_models'].append(entry)
for dirname in ('20261129-142719_8042443d','20261129-143605_0df051e9',
                '20261129-143756_df3c96d5','20261129-144636_81d00c5c'):
    capture=_data_root()/'game-udp'/dirname
    if not (capture/'quic-report.json').exists():continue
    crypto=json.loads((capture/'quic-report.json').read_text())
    replication=json.loads((capture/'replication-report.json').read_text())
    table=json.loads((capture/'shared-data-table.json').read_text())
    own=json.loads((capture/'own-character-candidates.json').read_text())
    report['captures'].append({'directory':dirname,'authenticated_packets':crypto['authenticated_application_packets'],
        'authentication_failures':crypto['failed_application_packets'],'own_classes':replication['own_character_classes'],
        'shared_definitions':len(table),'unresolved_own_records':sum(bool(x.get('unresolved_shared_string_hashes')) for x in own)})
inventory=json.loads((_data_root()/'local-inventory.json').read_text())
for name in ('avatar-equip-request-sample.json','outfit-create-payload.json','avatar-inventory-sample.json','avatar-fetch-sample.json'):
    path=_data_root()/name
    if not path.exists():continue
    value=json.loads(path.read_text());body=value.get('body',value) if isinstance(value,dict) else value
    report['response_shapes'][name]={'root_type':type(body).__name__,
        'root_fields':sorted(body) if isinstance(body,dict) else [],'historical_sample':True}
uid=str(inventory.get('activeUserId'))
report['response_shapes']['current_real_account_http_baseline_available']=uid in inventory.get('avatarBaselines',{})
report['limitations']=[
    'Binary literals establish string presence, not recovered function behavior.',
    'Prior loaded .text inspection read zero bytes; no runtime disassembly was obtained.',
    'Captures are partial candidate decoding, not a complete implementation of replication.',
    'Reading body data is distinct from serializing and applying a replacement.',
    'Current passive account HTTP avatar baseline was not saved; historical request shapes are not its response.']
report['implementation_gaps']=[
    'No full-body replacement serializer or validated deletion/rebinding sequence.',
    'Body replacement requires coordinated geometry, attachments, materials, wrap targets, descriptions and rig settings.',
    'Content property-update attempt failed in the live Player; kept disabled.',
    'Respawns, custom character controllers and arbitrary game rigs are not validated.']
output=_data_root()/'reverse-engineering/player-body-audit.json'
output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,indent=2),encoding='utf8')
print('Report:',output)
print('Binary literals:',[(b['name'],len(b['literals'])) for b in report['binaries']])
print('Models:',[(m['file'],m.get('classes',m.get('decoder_error'))) for m in report['local_models']])
print('Captures:',len(report['captures']),'authenticated packets:',sum(c['authenticated_packets'] for c in report['captures']))
