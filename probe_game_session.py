"""Read-only, bounded same-session AES key verification. Never writes memory or saves keys."""
import argparse
import ctypes
import json
import time
import sys
from collections import Counter
from ctypes import wintypes
from pathlib import Path

import numpy as np
from inspect_game_udp import ROOT
from rbxraknet.aead import AeadCodec
from rbxraknet.framing import parse


class MBI(ctypes.Structure):
    _fields_ = [('BaseAddress', ctypes.c_void_p), ('AllocationBase', ctypes.c_void_p),
                ('AllocationProtect', wintypes.DWORD), ('PartitionId', wintypes.WORD),
                ('RegionSize', ctypes.c_size_t), ('State', wintypes.DWORD),
                ('Protect', wintypes.DWORD), ('Type', wintypes.DWORD)]


def schedule_offsets(blob):
    """AES-256 expansion has six independent XOR relations per initial 64 bytes."""
    for phase in range(4):
        size = (len(blob) - phase) // 4
        if size < 60:
            continue
        a = np.frombuffer(blob, dtype='<u4', count=size, offset=phase)
        n = size - 59
        mask = (a[9:9+n] ^ a[8:8+n]) == a[1:1+n]
        mask &= (a[10:10+n] ^ a[9:9+n]) == a[2:2+n]
        mask &= (a[11:11+n] ^ a[10:10+n]) == a[3:3+n]
        mask &= (a[13:13+n] ^ a[12:12+n]) == a[5:5+n]
        mask &= (a[14:14+n] ^ a[13:13+n]) == a[6:6+n]
        mask &= (a[15:15+n] ^ a[14:14+n]) == a[7:7+n]
        mask &= a[8:8+n] != 0
        for index in np.flatnonzero(mask):
            offset = phase + int(index) * 4
            if len(set(blob[offset:offset+32])) >= 16:
                yield offset


def probe(pid, capture, seconds=45, max_mb=1024, start_address=0):
    if sys.platform!='win32':raise RuntimeError('Windows process-memory probe; use key logs and offline decoding on macOS')
    packets = []
    seen = Counter()
    # Rekeying is frequent: test current memory against the newest captured epochs.
    for line in reversed(capture.read_text(encoding='ascii').splitlines()[-2048:]):
        packet = parse(bytes.fromhex(line.strip()))
        group = packet.direction, packet.epoch_tag
        if seen[group] < 2:
            packets.append(packet)
            seen[group] += 1
        if len(packets) >= 48:
            break
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
    kernel.VirtualQueryEx.restype = ctypes.c_size_t
    kernel.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x410, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    started = time.monotonic()
    address = start_address
    scanned = denied = candidates = 0
    exhausted = False
    verified = {}
    tested = set()
    try:
        while time.monotonic() - started < seconds and scanned < max_mb * 1024 * 1024:
            region = MBI()
            if not kernel.VirtualQueryEx(handle, address, ctypes.byref(region), ctypes.sizeof(region)):
                exhausted = True
                break
            start, length = region.BaseAddress or 0, region.RegionSize
            if length == 0:
                exhausted = True
                break
            address = start + length
            # Query committed private readable memory; never change protections.
            if region.State != 0x1000 or region.Type != 0x20000 or region.Protect & 0x101 or not region.Protect & 0xee:
                continue
            for offset in range(0, length, 4 * 1024 * 1024 - 256):
                if time.monotonic() - started >= seconds or scanned >= max_mb * 1024 * 1024:
                    address = start + offset
                    break
                size = min(4 * 1024 * 1024, length - offset)
                buffer = ctypes.create_string_buffer(size)
                read = ctypes.c_size_t()
                kernel.ReadProcessMemory(handle, start + offset, buffer, size, ctypes.byref(read))
                if not read.value:
                    denied += 1
                    continue
                blob = buffer.raw[:read.value]
                scanned += len(blob)
                for location in schedule_offsets(blob):
                    candidates += 1
                    raw = blob[location:location+32]
                    for key in (raw, b''.join(raw[i:i+4][::-1] for i in range(0, 32, 4))):
                        if key in tested:
                            continue
                        tested.add(key)
                        codec = AeadCodec(key)
                        for packet in packets:
                            plaintext, counter = codec.decrypt(packet, span=4)
                            if plaintext is not None:
                                verified[packet.direction] = codec
                                print(f'Authenticated game decryption verified for direction 0x{packet.direction:02x}', flush=True)
                                break
                del blob, buffer
        report = {'read_megabytes': round(scanned / 1048576, 1), 'unreadable_chunks': denied,
                  'schedule_candidates': candidates, 'elapsed_seconds': round(time.monotonic()-started, 1),
                  'authenticated_directions': [f'0x{x:02x}' for x in verified],
                  'next_scan_address': address, 'address_space_exhausted': exhausted,
                  'memory_written': False, 'keys_saved': False}
        if verified:
            passed = failed = 0
            plaintext_path = capture.parent / 'authenticated-plaintext.hex'
            with capture.open(encoding='ascii') as source, plaintext_path.open('w', encoding='ascii') as output:
                for line in source:
                    packet = parse(bytes.fromhex(line.strip()))
                    codec = verified.get(packet.direction)
                    plaintext, counter = codec.decrypt(packet, span=4) if codec else (None, None)
                    if plaintext is None:
                        failed += 1
                    else:
                        passed += 1
                        output.write(plaintext.hex() + '\n')
            report.update(authenticated_packets=passed, unmatched_packets=failed)
        (capture.parent / 'key-probe-report.json').write_text(json.dumps(report, indent=2))
        return report
    finally:
        kernel.CloseHandle(handle)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pid', type=int)
    parser.add_argument('--seconds', type=int, default=45)
    parser.add_argument('--max-mb', type=int, default=1024)
    parser.add_argument('--start-address', type=int, default=0)
    args = parser.parse_args()
    if sys.platform!='win32':parser.error('Windows process-memory probe; use key logs and offline decoding on macOS')
    captures = sorted((ROOT / 'diagnostics/game-udp').glob('*/packets.hex'))
    if not captures:
        parser.error('No game capture exists')
    print(json.dumps(probe(args.pid, captures[-1], seconds=args.seconds, max_mb=args.max_mb,
                           start_address=args.start_address), indent=2))
