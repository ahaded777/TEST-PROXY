"""Watch bounded game captures and prepare saved rigid accessories for each join."""
import argparse
import json
import os
import time
from pathlib import Path
from prepare_game_skin_test import prepare,UnsupportedSession,IncompleteAppearance,SupersededSession
from atomic_game_plan import publish
from game_capture_index import session_markers,modified_since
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


def current_verified_capture(markers, player_pid):
    for marker in reversed(markers):
        try:
            data = json.loads(marker.read_text())
            if data.get('replication_verified') and data.get('player_pid') == player_pid:
                report = json.loads((marker.parent/'replication-report.json').read_text())
                if report.get('own_character_reference') and report.get('own_player_reference'):
                    return marker
        except (OSError, ValueError):
            pass
    return None


def _find_replacement_player(target_exe, exclude_pid):
    if not target_exe:
        return None
    normalized = os.path.normcase(os.path.abspath(target_exe))
    candidates = []
    for proc in psutil.process_iter(['pid', 'exe', 'create_time', 'status', 'cmdline']):
        try:
            info = proc.info
            if info.get('pid') == exclude_pid or info.get('status') == psutil.STATUS_ZOMBIE:
                continue
            exe = info.get('exe')
            if not isinstance(exe, str) or not exe:
                continue
            if os.path.normcase(os.path.abspath(exe)) != normalized:
                continue
            cmdline = info.get('cmdline') or ()
            is_tray = any('--launch-to-tray' in str(arg).lower() for arg in cmdline)
            candidates.append((0 if is_tray else 1, float(info.get('create_time') or 0.0), int(info['pid']), proc))
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue
    if not candidates:
        return None
    candidates.sort()
    return candidates[-1][3]


def watch(player_pid,resume_current=False,allow_server_body_fallback=False,clothing_mode=None,player_path=None,handoff_grace=2.0,live_body_mode=None):
    data_root=_data_root()
    target_exe=player_path if isinstance(player_path,str) and player_path else None
    try:
        player=psutil.Process(player_pid)
        created=player.create_time()
        if target_exe is None:
            try:
                exe=player.exe()
                if isinstance(exe,str) and exe:target_exe=exe
            except (psutil.NoSuchProcess,psutil.AccessDenied,OSError):
                pass
    except psutil.NoSuchProcess:
        replacement=_find_replacement_player(target_exe,player_pid)
        if replacement is None:raise
        player=replacement;player_pid=player.pid;created=player.create_time()
        print(f'[AUTO SKINS] Adopted replacement Roblox player PID {player_pid}',flush=True)
    def alive():
        nonlocal player,player_pid,created
        try:
            if player.is_running() and player.create_time()==created and player.status()!=psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            pass
        if not target_exe:
            return False
        deadline=time.monotonic()+max(0.0,handoff_grace)
        while True:
            replacement=_find_replacement_player(target_exe,player_pid)
            if replacement is not None:
                try:
                    new_created=replacement.create_time()
                    if replacement.is_running() and replacement.status()!=psutil.STATUS_ZOMBIE:
                        player=replacement;player_pid=replacement.pid;created=new_created
                        print(f'[AUTO SKINS] Adopted replacement Roblox player PID {player_pid}',flush=True)
                        return True
                except (psutil.NoSuchProcess,psutil.AccessDenied,OSError):
                    pass
            if time.monotonic()>=deadline:
                return False
            time.sleep(0.2)
    # Historical sessions belong to other processes; only newly created markers
    # are eligible for this watcher.
    cutoff=time.time()-5
    if resume_current:
        markers=session_markers(data_root)
        if markers:cutoff=min(cutoff,markers[-1].stat().st_mtime)
    done=set()
    deferred={}
    retries={}
    native_monitor=None
    native_pid=None
    try:
        print('[AUTO SKINS] Waiting for a new game handshake',flush=True)
        while alive():
            if native_pid != player_pid:
                if native_monitor:
                    native_monitor[0].set();native_monitor[1].join(timeout=1)
                from live_accessory_mounts import start_monitor
                native_monitor=start_monitor(player_pid,root=data_root);native_pid=player_pid
            markers=session_markers(data_root)
            current=current_verified_capture(markers,player_pid)
            if current:
                # Older custom rigs must not overwrite a newer live plan/status
                # while the current character is being repaired after respawn.
                for marker in markers:
                    if marker.parent.name < current.parent.name:
                        done.add(marker);retries.pop(marker,None);deferred.pop(marker,None)
            pending=[marker for marker in markers if marker not in done and modified_since(marker,cutoff)]
            if not pending:
                # A newer CDN handshake must not strand an older game session
                # whose keys or selected model files have just arrived.
                for marker in markers:
                    if marker not in retries and marker not in deferred:
                        continue
                    ready=retry_ready(retries.get(marker),retry_snapshot(marker),time.monotonic())
                    waiting=deferred.get(marker,[])
                    if waiting and all((data_root/f'avatar-models/{asset}.rbxm').exists() for asset in waiting):
                        ready=True
                        deferred.pop(marker,None)
                    if ready:pending.append(marker)
            for marker in pending[:1]:
                done.add(marker)
                print('[AUTO SKINS] Preparing the current game session',flush=True)
                try:
                    prep_kwargs={'arm':True,'timeout':45,'expected_capture':marker.parent}
                    if allow_server_body_fallback:prep_kwargs['allow_server_body_fallback']=True
                    if clothing_mode:prep_kwargs['clothing_mode']=clothing_mode
                    if live_body_mode:prep_kwargs['live_body_mode']=live_body_mode
                    result=prepare(player_pid,**prep_kwargs)
                    retries.pop(marker,None)
                    if result.get('deferred_model_assets'):
                        deferred[marker]=result['deferred_model_assets']
                        print('[AUTO SKINS] Available appearance updates prepared; remaining assets waiting for local model files',flush=True)
                    (marker.parent/'auto-skin-result.json').write_text(json.dumps(result,indent=2))
                    print('[AUTO SKINS] '+('Session candidate armed' if result['armed'] else 'No local appearance changes needed'),flush=True)
                    for item in result.get('unsupported_selected_assets',[]):
                        print(f'[AUTO SKINS] Unsupported selected type {item["asset_type"]}: asset {item["asset_id"]}',flush=True)
                except SupersededSession:
                    retries.pop(marker,None);deferred.pop(marker,None)
                    print('[AUTO SKINS] Retired superseded game session',flush=True)
                except IncompleteAppearance as error:
                    retries[marker]=(time.monotonic()+2,retry_snapshot(marker))
                    if error.deferred:deferred[marker]=error.deferred
                    else:deferred.pop(marker,None)
                    result={'armed':False,'reason':'incomplete_selected_appearance','error':str(error),
                        'unsupported_selected_assets':error.unsupported,'deferred_model_assets':error.deferred,
                        'selected_asset_coverage_complete':False,'appearance_verified':False}
                    publish(marker.parent/'auto-skin-result.json',result)
                    publish(data_root/'game-skin-status.json',{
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
                    try:publish(data_root/'game-skin-status.json',{
                        'phase':'preparation_failed','capture':marker.parent.name,
                        'sent':False,'appearance_verified':False,'error':result['error']})
                    except OSError:pass
                    print('[AUTO SKINS] No changes applied: '+result['error'],flush=True)
            time.sleep(0.5)
    finally:
        if native_monitor:
            native_monitor[0].set();native_monitor[1].join(timeout=1)
        print('[AUTO SKINS] Watcher stopped',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('player_pid',type=int)
    parser.add_argument('--resume-current',action='store_true')
    parser.add_argument('--allow-server-body-fallback',action='store_true')
    parser.add_argument('--clothing-mode',choices=('isolated-new-instances',),default=None)
    parser.add_argument('--body-mode',choices=('r15-0749',),default=None)
    parser.add_argument('--player-path',default=None)
    args=parser.parse_args();watch(args.player_pid,args.resume_current,args.allow_server_body_fallback,args.clothing_mode,player_path=args.player_path,live_body_mode=args.body_mode)
