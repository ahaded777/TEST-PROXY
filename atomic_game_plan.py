"""Publish a complete local plan without rebuilding it for transient file locks."""
import json
import os
import tempfile
import time
from pathlib import Path

def publish(path,plan,timeout=.5,stamp_field=None):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    started=time.monotonic();attempts=0
    fd,name=tempfile.mkstemp(prefix=path.stem+'.',suffix='.tmp',dir=path.parent)
    os.close(fd);temporary=Path(name)
    try:
        while True:
            attempts+=1
            payload=dict(plan)
            if stamp_field:payload[stamp_field]=time.monotonic()
            temporary.write_text(json.dumps(payload,indent=2),encoding='utf8')
            try:
                os.replace(temporary,path)
                return {'attempts':attempts,'seconds':round(time.monotonic()-started,6)}
            except PermissionError:
                remaining=timeout-(time.monotonic()-started)
                if remaining<=0:raise
                # Retry only the failed publication, not transport decoding or
                # appearance construction. Persistent permission errors escape.
                time.sleep(min(.01*(2**min(attempts-1,3)),remaining))
    finally:
        try:temporary.unlink(missing_ok=True)
        except OSError:pass
