"""Compare preparation stages on local capture copies, without changing live state."""
import hashlib
import json
import shutil
import statistics
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
import decode_game_quic as transport
from extract_quic_payloads import extract
from decode_game_instances import decode as decode_instances

ROOT=Path(__file__).resolve().parent


from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
def main(source=None):
    candidates=sorted((_data_root()/'game-udp').glob('*/auto-skin-result.json'))
    source=Path(source) if source else next(p.parent for p in reversed(candidates) if json.loads(p.read_text()).get('armed'))
    source=source.resolve()
    if not source.is_relative_to((_data_root()/'game-udp').resolve()):raise ValueError('Use a local game capture')
    modes={'original':(False,False),'server_only':(True,False),'server_only_session_keys':(True,True)}
    samples={name:[] for name in modes};digests={name:[] for name in modes}
    fast_loader=transport.keylog_for_session
    def original_loader(random,local_path,global_path):
        return global_path.read_text()+'\n'+(local_path.read_text() if local_path.exists() else ''),'global_and_session_files'
    for repeat in range(5):
        order=list(modes) if repeat%2==0 else list(reversed(modes))
        for name in order:
            scoped,session_keys=modes[name]
            with tempfile.TemporaryDirectory(prefix='scope-bench-',dir=_data_root()) as directory:
                root=Path(directory).resolve()
                if not root.is_relative_to((_data_root()).resolve()):raise ValueError('Invalid benchmark directory')
                capture=root/'capture';capture.mkdir();(root/'diagnostics').mkdir()
                for filename in ('packets.hex','metadata.jsonl','quic-session.keys','network-schema.json'):
                    if (source/filename).exists():shutil.copyfile(source/filename,capture/filename)
                times={};start=time.perf_counter()
                with patch.object(transport,'keylog_for_session',fast_loader if session_keys else original_loader):
                    result=transport.decode(capture,server_only=scoped)
                times['transport']=time.perf_counter()-start;start=time.perf_counter()
                extract(capture);times['extraction']=time.perf_counter()-start;start=time.perf_counter()
                report=decode_instances(capture);times['character_decode']=time.perf_counter()-start
                times['total']=sum(times.values());samples[name].append(times)
                own=json.loads((capture/'own-character-candidates.json').read_text())
                server_streams={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (capture/'payloads').glob('server-*.bin')}
                digest=hashlib.sha256(json.dumps({'own':own,'streams':server_streams},sort_keys=True).encode()).hexdigest()
                digests[name].append(digest)
                if not report['own_character_reference']:raise ValueError('Own character missing from replay')
    equivalent=len({value for values in digests.values() for value in values})==1
    medians={str(scoped):{stage:statistics.median(row[stage] for row in rows) for stage in rows[0]} for scoped,rows in samples.items()}
    report={'capture':source.name,'server_output_and_character_identical':equivalent,
        'medians_seconds':medians,'samples':{str(k):v for k,v in samples.items()},
        'scope':'Offline preparation after session keys/schema are available. Not a first-frame or whole-join measurement.',
        'live_packets_modified':False}
    (_data_root()/f'preparation-scope-{source.name}.json').write_text(json.dumps(report,indent=2))
    (_data_root()/'preparation-scope-benchmark.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!='samples'},indent=2))
    if not equivalent:raise ValueError('Preparation output changed')

if __name__=='__main__':main()
