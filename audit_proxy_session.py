"""Write credential-free runtime counters for the current local proxy session."""
import json
import re
from pathlib import Path
from datetime import datetime,timezone

root=Path(__file__).resolve().parent
stdout=(root/'session-relay.stdout.log').read_text(errors='replace')
stderr=(root/'session-relay.stderr.log').read_text(errors='replace')
counts={name:len(re.findall(pattern,stdout)) for name,pattern in {
    'requests':r'\[REQUEST(?: HTTP1)?\]',
    'connection_timeouts':r'\[CONNECT ERROR\].*WinError 121',
    'relay_errors':r'\[RELAY ERROR\]',
    'decode_errors':r'\[BODY UNCHANGED\]',
    'local_avatar_rejections':r'\[LOCAL AVATAR REJECTED\]',
    'game_capture_errors':r'\[GAME CAPTURE ERROR\]',
    'local_avatar_saves':r'\[LOCAL EQUIP\] Saved',
}.items()}
report={'checked_utc':datetime.now(timezone.utc).isoformat(),
    'mode':next((line for line in stdout.splitlines() if line.startswith('[READY]')),None),
    'counts':counts,'stderr_nonempty':bool(stderr.strip()),
    'limits':['These counters do not prove end-to-end correctness or identify timeout causes.',
        'A game connection was observed visually during this session; duration is not certified by these counters.']}
(root/'diagnostics/current-session-health.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2))
