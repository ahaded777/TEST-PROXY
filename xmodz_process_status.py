"""Read-only process identity checks for XMODZ-owned helper scripts."""
from __future__ import annotations

import os
from pathlib import Path

try:
    import psutil
except ImportError:  # The desktop app can run without the optional process sampler.
    psutil = None


def script_status(project_root: Path, pid_file: Path, script_name: str) -> dict:
    """Report a helper as running only when PID, command line, and cwd agree."""
    project_root = Path(project_root).resolve()
    pid_file = Path(pid_file)
    if psutil is None:
        return {'state': 'unverifiable', 'label': 'Install process-monitoring dependency', 'pid': None}
    try:
        pid_bytes = pid_file.read_bytes()
    except FileNotFoundError:
        return {'state': 'no_pid_record', 'label': 'No PID record', 'pid': None}
    except OSError:
        return {'state': 'unverifiable', 'label': 'Status unavailable', 'pid': None}

    try:
        encoding = 'utf-16' if b'\x00' in pid_bytes[:8] else 'utf-8-sig'
        raw_pid = pid_bytes.decode(encoding).strip()
        pid = int(raw_pid)
    except (UnicodeError, ValueError):
        return {'state': 'invalid_pid', 'label': 'Invalid PID file', 'pid': None}
    if pid <= 0:
        return {'state': 'invalid_pid', 'label': 'Invalid PID file', 'pid': None}

    try:
        process = psutil.Process(pid)
        command = process.cmdline()
        working_directory = Path(process.cwd()).resolve()
    except psutil.NoSuchProcess:
        return {'state': 'stale_pid', 'label': 'Stale PID', 'pid': pid}
    except (psutil.AccessDenied, psutil.ZombieProcess, OSError):
        return {'state': 'unverifiable', 'label': 'Identity unknown', 'pid': pid}

    script_matches = any(Path(argument.strip('"')).name.casefold() == script_name.casefold()
                         for argument in command)
    if not script_matches or os.path.normcase(str(working_directory)) != os.path.normcase(str(project_root)):
        return {'state': 'identity_mismatch', 'label': 'PID mismatch', 'pid': pid}
    return {'state': 'running', 'label': 'Running', 'pid': pid}
