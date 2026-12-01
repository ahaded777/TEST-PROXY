"""Find WebView processes belonging to the installed Roblox player only."""
import ctypes
import os
from ctypes import wintypes
from pathlib import Path

from roblox_runtime import find_player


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
    # Only Windows Roblox hosts the Plus page in separate msedgewebview2.exe
    # children. Other platforms have no such processes to follow.
    if os.name!='nt':return []
    try:player=find_player()
    except FileNotFoundError:return []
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
                if path.value.casefold()==str(player).casefold():roots.append(pid)
        finally:kernel.CloseHandle(handle)
    return select_webviews(entries,roots)
