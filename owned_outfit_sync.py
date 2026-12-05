"""Sync the active local outfit to one owned experience through Studio.

Uses only a dedicated Roblox data-store key, normal authenticated Studio APIs,
and the existing active-account selection. No account avatar/purchase writes.
"""
import argparse
import json
from pathlib import Path
import subprocess
import time
import signal
import os
import sys
import psutil

from atomic_game_plan import publish
from prepare_owned_game_preview import config_from_state, literal
from xmodz_paths import diagnostics_root, project_root

ROOT = Path(__file__).resolve().parent
STORE_NAME = 'LocalOutfitSync_v1'
WORKER_STARTED_AT = psutil.Process(os.getpid()).create_time()


def data_root(root=ROOT):
    root=Path(root)
    return diagnostics_root() if root.resolve()==project_root() else root/'diagnostics'


def stop_requested(root):
    try:
        value = json.loads((data_root(root)/'owned-game-sync/stop-request.json').read_text())
        return value.get('pid') == os.getpid() and value.get('created_at') == WORKER_STARTED_AT
    except (OSError, ValueError, AttributeError):
        return False


def stop(root=ROOT, timeout=30):
    """Ask only this workspace's verified worker to unwind its Studio bridge."""
    from roblox_runtime import project_process
    root = Path(root)
    pidfile = root/'owned-outfit-sync.pid'
    try:
        process = project_process(pidfile.read_text().strip(), 'owned_outfit_sync.py', root)
    except OSError:
        return False
    if process is None:
        return False
    try:
        publish(data_root(root)/'owned-game-sync/stop-request.json',
                {'pid': process.pid, 'created_at': process.create_time()})
        process.wait(timeout=timeout)
    except psutil.NoSuchProcess:
        pass
    except psutil.TimeoutExpired:
        raise RuntimeError('Outfit worker is still shutting down; no unrelated process was stopped') from None
    pidfile.unlink(missing_ok=True)
    return True


def selection(root=ROOT):
    root = Path(root)
    data=data_root(root)
    target = json.loads((data/'owned-game-preview/target-private.json').read_text())
    state = json.loads((data/'local-inventory.json').read_text())
    if state.get('activeUserId') != target['userId']:
        raise ValueError('Active account does not own the configured sync target')
    config, _ = config_from_state(state, data/'avatar-models')
    config['formatVersion'] = 1
    config['selectedAssetCount'] = len(state['localAvatars'][str(target['userId'])].get('assets', []))
    return target, config


def publisher_source(target, config, revision):
    if type(revision) is not int or not 0 < revision < 2**53:
        raise ValueError('Sync revision must be a positive, exactly representable integer')
    payload = dict(config, revision=revision)
    return '''local http=game:GetService("HttpService")
local target=http:JSONDecode(__TARGET__)
local incoming=http:JSONDecode(__PAYLOAD__)
assert(game:GetService("RunService"):IsStudio(),"Studio required")
assert(game.PlaceId==target.placeId and game.GameId==target.universeId,"Wrong experience")
assert(game.CreatorType==Enum.CreatorType.User and game.CreatorId==target.userId,"Wrong creator")
assert(game:GetService("StudioService"):GetUserId()==target.userId,"Wrong Studio account")
assert(incoming.userId==target.userId and incoming.formatVersion==1,"Invalid selection owner or format")
local store=game:GetService("DataStoreService"):GetDataStore("LocalOutfitSync_v1")
local key="Owner_"..tostring(target.userId)
store:UpdateAsync(key,function(previous)
 if type(previous)=="table" and type(previous.revision)=="number" and previous.revision>incoming.revision then return nil end
 return incoming
end)
local options=Instance.new("DataStoreGetOptions");options.UseCache=false
local verified=store:GetAsync(key,options)
local matched=type(verified)=="table" and verified.fingerprint==incoming.fingerprint and verified.revision==incoming.revision
assert(matched,"Sync update was superseded or verification failed")
print("OWNED_OUTFIT_SYNC_RESULT "..http:JSONEncode({scope="owned_outfit_sync_write",verified=true,
 fingerprint=incoming.fingerprint,revision=incoming.revision,selectedAssetCount=incoming.selectedAssetCount,
 accountAvatarSaved=false,placePublished=false}))
'''.replace('__TARGET__', literal(json.dumps(target, separators=(',', ':')))).replace(
        '__PAYLOAD__', literal(json.dumps(payload, separators=(',', ':'), allow_nan=False)))


def parse_result(text, fingerprint, revision):
    marker = 'OWNED_OUTFIT_SYNC_RESULT '
    for line in reversed(text.splitlines()):
        if marker not in line:
            continue
        try:
            result = json.loads(line.split(marker, 1)[1])
        except (ValueError, TypeError):
            continue
        if (result.get('scope') == 'owned_outfit_sync_write' and result.get('verified') is True
                and result.get('fingerprint') == fingerprint and result.get('revision') == revision):
            return result
    raise RuntimeError('Studio did not confirm this exact outfit update')


def studio_executable(platform=None, override=None, local_app_data=None):
    platform = platform or sys.platform
    configured = override or os.environ.get('XMODZ_ROBLOX_STUDIO')
    name = 'RobloxStudioBeta.exe' if platform == 'win32' else 'RobloxStudio'
    if configured:
        candidate = Path(os.path.expandvars(configured)).expanduser()
        if candidate.suffix == '.app':
            candidate = candidate/'Contents/MacOS/RobloxStudio'
        elif candidate.is_dir():
            candidate = candidate/name
        if not candidate.is_file() or candidate.name != name:
            raise RuntimeError('XMODZ_ROBLOX_STUDIO must identify the intended installed Studio executable')
        return candidate.resolve()
    if platform == 'win32':
        local = Path(local_app_data or os.environ.get('LOCALAPPDATA') or Path.home()/'AppData/Local')
        candidates = [p for vendor in ('Roblox', 'Fishstrap', 'Bloxstrap')
                      for p in (local/vendor/'Versions').glob('*/RobloxStudioBeta.exe') if p.is_file()]
        candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    elif platform == 'darwin':
        candidates = [Path('/Applications/RobloxStudio.app/Contents/MacOS/RobloxStudio'),
                      Path.home()/'Applications/RobloxStudio.app/Contents/MacOS/RobloxStudio']
    else:
        raise RuntimeError('Studio sync supports Windows and macOS')
    executable = next((p for p in candidates if p.is_file()), None)
    if executable is None:
        raise RuntimeError('Roblox Studio is required for the authenticated outfit sync helper')
    return executable.resolve()


def studio_process_options():
    if sys.platform == 'win32':
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        return {'startupinfo': startup, 'creationflags': subprocess.CREATE_NO_WINDOW}
    return {'start_new_session': True}


def studio_command(root, target, script, output):
    executable = studio_executable()
    return [str(executable), *(['--background'] if sys.platform == 'darwin' else []),
            '--task', 'RunScript', '--placeId', str(target['placeId']),
            '--universeId', str(target['universeId']), '--runScriptFile', str(script),
            '--outputFile', str(output), '--quitAfterExecution']


def upload(target, config, root=ROOT, timeout=70):
    root = Path(root)
    output = data_root(root)/'owned-game-sync'
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    output.chmod(0o700)
    revision = time.time_ns() // 1000
    run = output/'runs'/str(revision)
    run.mkdir(parents=True, mode=0o700)
    script = run/'PublishSelectionCLI.luau'
    script.write_text(publisher_source(target, config, revision), encoding='utf8')
    log = run/'studio-stdout.log'
    command = studio_command(root, target, script.resolve(), (run/'studio-output.log').resolve())
    process = None
    try:
        with log.open('w') as stdout, (run/'studio-stderr.log').open('w') as stderr:
            process = subprocess.Popen(command, cwd=root, stdout=stdout, stderr=stderr,
                                       stdin=subprocess.DEVNULL, **studio_process_options())
            publish(output/'studio-job.json', {'pid':process.pid, 'command':command,
                                               'fingerprint':config['fingerprint'], 'revision':revision})
            deadline = time.monotonic() + timeout
            while process.poll() is None and time.monotonic() < deadline:
                time.sleep(.25)
            if process.poll() is None:
                raise TimeoutError('Studio outfit synchronization timed out')
        result = parse_result(log.read_text(errors='replace'), config['fingerprint'], revision)
        publish(output/'last-verified-selection.json', dict(config, revision=revision))
        return result
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait(timeout=5)


def status(root, phase, **fields):
    publish(data_root(root)/'owned-game-sync/status.json', {
        'phase':phase, 'observed_at':time.time(), 'account_avatar_saved':False,
        'place_republished':False, 'live_appearance_verified':False, **fields})


def watch(root=ROOT, once=False, debounce=.25):
    root = Path(root)
    pending = None
    stable_since = 0
    successful = None
    failed_until = 0
    last_error = None
    status(root, 'waiting_for_selection')
    while True:
        if stop_requested(root):
            status(root, 'stopped')
            return None
        try:
            target, config = selection(root)
            fingerprint = config['fingerprint']
            now = time.monotonic()
            if pending != fingerprint:
                pending = fingerprint; stable_since = now; failed_until = 0
            if fingerprint != successful and (once or now - stable_since >= debounce) and now >= failed_until:
                status(root, 'uploading', fingerprint=fingerprint, selected_asset_count=config['selectedAssetCount'])
                result = upload(target, config, root)
                successful = fingerprint; last_error = None
                status(root, 'stored', fingerprint=fingerprint, revision=result['revision'],
                       selected_asset_count=config['selectedAssetCount'])
                print('[OUTFIT SYNC] Current selection stored for the owned game; rendering is checked separately', flush=True)
                if once:
                    return result
        except (ValueError, OSError, RuntimeError, TimeoutError) as error:
            # Never copy native logs to status; they may contain session details.
            message = type(error).__name__ + ': ' + str(error)[:180]
            status(root, 'sync_failed', error=message)
            if last_error != message:
                print('[OUTFIT SYNC] ' + message, flush=True); last_error = message
            if once:
                raise
            failed_until = time.monotonic() + 10
        time.sleep(.25)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--legacy-worker', action='store_true', help='Use a separate Studio upload process per selection')
    parser.add_argument('--stop', action='store_true', help='Gracefully stop this workspace\'s configured outfit worker')
    args = parser.parse_args()
    if args.stop:
        print('Outfit worker stopped.' if stop() else 'No matching outfit worker is running.')
        return
    def handle_stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, handle_stop)
    try:
        if args.once or args.legacy_worker:
            watch(once=args.once)
        else:
            from owned_outfit_worker import watch as persistent_watch
            persistent_watch()
    except KeyboardInterrupt:
        status(ROOT, 'stopped')


if __name__ == '__main__':
    main()
