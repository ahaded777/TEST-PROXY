"""Prepare a receive-only appearance candidate for the current captured game session."""
import argparse
import json
import time
from pathlib import Path
from decode_game_quic import decode as decode_transport
from extract_quic_payloads import extract
from decode_game_instances import decode as decode_instances
from probe_quic_secrets import probe
from build_game_skin_plan import build
from atomic_game_plan import publish
from xmodz_paths import diagnostics_root

ROOT=Path(__file__).resolve().parent


class SupersededSession(RuntimeError):pass


def prepare(pid,arm=False,timeout=40,expected_capture=None,body_preview_mode=None):
    if body_preview_mode and arm:
        raise ValueError('Body preview is offline only; live testing requires explicit approval and native validation')
    started=time.monotonic()
    last_error=None
    last_snapshot=None
    last_attempt=0
    timings={}
    attempts=0
    timeline={}
    waits=[]
    def mark(name):timeline.setdefault(name,round(time.monotonic()-started,6))
    def timed(name,operation):
        begin=time.monotonic()
        try:return operation()
        finally:timings[name]=round(timings.get(name,0)+time.monotonic()-begin,4)
    while time.monotonic()-started<timeout:
        try:
            capture=Path(expected_capture).resolve() if expected_capture else sorted((diagnostics_root()/'game-udp').glob('*/packets.hex'))[-1].parent
            if expected_capture:
                markers=sorted((diagnostics_root()/'game-udp').glob('*/game-session-marker.json'))
                if markers and markers[-1].parent!=capture:
                    newer=markers[-1].parent/'packets.hex'
                    if newer.exists() and newer.stat().st_size>32768:
                        raise SupersededSession('A newer game session has started')
            # Retry promptly when new packets arrive, without repeatedly
            # decoding an unchanged capture while waiting for replication.
            snapshot=tuple((capture/name).stat().st_mtime_ns for name in ('packets.hex','metadata.jsonl'))
            now=time.monotonic()
            if snapshot==last_snapshot and now-last_attempt<1:
                time.sleep(0.1)
                continue
            last_snapshot=snapshot;last_attempt=now;attempts+=1
            # Appearance construction reads server replication only. Retain the
            # bidirectional raw capture and handshake verification, but keep
            # outgoing application decoding off this preparation path.
            transport=timed('transport_seconds',lambda:decode_transport(capture,server_only=True))
            if not transport['client_hello_reassembled']:raise ValueError('Waiting for complete game ClientHello')
            mark('handshake_available')
            if not {'CLIENT_TRAFFIC_SECRET_0','SERVER_TRAFFIC_SECRET_0'}<=set(transport['matching_keylog_labels']):
                timed('key_verification_seconds',lambda:probe(pid,seconds=12,capture_dir=capture))
                transport=timed('transport_seconds',lambda:decode_transport(capture,server_only=True))
            if {'CLIENT_TRAFFIC_SECRET_0','SERVER_TRAFFIC_SECRET_0'}<=set(transport['matching_keylog_labels']):
                mark('session_keys_available')
            if not transport['authenticated_application_packets']:raise ValueError('Waiting for authenticated application traffic')
            mark('authenticated_application_available')
            timed('stream_extraction_seconds',lambda:extract(capture))
            replication=timed('instance_decode_seconds',lambda:decode_instances(capture))
            if not replication['own_character_reference']:raise ValueError('Waiting for own character replication')
            mark('own_character_identified')
            build_options={'defer_missing_models':True,'write_output':False,'return_plan':True}
            if body_preview_mode:build_options['body_preview_mode']=body_preview_mode
            result=timed('outfit_build_seconds',lambda:build(capture,**build_options))
            plan=result.pop('prepared_plan')
            mark('appearance_plan_built')
            # The plan generator is disabled by default; arming is explicit.
            has_changes=bool(result['added_accessories'] or result.get('added_clothing') or result.get('emote_update_count'))
            applied=bool(arm and has_changes)
            publication=None
            if applied:
                path=diagnostics_root()/'game-skin-plan.json'
                plan['enabled']=True
                plan['preparation_started_monotonic']=started
                plan['preparation_armed_monotonic']=time.monotonic()
                publication=timed('plan_publish_seconds',lambda:publish(path,plan,stamp_field='preparation_armed_monotonic'))
                mark('plan_published')
            elapsed=round(time.monotonic()-started,3)
            print(f'[AUTO SKINS] Outfit prepared in {elapsed:.3f}s ({attempts} attempts)',flush=True)
            return {'armed':applied,'capture':str(capture),'character':replication['own_character_reference'],**result,'enabled':applied,
                    'preparation_seconds':elapsed,'preparation_attempts':attempts,'stage_timings':timings,
                    'readiness_timeline_seconds':timeline,'wait_history':waits,
                    'plan_publication':publication,
                    'first_visible_frame_measured':False,
                    'reason':'candidate_armed' if applied else 'no_local_appearance_changes' if not has_changes else 'prepared_without_arming'}
        except (ValueError,KeyError,IndexError,FileNotFoundError,PermissionError,StopIteration) as error:
            last_error=type(error).__name__+': '+str(error)
            if len(waits)<64 and (not waits or waits[-1]['reason']!=last_error):
                waits.append({'elapsed_seconds':round(time.monotonic()-started,6),'reason':last_error})
            time.sleep(0.1)
    raise RuntimeError(last_error or 'Capture preparation timed out')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pid',type=int);parser.add_argument('--arm',action='store_true')
    args=parser.parse_args();print(json.dumps(prepare(args.pid,args.arm),indent=2))
