"""Record join-response field shapes only; never save values or alter traffic."""
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


def matches(host,target):
    route=urlsplit(target).path
    return host=='gamejoin.roblox.com' and route in (
        '/v1/join-game','/v1/join-game-instance','/v1/join-private-game','/v1/join-reserved-game')


def shape(value,depth=0):
    if depth>5:return {'type':'depth_limit'}
    if isinstance(value,dict):
        return {'type':'object','fields':{key:shape(item,depth+1) for key,item in list(value.items())[:128]
            if isinstance(key,str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',key)},
            'field_count':len(value)}
    if isinstance(value,list):return {'type':'array','length':len(value),
        'item_shapes':[shape(item,depth+1) for item in value[:2]]}
    if isinstance(value,str):
        # Some join responses nest the actual join configuration as JSON text.
        if value.lstrip().startswith('{'):
            try:parsed=json.loads(value)
            except ValueError:pass
            else:
                if isinstance(parsed,dict):return {'type':'json_string','shape':shape(parsed,depth+1)}
        return {'type':'string'}
    if value is None:return {'type':'null'}
    return {'type':'boolean' if type(value)==bool else 'number'}


def observe(session,target,status,headers,body):
    if not getattr(session,'capture_avatar_assets',False) or not matches(session.host,target):return
    try:
        from mitmproxy.net import encoding
        headers={str(k).lower():str(v) for k,v in headers}
        if len(body)>4*1024*1024:return
        decoded=encoding.decode(body,headers.get('content-encoding','identity'))
        if len(decoded)>4*1024*1024:return
        result={'scope':'join_response_shapes_only','status':int(status),'route':urlsplit(target).path,
            'response_shape':shape(json.loads(decoded)),'field_values_saved':False,'traffic_modified':False}
        target_path=Path(session.output)/'game-join-response-shape.json'
        target_path.parent.mkdir(parents=True,exist_ok=True)
        target_path.write_text(json.dumps(result,indent=2)+'\n')
        print('[GAME JOIN] Response field shapes saved; no field values recorded',flush=True)
    except (ValueError,UnicodeError,OSError,TypeError):
        print('[GAME JOIN] Field-shape inspection unavailable; forwarding unchanged',flush=True)
