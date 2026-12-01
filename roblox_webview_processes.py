"""Find WebView processes belonging to the installed Roblox player only."""
import ctypes
import os
from ctypes import wintypes
from pathlib import Path

def resolve_player_path(local_appdata=None, override=None):
    """Return the configured or most recently updated Roblox Player executable."""
    override = override if override is not None else os.environ.get('XMODZ_ROBLOX_PLAYER')
    if override:
        candidate = Path(os.path.expandvars(str(override))).expanduser()
        if candidate.is_dir():
            candidate /= 'RobloxPlayerBeta.exe'
        return candidate.resolve() if candidate.is_file() and candidate.name.casefold() == 'robloxplayerbeta.exe' else None

    local_appdata = local_appdata if local_appdata is not None else os.environ.get('LOCALAPPDATA', '')
    if not local_appdata:
        return None
    root = Path(local_appdata)
    candidates = []
    for manager in ('Roblox', 'Fishstrap'):
        for version_dir in (root / manager / 'Versions').glob('version-*'):
            executable = version_dir / 'RobloxPlayerBeta.exe'
            try:
                candidates.append((executable.stat().st_mtime_ns, executable.resolve()))
            except OSError:
                continue
    return max(candidates, key=lambda row: row[0])[1] if candidates else None


PLAYER = resolve_player_path()


class ProcessEntry(ctypes.Structure):
    _fields_=[('dwSize',wintypes.DWORD),('cntUsage',wintypes.DWORD),
        ('th32ProcessID',wintypes.DWORD),('th32DefaultHeapID',ctypes.c_size_t),
        ('th32ModuleID',wintypes.DWORD),('cntThreads',wintypes.DWORD),
        ('th32ParentProcessID',wintypes.DWORD),('pcPriClassBase',wintypes.LONG),
        ('dwFlags',wintypes.DWORD),('szExeFile',wintypes.WCHAR*260)]


def select_webviews(entries,roots):
    descendants=set(roots)
    while True:
        additions={pid for pid,parent,name in entries if parent in descendants}
        if additions<=descendants:break
        descendants.update(additions)
    return sorted(pid for pid,parent,name in entries
                  if pid in descendants and name.casefold()=='msedgewebview2.exe')


def find_webviews():
    if os.name != "nt":return []
    if PLAYER is None:
        return []
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes=[wintypes.DWORD,wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype=wintypes.HANDLE
    kernel.Process32FirstW.argtypes=[wintypes.HANDLE,ctypes.POINTER(ProcessEntry)]
    kernel.Process32NextW.argtypes=[wintypes.HANDLE,ctypes.POINTER(ProcessEntry)]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
    snapshot=kernel.CreateToolhelp32Snapshot(2,0)
    if snapshot==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    entries=[];entry=ProcessEntry();entry.dwSize=ctypes.sizeof(entry)
    try:
        valid=kernel.Process32FirstW(snapshot,ctypes.byref(entry))
        while valid:
            entries.append((entry.th32ProcessID,entry.th32ParentProcessID,entry.szExeFile))
            valid=kernel.Process32NextW(snapshot,ctypes.byref(entry))
    finally:kernel.CloseHandle(snapshot)
    roots=[]
    for pid,parent,name in entries:
        if name.casefold()!='robloxplayerbeta.exe':continue
        handle=kernel.OpenProcess(0x1000,False,pid)
        if not handle:continue
        try:
            path=ctypes.create_unicode_buffer(32768);size=wintypes.DWORD(len(path))
            if kernel.QueryFullProcessImageNameW(handle,0,path,ctypes.byref(size)):
                if path.value.casefold()==str(PLAYER).casefold():roots.append(pid)
        finally:kernel.CloseHandle(handle)
    return select_webviews(entries,roots)
