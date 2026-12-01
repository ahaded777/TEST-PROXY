"""Read-only ownership check against Roblox's normal public inventory endpoint."""
import concurrent.futures
import json
import urllib.request
from urllib.error import HTTPError,URLError
from pathlib import Path
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parent


from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
def main():
    state=json.loads((_data_root()/'local-inventory.json').read_text())
    uid=str(state['activeUserId']);assets=state.get('localAvatars',{}).get(uid,{}).get('assets',[])
    def check(asset):
        aid=int(asset['id']);row={'asset_id':aid,'type':asset.get('assetType'),'owned':None}
        url=f'https://inventory.roblox.com/v1/users/{int(uid)}/items/Asset/{aid}/is-owned'
        try:
            with urllib.request.urlopen(url,timeout=8) as response:body=json.load(response)
            if isinstance(body,bool):row['owned']=body
            elif isinstance(body,dict) and isinstance(body.get('isOwned'),bool):row['owned']=body['isOwned']
            else:row['error']='Unexpected response shape'
        except HTTPError as error:row['error']=f'HTTP {error.code}'
        except (URLError,TimeoutError,ValueError,OSError) as error:row['error']=type(error).__name__
        return row
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:rows=list(pool.map(check,assets))
    report={'account':uid,'checked_utc':datetime.now(timezone.utc).isoformat(),'assets':rows,
        'owned_count':sum(r['owned'] is True for r in rows),
        'unowned_count':sum(r['owned'] is False for r in rows),
        'unknown_count':sum(r['owned'] is None for r in rows),
        'server_state_changed':False}
    (_data_root()/'selected-item-ownership.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!='assets'},indent=2))

if __name__=='__main__':main()
