"""Compare selected components with API projections and recorded server evidence."""
import json
from pathlib import Path
from collections import Counter
import avatar_model
import local_outfits
from local_inventory import LocalInventory
from build_game_skin_plan import ACCESSORY_TYPES

ROOT=Path(__file__).resolve().parent

from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
ANIMATION_TYPES=set(range(48,57))|{61,78}
BODY_TYPES={17,27,28,29,30,31,79}

def main():
    state=json.loads((_data_root()/'local-inventory.json').read_text());uid=str(state['activeUserId'])
    raw=state.get('localAvatars',{}).get(uid,{})
    model=avatar_model.canonical(raw)
    expected={a['id'] for a in model.get('assets',[])}
    inv=object.__new__(LocalInventory);inv.data=state
    flat=avatar_model.project_flat(model,{'assets':[],'bodyColor3s':{}})
    profile=inv.profile_avatar('avatar.roblox.com',f'/v2/avatar/avatar-fetch/?userId={uid}',{'assetAndAssetTypeIds':[]})
    profile_ids={a['assetId'] for a in profile.get('assetAndAssetTypeIds',[])}|set(profile.get('animationAssetIds',{}).values())
    outfit=local_outfits.details({'id':1,'name':'audit','avatarModel':model},4)
    captures=sorted((_data_root()/'game-udp').glob('*/own-character-candidates.json'))
    evidence=set();capture=None
    if captures:
        capture=captures[-1].parent.name
        for row in json.loads(captures[-1].read_text()):
            for prop in row.get('properties',[]):
                if prop['name'] in {'AssetId','SourceAssetId','Shirt','Pants','Head','Torso','LeftArm','RightArm','LeftLeg','RightLeg',
                    'ClimbAnimation','FallAnimation','IdleAnimation','JumpAnimation','RunAnimation','SwimAnimation','WalkAnimation','MoodAnimation'}:
                    value=str(prop.get('value','')).strip("'\"")
                    if value.isdigit() and int(value)>0:evidence.add(int(value))
    rows=[]
    for asset in model.get('assets',[]):
        kind=asset.get('assetType',{});kind=kind.get('id') if isinstance(kind,dict) else kind
        rows.append({'asset_id':asset['id'],'name':asset.get('name'),'asset_type':kind,
            'category':'body_or_head' if kind in BODY_TYPES else 'animation' if kind in ANIMATION_TYPES else
                       'classic_clothing' if kind in (2,11,12) else 'layered_clothing' if kind in set(range(64,73)) else 'accessory_or_other',
            'included_in_preview_model':True,
            'present_in_recorded_server_asset_evidence':asset['id'] in evidence,
            'local_game_serializer':'implemented_visual_unverified' if kind in ACCESSORY_TYPES or kind==61 else 'not_implemented',
            'rendered_frame_verified':False})
    counts=Counter(str(a['id']) for a in raw.get('assets',[]))
    report={'account':uid,'selected_rig':model.get('playerAvatarType'),'selected_scales':model.get('scales'),
        'selected_rgb_colors':avatar_model.rgb_colors(model),'server_capture':capture,
        'selected_count':len(expected),'duplicate_asset_ids':[key for key,count in counts.items() if count>1],
        'flat_preview_complete':{a['id'] for a in flat.get('assets',[])}==expected,
        'profile_preview_complete':profile_ids==expected,
        'saved_outfit_projection_complete':{a['id'] for a in outfit['avatarModel'].get('assets',[])}==expected,
        'components':rows,'server_state_changed':False,
        'limits':['API equality does not establish rendered equality.',
            'Server evidence is from original captured replication before the local receive-only transformation.',
            'Mesh geometry, hands/feet, joints, animation playback and first visible frame need engine/visual verification.',
            'Local game body/head/classic-clothing replacement is still unimplemented.']}
    (_data_root()/'avatar-component-coverage.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!='components'},indent=2))

if __name__=='__main__':main()
