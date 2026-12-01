"""Read-only lifecycle evidence from a previously decoded join capture."""
import argparse
import json
import hashlib
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parent


from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
def main():
    parser=argparse.ArgumentParser();parser.add_argument('capture',type=Path)
    args=parser.parse_args();capture=args.capture.resolve()
    allowed=(_data_root()/'game-udp').resolve()
    if not capture.is_relative_to(allowed):parser.error('Use a local game capture directory')
    replication=json.loads((capture/'replication-report.json').read_text())
    own=json.loads((capture/'own-character-candidates.json').read_text())
    preparation=json.loads((capture/'auto-skin-result.json').read_text())
    root=next((r for r in own if r['reference']==replication['own_character_reference']),None)
    groups={}
    for item in own:
        group=str(item.get('stream_offset','unknown'))
        groups.setdefault(group,Counter())[item['class']]+=1
    report={'capture':capture.name,'method':'Read-only inspection of decoded candidate records and measured helper stages.',
        'source_sha256':{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in
            ('session_currency_proxy.py','prepare_game_skin_test.py','game_skin_relay.py','decode_game_instances.py')},
        'character_reference':replication['own_character_reference'],
        'own_candidate_count':len(own),'own_candidate_classes':dict(Counter(r['class'] for r in own)),
        'character_record':{'class':root['class'],'reference':root['reference'],
            'stream_offset':root.get('stream_offset'),'encoding':root.get('encoding'),
            'property_names':[p['name'] for p in root['properties']]} if root else None,
        'creation_groups':{offset:dict(classes) for offset,classes in groups.items()},
        'readiness_timeline_seconds':preparation.get('readiness_timeline_seconds'),
        'stage_timings_seconds':preparation.get('stage_timings'),
        'architecture_findings':[
            'The UDP handler captures incoming data, then returns original data whenever no armed session plan is available.',
            'The preparer identifies the own character from already-recorded replication before building its update.',
            'The receive-only update appends creation records to a later incoming datagram; it does not replace the initial character creation graph.',
            'No supported render visibility gate or engine preloader is connected to this external proxy.',
            'Holding initial traffic until the measured late plan becomes available would add join latency; it is not a demonstrated seamless solution.'
        ],
        'limits':[
            'Candidate records are partial reverse-engineering results, not a complete replication implementation.',
            'Stream offsets do not measure GPU initialization or the first visible frame.',
            'No packet rewriting, character hiding, ownership changes or memory writes were performed by this audit.'
        ],'first_visible_frame_measured':False,'seamless_spawn_verified':False}
    output=_data_root()/'initial-spawn-lifecycle-audit.json'
    output.write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))

if __name__=='__main__':main()
