"""Compare read-only plan build costs for an existing authenticated capture."""
import json
import statistics
import time
import copy
from functools import lru_cache
from pathlib import Path
import build_game_skin_plan as builder
from read_avatar_model import read_model

ROOT=Path(__file__).resolve().parent


from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
@lru_cache(maxsize=128)
def parsed_model(path,mtime,size,inode):return read_model(path)

def cached_model(path):
    path=Path(path).resolve();stat=path.stat()
    return copy.deepcopy(parsed_model(str(path),stat.st_mtime_ns,stat.st_size,stat.st_ino))

def main():
    captures=sorted((_data_root()/'game-udp').glob('*/auto-skin-result.json'))
    capture=next(p.parent for p in reversed(captures) if json.loads(p.read_text()).get('armed'))
    original=builder.read_model
    results={}
    try:
        for label,reader in (('uncached',read_model),('preparsed',cached_model)):
            builder.read_model=reader
            if label=='preparsed':builder.build(capture,write_output=False,defer_missing_models=True)
            samples=[]
            for _ in range(5):
                start=time.perf_counter()
                result=builder.build(capture,write_output=False,defer_missing_models=True)
                samples.append(time.perf_counter()-start)
            results[label]={'samples_seconds':samples,'median_seconds':statistics.median(samples),
                'accessories':len(result.get('added_accessories',[])),'payload_bytes':result['payload_bytes']}
    finally:builder.read_model=original
    report={'source_capture':capture.name,'measurements':results,
        'scope':'Offline plan construction only; excludes handshake, character arrival, native asset loading and first visible frame.',
        'live_spawn_delay_measured':False,'live_packets_changed':False}
    (_data_root()/'spawn-preparation-benchmark.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))

if __name__=='__main__':main()
