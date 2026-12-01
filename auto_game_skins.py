"""Watch bounded game captures and prepare saved rigid accessories for each join."""
import argparse
import ctypes
import json
import time
from ctypes import wintypes
from pathlib import Path
from prepare_game_skin_test import prepare
from atomic_game_plan import publish
from xmodz_paths import diagnostics_root

ROOT=Path(__file__).resolve().parent


def watch(player_pid,resume_current=False):
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.OpenProcess(0x100000,False,player_pid)
    if not handle:raise ctypes.WinError(ctypes.get_last_error())
    # Historical sessions belong to other processes; only newly created markers
    # are eligible for this watcher.
    cutoff=time.time()-5
    if resume_current:
        markers=sorted((diagnostics_root()/'game-udp').glob('*/game-session-marker.json'))
        if markers:cutoff=min(cutoff,markers[-1].stat().st_mtime)
    done=set()
    deferred={}
    try:
        print('[AUTO SKINS] Waiting for a new game handshake',flush=True)
        while kernel.WaitForSingleObject(handle,0)==258:
            markers=sorted((diagnostics_root()/'game-udp').glob('*/game-session-marker.json'))
            pending=[marker for marker in markers if marker not in done and marker.stat().st_mtime>=cutoff]
            if not pending and markers:
                marker=markers[-1]
                waiting=deferred.get(marker,[])
                if waiting and all((diagnostics_root()/f'avatar-models/{asset}.rbxm').exists() for asset in waiting):
                    pending=[marker]
                    deferred.pop(marker,None)
            for marker in pending[-1:]:
                done.update(pending[:-1])
                done.add(marker)
                print('[AUTO SKINS] Preparing the current game session',flush=True)
                try:
                    result=prepare(player_pid,arm=True,timeout=45,expected_capture=marker.parent)
                    if result.get('deferred_model_assets'):
                        deferred[marker]=result['deferred_model_assets']
                        print('[AUTO SKINS] Available appearance updates prepared; remaining assets waiting for local model files',flush=True)
                    (marker.parent/'auto-skin-result.json').write_text(json.dumps(result,indent=2))
                    print('[AUTO SKINS] '+('Session candidate armed' if result['armed'] else 'No local appearance changes needed'),flush=True)
                    for item in result.get('unsupported_selected_assets',[]):
                        print(f'[AUTO SKINS] Unsupported selected type {item["asset_type"]}: asset {item["asset_id"]}',flush=True)
                except Exception as error:
                    result={'armed':False,'error':type(error).__name__+': '+str(error)[:160]}
                    (marker.parent/'auto-skin-result.json').write_text(json.dumps(result,indent=2))
                    try:publish(diagnostics_root()/'game-skin-status.json',{
                        'phase':'preparation_failed','capture':marker.parent.name,
                        'sent':False,'appearance_verified':False,'error':result['error']})
                    except OSError:pass
                    print('[AUTO SKINS] No changes applied: '+result['error'],flush=True)
            time.sleep(0.1)
    finally:kernel.CloseHandle(handle)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('player_pid',type=int)
    parser.add_argument('--resume-current',action='store_true')
    args=parser.parse_args();watch(args.player_pid,args.resume_current)
