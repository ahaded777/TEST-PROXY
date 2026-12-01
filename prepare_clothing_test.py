"""Prepare one isolated receive-side clothing test for a fresh Player session."""
import argparse
import json
from pathlib import Path
from build_game_skin_plan import build,CLASSIC_CLOTHING
from prepare_game_skin_test import prepare

ROOT=Path(__file__).resolve().parent



from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('player_pid',type=int)
    parser.add_argument('--arm',action='store_true')
    args=parser.parse_args()
    state=json.loads((_data_root()/'local-inventory.json').read_text())
    model=state.get('localAvatars',{}).get(str(state.get('activeUserId')),{} )
    assets=[a for a in model.get('assets',[]) if a.get('assetType',{}).get('id') in CLASSIC_CLOTHING]
    if not assets:raise ValueError('Select a classic shirt, pants, or T-shirt first')
    missing=[a['id'] for a in assets if not (_data_root()/f'avatar-models/{a["id"]}.rbxm').exists()]
    if missing:raise ValueError(f'Clothing model files missing: {missing}')
    # Existing helper verifies capture ownership, keys, own character and schema.
    result=prepare(args.player_pid,arm=False,timeout=45)
    capture=Path(result['capture'])
    candidate=build(capture,{'assets':assets},write_output=True,clothing_mode='isolated-new-instances')
    if candidate['added_accessories'] or candidate.get('emote_update_count') or not candidate['added_clothing']:
        raise ValueError('Isolated clothing test contains unexpected records')
    path=_data_root()/'game-skin-plan.json'
    plan=json.loads(path.read_text())
    plan.update(enabled=args.arm,test_mode='isolated-clothing-new-instances')
    temporary=path.with_suffix('.clothing.tmp');temporary.write_text(json.dumps(plan,indent=2));temporary.replace(path)
    print(json.dumps({'armed':args.arm,'clothing':candidate['added_clothing'],
        'batches':candidate['payload_batch_count'],'visual_verified':False},indent=2))


if __name__=='__main__':main()
