"""Canonical local preview state and schema-aware avatar response projections."""
import copy
import re
import hashlib
import json

COLOR_KEYS=('headColor','torsoColor','rightArmColor','leftArmColor','rightLegColor','leftLegColor')

def fingerprint(model):
    """Stable identity shared by saved selections and creator descriptions."""
    return hashlib.sha256(json.dumps(canonical(model),sort_keys=True,allow_nan=False).encode()).hexdigest()

def rgb_colors(model):
    source=model.get('bodyColors',{})
    legacy=model.get('bodyColor3s',{})
    source=source if isinstance(source,dict) else {}
    legacy=legacy if isinstance(legacy,dict) else {}
    result={}
    for key in COLOR_KEYS:
        value=source.get(key,source.get(key+'3',legacy.get(key+'3',legacy.get(key))))
        if isinstance(value,str) and re.fullmatch(r'#?[0-9a-fA-F]{6}',value):
            result[key]=value.lstrip('#').lower()
    return result

def canonical(model):
    if not isinstance(model,dict):raise ValueError('Avatar model must be an object')
    result=copy.deepcopy(model)
    colors=rgb_colors(model)
    if colors:
        result['bodyColors']=colors
        result.pop('bodyColor3s',None)
    # A bundle and a standalone item can describe the same asset. Retain its
    # position, combine metadata, and do not create duplicate equipped entries.
    assets=result.get('assets')
    if isinstance(assets,list):
        rows=[];indices={}
        for item in assets:
            if not isinstance(item,dict) or 'id' not in item:
                rows.append(item);continue
            key=str(item['id'])
            if key in indices:rows[indices[key]].update(item)
            else:indices[key]=len(rows);rows.append(item)
        result['assets']=rows
    return result

def project_flat(model,response):
    result=copy.deepcopy(response);model=canonical(model)
    for key in ('assets','scales','playerAvatarType'):
        if key in model:result[key]=copy.deepcopy(model[key])
    colors=rgb_colors(model)
    if colors:
        result['bodyColor3s']={key+'3':value for key,value in colors.items()}
        # Some local preview projections use RGB bodyColors directly. Preserve
        # numeric legacy palettes when no verified RGB-to-palette mapping exists.
        existing=result.get('bodyColors')
        if isinstance(existing,dict) and any(isinstance(v,str) and re.fullmatch(r'#?[0-9a-fA-F]{6}',v) for v in existing.values()):
            result['bodyColors']=copy.deepcopy(colors)
    kinds={a.get('assetType',{}).get('id') for a in model.get('assets',[]) if isinstance(a,dict) and isinstance(a.get('assetType'),dict)}
    if 11 in kinds and 'defaultShirtApplied' in result:result['defaultShirtApplied']=False
    if 12 in kinds and 'defaultPantsApplied' in result:result['defaultPantsApplied']=False
    return result
