"""Collect only the harness's structured result lines from a local Studio log."""
import argparse
import json
from pathlib import Path


def collect(path):
    summaries=[];cases=[];chunks=[];malformed=0
    for line in Path(path).read_text(encoding='utf8',errors='replace').splitlines():
        for marker,destination in (('AVATAR_BODY_TEST_RESULT ',cases),('AVATAR_BODY_TEST_SUMMARY ',summaries),
                                   ('AVATAR_BODY_TEST_RESULT_CHUNK ',chunks)):
            if marker not in line:continue
            try:destination.append(json.loads(line.split(marker,1)[1]))
            except ValueError:malformed+=1
    if not summaries:return {'complete':False,'reason':'No structured harness summary yet','malformed_lines':malformed}
    latest=summaries[-1];run=latest['runId'];matched=[c for c in cases if c.get('runId')==run]
    grouped={};invalid=set()
    for chunk in chunks:
        if chunk.get('runId')!=run:continue
        try:
            key=chunk['resultIndex'];index=chunk['index'];total=chunk['total'];data=chunk['data']
            if not all(type(v) is int and v>0 for v in (key,index,total)) or index>total or not isinstance(data,str):
                raise ValueError('Invalid chunk')
            group=grouped.setdefault(key,{'total':total,'parts':{}})
            if group['total']!=total or (index in group['parts'] and group['parts'][index]!=data):invalid.add(key)
            group['parts'][index]=data
        except (KeyError,TypeError,ValueError):malformed+=1
    for key,group in sorted(grouped.items()):
        if key in invalid or set(group['parts'])!=set(range(1,group['total']+1)):continue
        try:
            result=json.loads(''.join(group['parts'][i] for i in range(1,group['total']+1)))
            if result.get('runId')!=run:raise ValueError('Chunk run mismatch')
            matched.append(result)
        except (ValueError,AttributeError):malformed+=1
    return {'summary':latest,'results':matched,'complete':bool(latest.get('complete')) and len(matched)==latest['results'],
        'malformed_lines':malformed,'proxy_transport_verified':False,'account_writes':False}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('studio_log',type=Path);parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args();data=collect(args.studio_log)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(data,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in data.items() if k!='results'},indent=2))
