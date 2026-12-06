"""Prepare a receive-only appearance candidate for the current captured game session."""
import argparse
import json
import sys
import time
from pathlib import Path
from decode_game_quic import decode as decode_transport
from extract_quic_payloads import extract
from decode_game_instances import decode as decode_instances
from build_game_skin_plan import build
from atomic_game_plan import publish
from game_capture_index import session_markers

ROOT=Path(__file__).resolve().parent



from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
def probe(*args,**kwargs):
    """Windows fallback; macOS uses normally emitted session logs only."""
    if sys.platform!='win32':
        raise ValueError('Waiting for same-session QUIC keys in the local key log; Windows memory inspection is unavailable on this platform')
    from probe_quic_secrets import probe as windows_probe
    return windows_probe(*args,**kwargs)


class SupersededSession(RuntimeError):pass


class UnsupportedSession(RuntimeError):pass


class IncompleteAppearance(RuntimeError):
    def __init__(self,unsupported=(),deferred=()):
        self.unsupported=list(unsupported);self.deferred=list(deferred)
        super().__init__(f'Selected outfit is incomplete: {len(self.unsupported)} unsupported assets, '
            f'{len(self.deferred)} models waiting; no partial outfit armed')


def prepare(pid,arm=False,timeout=40,expected_capture=None,body_preview_mode=None,allow_server_body_fallback=False,clothing_mode=None,live_body_mode=None):
    if body_preview_mode and arm:
        raise ValueError('Body preview is offline only; live testing requires explicit approval and native validation')
    if body_preview_mode and live_body_mode:
        raise ValueError('Cannot combine offline body preview and live body modes')
    started=time.monotonic()
    last_error=None
    last_snapshot=None
    last_attempt=0
    decoded_capture=None
    decoded_replication=None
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
            capture=Path(expected_capture).resolve() if expected_capture else sorted((_data_root()/'game-udp').glob('*/packets.hex'))[-1].parent
            if expected_capture:
                markers=session_markers(_data_root())
                if markers and markers[-1].parent.resolve()!=capture:
                    newer=markers[-1].parent/'replication-report.json'
                    if newer.exists() and json.loads(newer.read_text()).get('own_character_reference'):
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
            if decoded_capture==capture:
                replication=decoded_replication
            else:
                transport=timed('transport_seconds',lambda:decode_transport(capture,server_only=True))
                if transport.get('application_protocol_kind')=='http3':
                    raise UnsupportedSession('Captured HTTP/3 traffic is not supported Roblox character replication; waiting for a game-session capture')
                if not transport['client_hello_reassembled']:raise ValueError('Waiting for complete game ClientHello')
                mark('handshake_available')
                if 'SERVER_TRAFFIC_SECRET_0' not in transport['matching_keylog_labels']:
                    timed('key_verification_seconds',lambda:probe(pid,seconds=30,capture_dir=capture))
                    transport=timed('transport_seconds',lambda:decode_transport(capture,server_only=True))
                if 'SERVER_TRAFFIC_SECRET_0' in transport['matching_keylog_labels']:
                    mark('session_keys_available')
                if not transport['authenticated_application_packets']:raise ValueError('Waiting for authenticated application traffic')
                mark('authenticated_application_available')
                timed('stream_extraction_seconds',lambda:extract(capture))
                replication=timed('instance_decode_seconds',lambda:decode_instances(capture))
                if replication.get('decode_blocker'):
                    raise ValueError('Authenticated session uses an unsupported replication layout; '
                                     'current-session own-character decoding is required before arming')
                if not replication['own_character_reference']:raise ValueError('Waiting for own character replication')
                # Once this authenticated connection has its schema and owner,
                # native respawns/model downloads do not need the whole scene
                # decoded again. Native bootstrap still validates every retry.
                decoded_capture=capture;decoded_replication=replication
            mark('own_character_identified')
            build_options={'defer_missing_models':True,'write_output':False,'return_plan':True}
            if body_preview_mode:build_options['body_preview_mode']=body_preview_mode
            if live_body_mode:build_options['live_body_mode']=live_body_mode
            if clothing_mode:build_options['clothing_mode']=clothing_mode
            if allow_server_body_fallback:build_options['allow_server_body_fallback']=True
            def build_current_outfit():
                from live_accessory_mounts import capture_socket_snapshot,Unavailable
                classes=replication.get('own_character_classes')
                if (live_body_mode and sys.platform=='win32' and isinstance(classes,dict) and
                    classes.get('Part',0)+classes.get('MeshPart',0)<16):
                    # SLIM can omit the whole rig. Resolve actual limbs before
                    # a layered item reaches the rigid-only root fallback.
                    try:sockets=capture_socket_snapshot(pid,capture,_data_root())
                    except Unavailable as native_error:
                        from body_assets import classify_rig
                        try:
                            wire=json.loads((capture/'own-character-candidates.json').read_text())
                            portable=classify_rig(wire,replication['own_character_reference'])['rig_type'] in ('R6','R15')
                        except (OSError,ValueError,KeyError):portable=False
                        if not portable:raise native_error
                    else:return build(capture,**build_options,live_socket_snapshot=sockets)
                try:
                    candidate=build(capture,**build_options)
                except ValueError as error:
                    if not any(message in str(error) for message in
                               ('Character attachment missing:','Layered accessories require a limb socket;')):
                        raise
                    # The repair monitor needs an enabled plan. Bootstrap here
                    # when omitted R6 limbs/sockets prevent that first plan.
                    sockets=capture_socket_snapshot(pid,capture,_data_root())
                    return build(capture,**build_options,live_socket_snapshot=sockets)
                rig=candidate.get('server_rig_classification',{}).get('rig_type')
                if live_body_mode and (rig=='CustomRig' or (rig=='R6' and sys.platform=='win32')):
                    try:sockets=capture_socket_snapshot(pid,capture,_data_root())
                    except Unavailable:
                        if rig!='R6':raise
                        # A fully decoded R6 rig retains its existing portable
                        # serializer when this build has no native reader.
                        return candidate
                    return build(capture,**build_options,live_socket_snapshot=sockets)
                return candidate
            result=timed('outfit_build_seconds',build_current_outfit)
            plan=result.pop('prepared_plan')
            mark('appearance_plan_built')
            unsupported=result.get('unsupported_selected_assets',[])
            deferred=result.get('deferred_model_assets',[])
            coverage_complete=not unsupported and not deferred
            if arm and not coverage_complete:
                raise IncompleteAppearance(unsupported,deferred)
            # The plan generator is disabled by default; arming is explicit.
            has_changes=bool(result['added_accessories'] or result.get('removed_accessories')
                             or result.get('replaced_body_parts')
                             or result.get('added_clothing') or result.get('removed_clothing')
                             or result.get('updated_body_colors') or result.get('updated_animations')
                             or result.get('emote_update_count'))
            applied=bool(arm and has_changes)
            publication=None
            if applied:
                path=_data_root()/'game-skin-plan.json'
                plan['enabled']=True
                plan['preparation_started_monotonic']=started
                plan['preparation_armed_monotonic']=time.monotonic()
                publication=timed('plan_publish_seconds',lambda:publish(path,plan,stamp_field='preparation_armed_monotonic'))
                mark('plan_published')
            elapsed=round(time.monotonic()-started,3)
            print(f'[AUTO SKINS] Outfit prepared in {elapsed:.3f}s ({attempts} attempts)',flush=True)
            return {'armed':applied,'capture':str(capture),'character':plan.get('character_reference',replication['own_character_reference']),**result,'enabled':applied,
                    'preparation_seconds':elapsed,'preparation_attempts':attempts,'stage_timings':timings,
                    'readiness_timeline_seconds':timeline,'wait_history':waits,
                    'plan_publication':publication,
                    'selected_asset_coverage_complete':coverage_complete,'appearance_verified':False,
                    'first_visible_frame_measured':False,
                    'reason':'incomplete_selected_appearance' if not coverage_complete else 'candidate_armed' if applied else 'no_local_appearance_changes' if not has_changes else 'prepared_without_arming'}
        except (ValueError,KeyError,IndexError,FileNotFoundError,PermissionError,StopIteration) as error:
            last_error=type(error).__name__+': '+str(error)
            if len(waits)<64 and (not waits or waits[-1]['reason']!=last_error):
                waits.append({'elapsed_seconds':round(time.monotonic()-started,6),'reason':last_error})
            time.sleep(0.1)
    raise RuntimeError(last_error or 'Capture preparation timed out')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pid',type=int);parser.add_argument('--arm',action='store_true')
    parser.add_argument('--allow-server-body-fallback',action='store_true')
    parser.add_argument('--clothing-mode',choices=('isolated-new-instances',),default=None)
    parser.add_argument('--body-mode',choices=('r15-0749',),default=None)
    args=parser.parse_args();print(json.dumps(prepare(args.pid,args.arm,allow_server_body_fallback=args.allow_server_body_fallback,clothing_mode=args.clothing_mode,live_body_mode=args.body_mode),indent=2))
