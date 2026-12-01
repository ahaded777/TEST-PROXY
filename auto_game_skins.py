"""Watch bounded game captures and prepare saved rigid accessories for each join."""
import argparse
import json
import time
from pathlib import Path
from prepare_game_skin_test import prepare,UnsupportedSession,IncompleteAppearance
from atomic_game_plan import publish
import psutil

ROOT=Path(__file__).resolve().parent



from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
def retry_snapshot(marker):
    files=[marker.parent/name for name in ('packets.hex','metadata.jsonl','quic-session.keys')]
    files.extend(ROOT/name for name in ('diagnostics/roblox-tls.keys','diagnostics/local-inventory.json'))
    result=[]
    for path in files:
        try:
            stat=path.stat();result.append((stat.st_mtime_ns,stat.st_size))
        except FileNotFoundError:result.append(None)
    return tuple(result)


def retry_ready(previous,current,now):
    return previous is not None and now>=previous[0] and current!=previous[1]


def watch(player_pid,resume_current=False):
    player=psutil.Process(player_pid)
    created=player.create_time()
    def alive():
        try:return player.is_running() and player.create_time()==created and player.status()!=psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:return False
    # Historical sessions belong to other processes; only newly created markers
    # are eligible for this watcher.
    cutoff=time.time()-5
    if resume_current:
        markers=sorted((_data_root()/'game-udp').glob('*/game-session-marker.json'))
        if markers:cutoff=min(cutoff,markers[-1].stat().st_mtime)
    done=set()
    deferred={}
    retries={}
    try:
        print('[AUTO SKINS] Waiting for a new game handshake',flush=True)
        while alive():
            markers=sorted((_data_root()/'game-udp').glob('*/game-session-marker.json'))
            pending=[marker for marker in markers if marker not in done and marker.stat().st_mtime>=cutoff]
            if not pending:
                # A newer CDN handshake must not strand an older game session
                # whose keys or selected model files have just arrived.
                for marker in markers:
                    if marker not in retries and marker not in deferred:
                        continue
                    ready=retry_ready(retries.get(marker),retry_snapshot(marker),time.monotonic())
                    waiting=deferred.get(marker,[])
                    if waiting and all((_data_root()/f'avatar-models/{asset}.rbxm').exists() for asset in waiting):
                        ready=True
                        deferred.pop(marker,None)
                    if ready:pending.append(marker)
            for marker in pending[:1]:
                done.add(marker)
                print('[AUTO SKINS] Preparing the current game session',flush=True)
                try:
                    result=prepare(player_pid,arm=True,timeout=45,expected_capture=marker.parent)
                    retries.pop(marker,None)
                    if result.get('deferred_model_assets'):
                        deferred[marker]=result['deferred_model_assets']
                        print('[AUTO SKINS] Available appearance updates prepared; remaining assets waiting for local model files',flush=True)
                    (marker.parent/'auto-skin-result.json').write_text(json.dumps(result,indent=2))
                    print('[AUTO SKINS] '+('Session candidate armed' if result['armed'] else 'No local appearance changes needed'),flush=True)
                    for item in result.get('unsupported_selected_assets',[]):
                        print(f'[AUTO SKINS] Unsupported selected type {item["asset_type"]}: asset {item["asset_id"]}',flush=True)
                except IncompleteAppearance as error:
                    retries[marker]=(time.monotonic()+2,retry_snapshot(marker))
                    if error.deferred:deferred[marker]=error.deferred
                    else:deferred.pop(marker,None)
                    result={'armed':False,'reason':'incomplete_selected_appearance','error':str(error),
                        'unsupported_selected_assets':error.unsupported,'deferred_model_assets':error.deferred,
                        'selected_asset_coverage_complete':False,'appearance_verified':False}
                    publish(marker.parent/'auto-skin-result.json',result)
                    publish(_data_root()/'game-skin-status.json',{
                        'phase':'incomplete_appearance_blocked','capture':marker.parent.name,
                        'sent':False,'appearance_verified':False,'error':str(error)})
                    print('[AUTO SKINS] No partial outfit armed: '+str(error),flush=True)
                except UnsupportedSession as error:
                    retries.pop(marker,None)
                    result={'armed':False,'reason':'unsupported_application_protocol','error':str(error),
                        'appearance_verified':False}
                    publish(marker.parent/'auto-skin-result.json',result)
                    print('[AUTO SKINS] Ignoring HTTP/3 candidate; no character replication was verified',flush=True)
                except Exception as error:
                    retries[marker]=(time.monotonic()+2,retry_snapshot(marker))
                    result={'armed':False,'error':type(error).__name__+': '+str(error)[:160]}
                    (marker.parent/'auto-skin-result.json').write_text(json.dumps(result,indent=2))
                    try:publish(_data_root()/'game-skin-status.json',{
                        'phase':'preparation_failed','capture':marker.parent.name,
                        'sent':False,'appearance_verified':False,'error':result['error']})
                    except OSError:pass
                    print('[AUTO SKINS] No changes applied: '+result['error'],flush=True)
            time.sleep(0.1)
    finally:
        print('[AUTO SKINS] Watcher stopped',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('player_pid',type=int)
    parser.add_argument('--resume-current',action='store_true')
    args=parser.parse_args();watch(args.player_pid,args.resume_current)
