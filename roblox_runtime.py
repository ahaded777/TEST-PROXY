"""Installed Player discovery and bounded process control on macOS/Windows."""
import os
import signal
from pathlib import Path
import sys

import psutil

ROOT = Path(__file__).resolve().parent


def player_name(platform=None):
    return 'RobloxPlayer' if (platform or sys.platform) == 'darwin' else 'RobloxPlayerBeta.exe'


def find_player(explicit=None, platform=None):
    platform = platform or sys.platform
    configured = explicit or os.environ.get('XMODZ_ROBLOX_PLAYER') or os.environ.get('ROBLOX_PLAYER')
    if configured:
        candidates = [Path(configured).expanduser()]
        if platform == 'win32' and candidates[0].is_dir():
            candidates = [candidates[0] / 'RobloxPlayerBeta.exe']
        if candidates[0].suffix == '.app':
            candidates = [candidates[0] / 'Contents/MacOS/RobloxPlayer']
    elif platform == 'darwin':
        candidates = [Path('/Applications/Roblox.app/Contents/MacOS/RobloxPlayer'),
                      Path.home() / 'Applications/Roblox.app/Contents/MacOS/RobloxPlayer']
    elif platform == 'win32':
        local = Path(os.environ.get('LOCALAPPDATA', ''))
        candidates = []
        for vendor in ('Roblox', 'Fishstrap', 'Bloxstrap'):
            candidates.extend((local / vendor / 'Versions').glob('*/RobloxPlayerBeta.exe'))
        candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    else:
        raise ValueError('Player launching is supported on macOS and Windows')
    for path in candidates:
        if path.is_file() and path.name == player_name(platform) and os.access(path, os.X_OK):
            return path.resolve()
    raise FileNotFoundError('Roblox Player not found; use --player or ROBLOX_PLAYER with its executable or .app path')


def matching_players(executable):
    executable = Path(executable).resolve()
    matches = []
    for process in psutil.process_iter(['exe']):
        try:
            if process.info['exe'] and Path(process.info['exe']).resolve() == executable:
                matches.append(process)
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue
    return matches


def installed_binaries():
    executable=find_player()
    library=executable.with_suffix('.dll')
    return [executable]+([library] if sys.platform=='win32' and library.is_file() else [])


def resource_directory():
    executable=find_player()
    return executable.parent.parent/'Resources' if sys.platform=='darwin' else executable.parent


def project_process(pid, script, root=ROOT):
    """A PID file alone cannot authorize stopping another workspace's helper."""
    expected = (Path(root) / script).resolve()
    try:
        process = psutil.Process(int(pid))
        for argument in process.cmdline()[1:]:
            if Path(argument).name != script:
                continue
            path = Path(argument)
            if not path.is_absolute():
                path = Path(process.cwd()) / path
            if path.resolve() == expected:
                return process
    except (ValueError, TypeError, psutil.NoSuchProcess, psutil.AccessDenied, OSError):
        pass
    return None


def stop_process(process, timeout=5, interrupt=False):
    """Terminate one verified process, with bounded escalation and waiting."""
    try:
        if interrupt and os.name!='nt':
            # Let asyncio/mitmproxy close the redirector before exiting.
            process.send_signal(signal.SIGINT)
        else:
            process.terminate()
        try:
            process.wait(timeout=timeout)
        except psutil.TimeoutExpired:
            process.kill()
            process.wait(timeout=timeout)
    except psutil.NoSuchProcess:
        pass
