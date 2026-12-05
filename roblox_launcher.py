"""Launch/check/stop this workspace's relay without changing system proxy settings."""
import argparse
import importlib.util
import json
import os
import signal
from pathlib import Path
import subprocess
import sys
import time
import psutil

from roblox_runtime import ROOT, find_player, matching_players, project_process, stop_process
from xmodz_paths import diagnostics_root, project_root
from prepare_owned_game_preview import missing_studio_sources
from decoder_sources import decoder_sources as locate_decoder_sources

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'

HELPERS = (('game-skins-watcher.pid', 'auto_game_skins.py'),
           ('owned-outfit-sync.pid', 'owned_outfit_sync.py'),
           ('session-relay.pid', 'session_currency_proxy.py'))
# macOS: run the relay as an explicit HTTPS proxy and point the Player at it
# with https_proxy. The process redirector also captures the Player's UDP and
# tears down its multi-destination STUN socket when the window opens, which
# kills the Player with SIGPIPE.
PROXY_PORT = 8877
DEPENDENCIES = ('mitmproxy', 'mitmproxy_rs', 'cryptography', 'h11', 'hpack',
                'aioquic', 'zstandard', 'numpy', 'PIL', 'DracoPy', 'psutil', 'lz4')


def check(player=None):
    missing = [name for name in DEPENDENCIES if importlib.util.find_spec(name) is None]
    try:
        executable = str(find_player(player))
        player_error = None
    except (ValueError, OSError) as error:
        executable, player_error = None, str(error)
    source_paths = locate_decoder_sources(ROOT, _data_root())
    decoder_sources = {name: source is not None for name, source in source_paths.items()}
    return {'platform': sys.platform, 'python': sys.version.split()[0],
            'player': executable, 'player_error': player_error,
            'diagnostics': str((_data_root()).resolve()),
            'missing_dependencies': missing, 'decoder_sources': decoder_sources,
            'decoder_source_paths': {name: str(source) if source else None
                                     for name, source in source_paths.items()},
            'http_ready': executable is not None and not missing,
            'game_tools_ready': not missing and all(decoder_sources.values()),
            'owned_game_missing_sources': missing_studio_sources(ROOT),
            'network_extension_verified': False,
            'game_session_verified': False,
            'live_game_appearance_verified': False,
            'note': 'Checks files/import availability only; does not start the network extension, Player or relay.'}


def uses_proxy_port(args):
    """UDP capture needs the process redirector; everything else uses the proxy."""
    return sys.platform == 'darwin' and not (args.capture_game_udp or args.local_game_skins)


def owns_sync_enabled(args):
    if sys.platform not in ('darwin','win32') or not (args.simulate_inventory or args.simulate_purchases or args.local_game_skins):
        return False
    if missing_studio_sources(ROOT):return False
    try:
        settings = json.loads((_data_root()/'owned-game-sync/settings.json').read_text())
        target = json.loads((_data_root()/'owned-game-preview/target-private.json').read_text())
        return settings.get('enabled') is True and all(type(target.get(key)) is int and target[key]>0
                                                       for key in ('userId','placeId','universeId'))
    except (OSError, ValueError, AttributeError):
        return False


def start_creator_sync(args):
    """Start only a deliberately configured, creator-installed integration."""
    if not owns_sync_enabled(args):
        return False
    pidfile = ROOT/'owned-outfit-sync.pid'
    try:
        if project_process(pidfile.read_text().strip(), 'owned_outfit_sync.py', ROOT):
            return False
    except OSError:
        pass
    spawn_helper([sys.executable, '-u', str(ROOT/'owned_outfit_sync.py')],
                 'owned-outfit-sync', 'owned-outfit-sync.pid')
    print('Configured creator integration sync started; live rendering is verified separately.')
    return True


def relay_command(args):
    clothing_preview=getattr(args,'local_clothing_preview',False)
    if args.observe_avatar and (args.simulate_inventory or args.simulate_purchases or args.local_game_skins or clothing_preview):
        raise ValueError('--observe-avatar cannot be combined with simulation or local game skins')
    capture_purchases=getattr(args,'capture_purchases',False)
    if capture_purchases and (args.simulate_inventory or args.simulate_purchases or args.local_game_skins or clothing_preview):
        raise ValueError('--capture-purchases forwards real purchases and cannot be combined with simulation')
    command = [sys.executable, '-u', str(ROOT / 'session_currency_proxy.py'),
               '--keys', str(_data_root() / 'roblox-tls.keys'),
               '--output', str(_data_root() / 'decrypted-currency')]
    if uses_proxy_port(args):
        command.extend(['--proxy-port', str(PROXY_PORT)])
    if args.observe_avatar:
        command.append('--observe-avatar')
    elif not capture_purchases:
        command.append('--edit')
        if args.balance is not None:
            command.extend(['--balance', str(args.balance)])
    if capture_purchases:
        command.append('--capture-purchases')
    for enabled, flag in (
        (args.simulate_purchases, '--simulate-purchases'),
        (args.simulate_inventory or args.local_game_skins or clothing_preview, '--simulate-inventory'),
        (args.capture_game_udp or args.local_game_skins, '--capture-game-udp'),
        (args.capture_avatar_assets or args.local_game_skins or clothing_preview, '--capture-avatar-assets'),
        (args.local_game_skins, '--local-game-skins'),
        (clothing_preview,'--local-clothing-preview'),
    ):
        if enabled:
            command.append(flag)
    return command


def stop_helpers():
    for filename, script in HELPERS:
        pidfile = ROOT / filename
        try:
            pid = pidfile.read_text().strip()
        except FileNotFoundError:
            continue
        process = project_process(pid, script, ROOT)
        if process:
            if script=='owned_outfit_sync.py':
                # Let its current write finish and its Studio child restore the
                # unpublished HTTP setting before escalating process shutdown.
                from owned_outfit_sync import stop
                stop(ROOT, timeout=30)
            else:
                stop_process(process,interrupt=True)
            print(f'Stopped {script} (PID {pid}).', flush=True)
        pidfile.unlink(missing_ok=True)


def spawn_helper(command, stem, pidfile):
    from owned_outfit_sync import studio_process_options
    with (ROOT / f'{stem}.stdout.log').open('w') as stdout, \
         (ROOT / f'{stem}.stderr.log').open('w') as stderr:
        process = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL,
                                   stdout=stdout, stderr=stderr, **studio_process_options())
    (ROOT / pidfile).write_text(str(process.pid) + '\n')
    return process


def wait_ready(process, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            detail=(ROOT/'session-relay.stderr.log').read_text(errors='replace') if (ROOT/'session-relay.stderr.log').exists() else ''
            raise RuntimeError('Relay exited during startup; Player was not restarted.\n'+detail[-2000:])
        if '[READY]' in (ROOT / 'session-relay.stdout.log').read_text(errors='replace'):
            return
        time.sleep(.1)
    permission_hint = ('the Windows UAC prompt for mitmproxy windows-redirector.exe'
                       if sys.platform == 'win32' else 'the macOS network-extension prompt')
    raise TimeoutError(f'Relay did not become ready; check session-relay logs and {permission_hint}')


def wait_listening(port, timeout):
    import socket
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=0.5):
                return
        except OSError:
            time.sleep(.1)
    raise TimeoutError(f'Relay is not listening on 127.0.0.1:{port}')


def launch_player(executable,timeout=12,proxy_port=None,udp_mode=False):
    """Use per-launch LaunchServices environment; return the actual Player PID."""
    keylog=str(_data_root()/'roblox-tls.keys')
    extra={'SSLKEYLOGFILE':keylog}
    if proxy_port:
        proxy=f'http://127.0.0.1:{proxy_port}'
        extra.update(https_proxy=proxy,HTTPS_PROXY=proxy)
    environment=dict(os.environ,**extra)
    if sys.platform!='darwin':
        return subprocess.Popen([str(executable),'--app'],env=environment,cwd=ROOT,
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            start_new_session=True)
    if udp_mode:
        # The observed macOS redirector closes a multi-destination STUN flow.
        # Restoring SIGPIPE to SIG_DFL makes that closed pipe fatal to Player.
        # Preserve Python's ignored disposition for this one child. Do not
        # change the login environment, installed app, or other processes.
        if signal.getsignal(signal.SIGPIPE)!=signal.SIG_IGN:
            raise RuntimeError('UDP launch requires SIGPIPE to be ignored in the Python launcher')
        player=subprocess.Popen([str(executable)],env=environment,cwd=ROOT,
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            start_new_session=True,restore_signals=False)
        deadline=time.monotonic()+min(timeout,3)
        while time.monotonic()<deadline:
            code=player.poll()
            if code is not None:raise RuntimeError(f'Roblox exited during UDP-mode startup (code {code})')
            time.sleep(.1)
        return player
    bundle=Path(executable).parent.parent.parent
    started=time.time()
    # open injects the setting into the application LaunchServices creates.
    # Setting only Popen's environment can lose it across the app handoff.
    command=['/usr/bin/open','-n','-a',str(bundle)]
    for name,value in extra.items():command+=['--env',f'{name}={value}']
    result=subprocess.run(command,env=environment,cwd=ROOT,
        stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=timeout)
    if result.returncode:
        raise RuntimeError('macOS could not launch Roblox: '+result.stderr.strip())
    deadline=time.monotonic()+timeout
    candidate_pid=None
    stable_since=None
    while time.monotonic()<deadline:
        candidates=[]
        for process in matching_players(executable):
            try:
                if (process.create_time()>=started-1 and process.status()!=psutil.STATUS_ZOMBIE
                        and '-launchToTray' not in process.cmdline()
                        and process.environ().get('SSLKEYLOGFILE')==keylog):
                    candidates.append(process)
            except (psutil.NoSuchProcess,psutil.AccessDenied):continue
        if candidates:
            process=max(candidates,key=lambda p:(p.create_time(),p.pid))
            now=time.monotonic()
            if process.pid!=candidate_pid:
                candidate_pid=process.pid;stable_since=now
            elif now-stable_since>=2:return process
        else:candidate_pid=None;stable_since=None
        time.sleep(.1)
    raise RuntimeError('Roblox opened without a verifiable session-key logging environment; game preparation cannot continue')


def start(args):
    command = relay_command(args)
    report = check(args.player)
    if args.check:
        print(json.dumps(report, indent=2))
        return 0 if report['http_ready'] else 1
    if not report['http_ready']:
        raise RuntimeError(json.dumps(report, indent=2))
    if args.local_game_skins and not report['game_tools_ready']:
        raise RuntimeError('Game appearance preparation requires the decoder source trees; see --check')
    if args.dry_run:
        print(json.dumps({'preflight': report, 'relay_command': command,
                          'watcher_enabled': args.local_game_skins,
                          'player_keylog': str(_data_root() / 'roblox-tls.keys'),
                          'changes_applied': False}, indent=2))
        return 0
    executable = Path(report['player'])
    (_data_root()).mkdir(parents=True, exist_ok=True)
    stop_helpers()
    try:
        if args.local_game_skins:
            # Plans belong to one captured session; never reuse a Windows or
            # previous Player session's armed plan while the watcher starts.
            from atomic_game_plan import publish
            publish(_data_root()/'game-skin-plan.json',{'enabled':False,'reason':'waiting_for_new_player_session'})
            publish(_data_root()/'game-skin-status.json',{
                'phase':'waiting_for_new_player_session','experimental':True,
                'sent':False,'appearance_verified':False,'first_visible_frame_measured':False})
        relay = spawn_helper(command, 'session-relay', 'session-relay.pid')
        if sys.platform == 'win32':
            print('Waiting for the local redirector; Windows may request UAC approval for mitmproxy windows-redirector.exe.', flush=True)
        wait_ready(relay, args.startup_timeout)
        if sys.platform == 'darwin':
            # The menu-bar helper relaunches its own -launchToTray Player about
            # 2s after ours starts. A helper that predates this launch lacks
            # SSLKEYLOGFILE and would replace our Player with an unreadable one,
            # so stop it first; the Player we launch starts a fresh helper that
            # inherits the key-log environment.
            helper = executable.parent / 'RobloxMenuBar.app/Contents/MacOS/RobloxMenuBar'
            for process in matching_players(helper):
                stop_process(process)
        for process in matching_players(executable):
            stop_process(process)
        proxy_port = PROXY_PORT if uses_proxy_port(args) else None
        if proxy_port:
            wait_listening(proxy_port, args.startup_timeout)
        player = launch_player(executable, proxy_port=proxy_port,
            udp_mode=bool(args.capture_game_udp or args.local_game_skins))
        if args.local_game_skins:
            spawn_helper([sys.executable, '-u', str(ROOT / 'auto_game_skins.py'), str(player.pid)],
                         'game-skins-watcher', 'game-skins-watcher.pid')
        start_creator_sync(args)
        print(f'Relay ready (PID {relay.pid}); Roblox launched (PID {player.pid}).')
        if args.local_game_skins:
            print('Experimental game preparation needs same-session keys; visual acceptance remains unverified.')
        print('Stop helpers with python roblox_launcher.py stop; reopen Roblox normally afterward.')
        return 0
    except BaseException:
        stop_helpers()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('start', 'stop', 'check', 'sync-if-configured'), nargs='?', default='check')
    parser.add_argument('--player', help='Installed Player executable or Roblox.app (also ROBLOX_PLAYER)')
    parser.add_argument('--balance', type=int, default=None)
    parser.add_argument('--observe-avatar', action='store_true')
    parser.add_argument('--simulate-inventory', action='store_true')
    parser.add_argument('--simulate-purchases', action='store_true')
    parser.add_argument('--capture-purchases', action='store_true', help='Observe real purchase responses without simulation')
    parser.add_argument('--capture-avatar-assets', action='store_true')
    parser.add_argument('--capture-game-udp', action='store_true')
    parser.add_argument('--local-game-skins', action='store_true')
    parser.add_argument('--local-clothing-preview',action='store_true')
    parser.add_argument('--check', action='store_true', help='Check prerequisites without starting anything')
    parser.add_argument('--dry-run', action='store_true', help='Show launch configuration without starting anything')
    parser.add_argument('--startup-timeout', type=float, default=30)
    args = parser.parse_args()
    if not 0 < args.startup_timeout <= 120:
        parser.error('--startup-timeout must be between 0 and 120 seconds')
    try:
        if args.action == 'sync-if-configured':
            if not args.check and not args.dry_run:
                start_creator_sync(args)
            return 0
        if args.action == 'stop':
            if args.check or args.dry_run:
                print(json.dumps({'action':'stop','changes_applied':False,'helpers':[script for _,script in HELPERS]}))
                return 0
            stop_helpers()
            return 0
        if args.action == 'check':
            args.check = True
        return start(args)
    except (ValueError, OSError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
