"""Read-only same-session QUIC secret verification near a public handshake random."""
import argparse
import ctypes
import json
import time
import struct
import sys
from ctypes import wintypes
from pathlib import Path
from aioquic.quic.crypto import CryptoPair
from aioquic.tls import CipherSuite
from inspect_game_udp import ROOT
from probe_game_session import MBI
from quic_counter_seed import starting_counter
from udp_capture import dominant_peer, GameCapture


def application_samples(rows, metadata):
    """Select the same captured peer for native and synthetic RUPP envelopes."""
    peer = dominant_peer(metadata)
    samples = {}
    for line, meta in zip(rows, metadata):
        raw = bytes.fromhex(line)
        offset = GameCapture.quic_offset(raw)
        if offset is None or tuple(meta.get('peer', ())) != peer:
            continue
        body = raw[offset:]
        if not body[0] & 128:
            samples.setdefault(meta['from_client'], body)
    if not {True, False} <= samples.keys():
        raise ValueError('Waiting for game application traffic in both directions')
    return samples


def probe(pid, seconds=55, radius=32768,capture_dir=None):
    capture=Path(capture_dir) if capture_dir else sorted((ROOT/'diagnostics/game-udp').glob('*/quic-session.json'))[-1].parent
    session=json.loads((capture/'quic-session.json').read_text())
    random=bytes.fromhex(session['client_random'])
    rows=(capture/'packets.hex').read_text().splitlines()
    metadata=[json.loads(x) for x in (capture/'metadata.jsonl').read_text().splitlines()]
    captured_pids={row['player_pid'] for row in metadata
                   if type(row.get('player_pid')) is int and row['player_pid']>0}
    if captured_pids and captured_pids!={pid}:
        raise ValueError('Capture process does not match the requested Player PID; memory was not inspected')
    samples=application_samples(rows,metadata)
    if sys.platform!='win32':
        raise RuntimeError('This memory-inspection tool requires Windows. On macOS use normally emitted same-session key logs and offline decoding.')
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.ReadProcessMemory.argtypes=[wintypes.HANDLE,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t)]
    kernel.VirtualQueryEx.argtypes=[wintypes.HANDLE,ctypes.c_void_p,ctypes.POINTER(MBI),ctypes.c_size_t]
    kernel.VirtualQueryEx.restype=ctypes.c_size_t
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.OpenProcess(0x410,False,pid)
    if not handle: raise ctypes.WinError(ctypes.get_last_error())
    def read(address,size):
        buffer=ctypes.create_string_buffer(size)
        count=ctypes.c_size_t()
        kernel.ReadProcessMemory(handle,address,buffer,size,ctypes.byref(count))
        return buffer.raw[:count.value]
    found={}
    saved=capture/'quic-session.keys'
    if saved.exists():
        for line in saved.read_text().splitlines():
            label,session_random,secret=line.split()
            if session_random==random.hex() and label in ('CLIENT_TRAFFIC_SECRET_0','SERVER_TRAFFIC_SECRET_0'):
                found[label.startswith('CLIENT')]=bytes.fromhex(secret)
    cipher_report=json.loads((capture/'quic-report.json').read_text())
    expected={item['from_client']:item['pn']+1 for item in cipher_report.get('initial_packet_numbers',[])}
    lengths=(48,) if 'AES_256_GCM_SHA384' in cipher_report.get('authenticated_cipher_suites',{}) else (32,48)
    tested=set()
    hits=scanned=address=0
    linked_ranges=0
    saved_key_offsets=[]
    started=time.monotonic()
    exhausted=False
    def test(secret):
        if secret in tested or len(set(secret))<16:
            return
        tested.add(secret)
        suites=([CipherSuite.AES_256_GCM_SHA384] if len(secret)==48 else
                [CipherSuite.AES_128_GCM_SHA256,CipherSuite.CHACHA20_POLY1305_SHA256])
        for suite in suites:
            for from_client,sample in samples.items():
                if from_client in found: continue
                pair=CryptoPair()
                pair.recv.setup(cipher_suite=suite,secret=secret,version=1)
                try:
                    offset=1+session['cid_lengths'].get(str(from_client),20)
                    seed=starting_counter(pair,sample,offset,expected.get(from_client))
                    pair.decrypt_packet(sample,offset,seed)
                    found[from_client]=secret
                    label='CLIENT_TRAFFIC_SECRET_0' if from_client else 'SERVER_TRAFFIC_SECRET_0'
                    with (capture/'quic-session.keys').open('a') as output:
                        output.write(f'{label} {random.hex()} {secret.hex()}\n')
                    print(f'Authenticated QUIC secret verified for {label}; key value kept local',flush=True)
                except Exception:
                    pass
    try:
        while time.monotonic()-started<seconds and len(found)<2:
            region=MBI()
            if not kernel.VirtualQueryEx(handle,address,ctypes.byref(region),ctypes.sizeof(region)):
                exhausted=True
                break
            address=(region.BaseAddress or 0)+region.RegionSize
            if not region.RegionSize: break
            if region.State!=0x1000 or region.Type not in (0x20000,0x40000) or region.Protect&0x101 or not region.Protect&0xee:
                continue
            for offset in range(0,region.RegionSize,4*1024*1024-64):
                if time.monotonic()-started>=seconds or len(found)>=2: break
                data=read(region.BaseAddress+offset,min(4*1024*1024,region.RegionSize-offset))
                scanned+=len(data)
                positions=set()
                for anchor in [random]+list(found.values()):
                    cursor=0
                    while (cursor:=data.find(anchor,cursor))>=0:
                        positions.add(cursor)
                        cursor+=len(anchor)
                for cursor in sorted(positions):
                    hit_address=region.BaseAddress+offset+cursor
                    cursor+=32
                    hits+=1
                    print(f'Located same-session key-state anchor (match {hits}); verifying scoped candidates',flush=True)
                    page=hit_address&~4095
                    pages=(radius+4095)//4096+1
                    window=b''.join(read(page+delta*4096,4096).ljust(4096,b'\0') for delta in range(-pages,pages+1))
                    origin=pages*4096+(hit_address-page)
                    for direction,secret in found.items():
                        location=window.find(secret)
                        if location>=0:
                            saved_key_offsets.append({'direction':'client' if direction else 'server',
                                                      'relative_to_anchor':location-origin})
                    # Try the documented QUIC_TLS_SECRETS array layout first.
                    for relative in (224,288,32,96,160):
                        for length in lengths: test(window[origin+relative:origin+relative+length])
                    for relative in range(-radius,radius,4):
                        if time.monotonic()-started>=seconds or len(found)>=2: break
                        for length in lengths: test(window[origin+relative:origin+relative+length])
                    # Follow a bounded number of readable pointer fields from
                    # the matched TLS state. Some libraries keep receive keys
                    # in separately allocated buffers.
                    queue=[window[max(0,origin-128):origin+1024]]
                    visited=set()
                    for depth in range(2):
                        next_queue=[]
                        for source in queue:
                            for field in range(0,len(source)-7,8):
                                if time.monotonic()-started>=seconds or len(found)>=2 or len(visited)>=96:
                                    break
                                pointer=struct.unpack_from('<Q',source,field)[0]
                                if not 0x10000<pointer<0x7fffffffffff or pointer in visited:
                                    continue
                                target=MBI()
                                if not kernel.VirtualQueryEx(handle,pointer,ctypes.byref(target),ctypes.sizeof(target)):
                                    continue
                                if target.State!=0x1000 or target.Type not in (0x20000,0x40000) or target.Protect&0x101:
                                    continue
                                visited.add(pointer)
                                chunk=read(pointer,min(4096,target.BaseAddress+target.RegionSize-pointer))
                                linked_ranges+=1
                                for position in range(0,max(0,len(chunk)-47),4):
                                    if time.monotonic()-started>=seconds or len(found)>=2: break
                                    for length in lengths: test(chunk[position:position+length])
                                next_queue.append(chunk[:1024])
                        queue=next_queue
                    if time.monotonic()-started>=seconds or len(found)>=2: break
                del data
        report={'same_session_anchor_matches':hits,'candidate_secrets_tested':len(tested),
                'authenticated_directions':[('client' if x else 'server') for x in found],
                'megabytes_read':round(scanned/1048576,1),'address_space_exhausted':exhausted,
                'linked_ranges_examined':linked_ranges,
                'known_secret_offsets':saved_key_offsets,
                'elapsed_seconds':round(time.monotonic()-started,1),'verified_secrets_saved_locally':len(found),
                'process_memory_written':False}
        (capture/'quic-secret-probe-report.json').write_text(json.dumps(report,indent=2))
        return report
    finally:
        kernel.CloseHandle(handle)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pid',type=int)
    parser.add_argument('--capture', type=Path, required=True,
                        help='Fresh capture belonging to this exact Player session')
    parser.add_argument('--seconds', type=float, default=55)
    args=parser.parse_args()
    if not 0 < args.seconds <= 60:
        parser.error('--seconds must be in (0, 60]')
    print(json.dumps(probe(args.pid, seconds=args.seconds, capture_dir=args.capture),indent=2))
