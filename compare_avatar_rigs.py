"""Compare genuine server-created character graphs without editing live data."""
import argparse
import ast
import json
from collections import Counter
from pathlib import Path


def graph(capture):
    rows=json.loads((Path(capture)/'own-character-candidates.json').read_text())
    by_ref={r['reference']:r for r in rows};paths={};visiting=set()
    def path(ref):
        if ref in paths:return paths[ref]
        if ref not in by_ref:return '<external>'
        if ref in visiting:raise ValueError('Character graph contains a cycle')
        visiting.add(ref);row=by_ref[ref]
        try:name=ast.literal_eval(row.get('name') or "''")
        except (ValueError,SyntaxError):name=row.get('name') or row['class']
        name=name or row['class']
        siblings=sorted(r['instance_id'] for r in rows if r.get('parent')==row.get('parent') and r['class']==row['class'] and r.get('name')==row.get('name'))
        suffix=f'#{siblings.index(row["instance_id"])}' if len(siblings)>1 else ''
        result=path(row.get('parent'))+'/'+row['class']+':'+str(name)+suffix
        visiting.remove(ref);paths[ref]=result;return result
    def normalize(value):
        if isinstance(value,str) and value in by_ref:return path(value)
        return value
    result={}
    for row in rows:
        result[path(row['reference'])]={'class':row['class'],'properties':{
            p['name']:{'type':p['type'],'value':normalize(p['value'])} for p in row['properties']
            if not (p['name']=='CFrame' and row['class'] in ('Part','MeshPart'))}}
    return result


def compare(before,after):
    a,b=graph(before),graph(after);changed=[]
    for key in sorted(a.keys()&b.keys()):
        props={name:{'before':a[key]['properties'].get(name),'after':b[key]['properties'].get(name)}
            for name in a[key]['properties'].keys()|b[key]['properties'].keys()
            if a[key]['properties'].get(name)!=b[key]['properties'].get(name)}
        if props:changed.append({'path':key,'class':b[key]['class'],'properties':props})
    return {'before_capture':str(before),'after_capture':str(after),'traffic_modified':False,
        'changed_instances_by_class':dict(Counter(r['class'] for r in changed)),
        'changed_instances':changed,'added_instances':{k:b[k] for k in sorted(b.keys()-a.keys())},
        'removed_instances':{k:a[k] for k in sorted(a.keys()-b.keys())}}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before');parser.add_argument('after');parser.add_argument('--output',required=True)
    args=parser.parse_args();result=compare(args.before,args.after)
    Path(args.output).write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps({'changed_by_class':result['changed_instances_by_class'],
        'added':len(result['added_instances']),'removed':len(result['removed_instances'])},indent=2))
