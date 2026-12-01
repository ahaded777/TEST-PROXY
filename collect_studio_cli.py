"""Collect one complete bounded report from the local Studio CLI wrapper."""
import argparse
import json
import re
from pathlib import Path


def collect(path,expected_scope='StudioNPC'):
    parts=[];ends=[];malformed=0
    for line in Path(path).read_text(encoding='utf8',errors='replace').splitlines():
        for marker,items in (('AVATAR_CLI_REPORT_PART ',parts),('AVATAR_CLI_REPORT_END ',ends)):
            match=re.search(r'(?:^|\]\s+)'+re.escape(marker),line)
            if match is None:continue
            try:items.append(json.loads(line[match.end():]))
            except ValueError:malformed+=1
    failure={'complete':False,'proxy_transport_verified':False,'account_writes':False,'malformed_lines':malformed}
    if not ends:return {**failure,'reason':'No complete Studio CLI report yet'}
    end=ends[-1]
    try:
        run=end['id'];total=end['total']
        if not isinstance(run,str) or type(total)!=int or not 1<=total<=100000:raise ValueError('Invalid report end')
        matched={}
        for part in parts:
            if part.get('id')!=run:continue
            index=part['index'];value=part['data']
            if (type(index)!=int or not 1<=index<=total or part.get('total')!=total or
                    not isinstance(value,str) or len(value.encode('utf8'))>240):raise ValueError('Invalid report chunk')
            if index in matched and matched[index]!=value:raise ValueError('Conflicting report chunk')
            matched[index]=value
        if set(matched)!=set(range(1,total+1)):raise ValueError('Incomplete report chunks')
        report=json.loads(''.join(matched[i] for i in range(1,total+1)))
        if not isinstance(report,dict) or report.get('scope')!=expected_scope:raise ValueError('Wrong report scope')
        results=report.get('results',[])
        if not isinstance(results,list) or not all(isinstance(r,dict) for r in results):raise ValueError('Invalid case results')
        complete=report.get('complete') is True and bool(results)
        passed=complete and all(r.get('passed') is True for r in results)
        return {'complete':complete,'all_cases_passed':passed,'case_count':len(results),'report':report,
                'proxy_transport_verified':False,'account_writes':False,'malformed_lines':malformed}
    except (ValueError,KeyError,TypeError,AttributeError) as error:return {**failure,'reason':str(error)}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log',type=Path);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--scope',choices=['StudioNPC','StudioPlayerAppearance','OwnedGamePreviewAccess','OwnedGamePreviewInstallation'],default='StudioNPC')
    args=parser.parse_args();result=collect(args.log,args.scope)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='report'}))
