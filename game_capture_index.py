"""Shared, bounded polling of capture markers without rewalking every folder."""
import os
import threading
import time
from pathlib import Path

_lock=threading.Lock()
_cache={}
REFRESH_SECONDS=.5
FULL_CHECK_SECONDS=10


def session_markers(root,*,refresh=False):
    base=(Path(root)/'game-udp').absolute();now=time.monotonic()
    try:root_stamp=base.stat().st_mtime_ns
    except OSError:root_stamp=None
    with _lock:
        old=_cache.get(base)
        if old and not refresh and old['root_stamp']==root_stamp and now-old['time']<REFRESH_SECONDS:return list(old['paths'])
        full=not old or refresh or now-old['full_time']>=FULL_CHECK_SECONDS
        previous=old['folders'] if old else {};folders={}
        try:
            with os.scandir(base) as entries:
                for entry in entries:
                    try:
                        if not entry.is_dir(follow_symlinks=False):continue
                        known=previous.get(entry.name)
                        if not full and known is not None:
                            marker=known[1]
                            if marker is None:
                                path=Path(entry.path)/'game-session-marker.json'
                                marker=path if path.is_file() else None
                        else:
                            path=Path(entry.path)/'game-session-marker.json'
                            marker=path if path.is_file() else None
                        folders[entry.name]=(None,marker)
                    except OSError:continue
        except OSError:pass
        paths=tuple(sorted(marker for _,marker in folders.values() if marker is not None))
        if len(_cache)>=16 and base not in _cache:_cache.pop(next(iter(_cache)))
        _cache[base]={'time':now,'root_stamp':root_stamp,'full_time':now if full else old['full_time'],'folders':folders,'paths':paths}
        return list(paths)


def modified_since(path,cutoff):
    try:return path.stat().st_mtime>=cutoff
    except OSError:return False
