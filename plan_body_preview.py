"""Export an offline body candidate. This command cannot arm a game relay."""
import argparse
import json
from pathlib import Path
from build_game_skin_plan import build


def export(capture,avatar,output,mode='rigid-r15'):
    output=Path(output).resolve()
    live=Path(__file__).resolve().parent/'diagnostics/game-skin-plan.json'
    if output==live.resolve():raise ValueError('Offline export cannot replace the live appearance plan')
    result=build(Path(capture),avatar_override=avatar,write_output=False,return_plan=True,body_preview_mode=mode)
    plan=result.pop('prepared_plan')
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps({'summary':result,'offline_plan':plan},indent=2),encoding='utf8')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture',type=Path)
    parser.add_argument('--avatar',required=True,type=Path,help='Explicit avatar model JSON; not a key/traffic file')
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--mode',choices=['rigid-r15','r6-character-mesh'],default='rigid-r15')
    args=parser.parse_args()
    print(json.dumps(export(args.capture,json.loads(args.avatar.read_text()),args.output,args.mode),indent=2))
