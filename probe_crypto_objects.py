"""Locate known crypto object types read-only and verify scoped candidate keys. No key output."""
import argparse
import ctypes
import json
import struct
import time
import sys
from collections import Counter
from ctypes import wintypes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM, ChaCha20Poly1305
from probe_game_session import MBI
from inspect_game_udp import ROOT
from rbxraknet.aead import counter_candidates


def probe(pid, base, seconds=50):
    if sys.platform!='win32':raise RuntimeError('Windows/x64 crypto-object layouts are not valid for the macOS Player')
    capture=sorted((ROOT/'diagnostics/game-udp').glob('*/packets.hex'))[-1]
    lines=capture.read_text().splitlines()
    packets=[]
    seen=Counter()
    for line in list(reversed(lines[-1024:]))+lines[:1024]:
        raw=bytes.fromhex(line)
        group=raw[3], raw[7:23]
        if seen[group]<1:
            packets.append(raw)
            seen[group]+=1
        if len(packets)>=24:
            break
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.VirtualQueryEx.argtypes=[wintypes.HANDLE,ctypes.c_void_p,ctypes.POINTER(MBI),ctypes.c_size_t]
    kernel.VirtualQueryEx.restype=ctypes.c_size_t
    kernel.ReadProcessMemory.argtypes=[wintypes.HANDLE,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t)]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.OpenProcess(0x410,False,pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    def read(address,size):
        buffer=ctypes.create_string_buffer(size)
        count=ctypes.c_size_t()
        kernel.ReadProcessMemory(handle,address,buffer,size,ctypes.byref(count))
        return buffer.raw[:count.value]
    def test(key):
        if len(set(key))<12:
            return None
        for kind in (AESGCM,ChaCha20Poly1305):
            codec=kind(key)
            for raw in packets:
                hlen=raw[3]
                header,body=raw[:hlen],raw[hlen:]
                # The old research layout, plus explicit full-nonce trailers.
                layouts=[]
                hint=int.from_bytes(body[-18:-16],'little')
                for counter in counter_candidates(hint,span=2):
                    for salt in (b'mbeR',b'mber'):
                        layouts.append((counter.to_bytes(8,'little')+salt,body[:-18]+body[-16:],'counter-hint'))
                if len(body)>=28:
                    layouts.append((body[-28:-16],body[:-28]+body[-16:],'full-nonce-trailer'))
                    layouts.append((body[:12],body[12:],'full-nonce-prefix'))
                for nonce,encrypted,layout in layouts:
                    for label,aad in (('empty',b''),('outer-header',header),('prefix',header[:7])):
                        try:
                            plaintext=codec.decrypt(nonce,encrypted,aad)
                            return {'cipher':kind.__name__,'layout':layout,'aad':label,
                                    'direction':hex(hlen),'plaintext_bytes':len(plaintext)}
                        except Exception:
                            pass
        return None
    start=time.monotonic()
    address=scanned=0
    objects=[]
    tested=set()
    matches=[]
    targets={struct.pack('<Q',base+rva):name for rva,name in
             [(0x704ee50,'RakPeerCrypto'),(0x704f240,'SessionCrypto')]}
    trace=ROOT/'diagnostics/reverse-engineering/game-crypto-loaded-trace.json'
    if trace.exists():
        for item in json.loads(trace.read_text())['crypto_vtables']:
            targets[struct.pack('<Q',base+int(item['vtable_rva'],16))]=item['class']
    exhausted=False
    try:
        while time.monotonic()-start<seconds:
            region=MBI()
            if not kernel.VirtualQueryEx(handle,address,ctypes.byref(region),ctypes.sizeof(region)):
                exhausted=True
                break
            address=(region.BaseAddress or 0)+region.RegionSize
            if not region.RegionSize:
                break
            if region.State!=0x1000 or region.Type!=0x20000 or region.Protect&0x101 or not region.Protect&0xee:
                continue
            for offset in range(0,region.RegionSize,4*1024*1024):
                if time.monotonic()-start>=seconds:
                    break
                data=read(region.BaseAddress+offset,min(4*1024*1024,region.RegionSize-offset))
                scanned+=len(data)
                for needle,name in targets.items():
                    index=0
                    while (index:=data.find(needle,index))>=0:
                        object_address=region.BaseAddress+offset+index
                        index+=8
                        obj=read(object_address,128)
                        if len(obj)<64:
                            continue
                        objects.append(name)
                        sources=[obj]
                        # Known class layouts have state holders here. Read only
                        # small pointed-to ranges; never write or save their bytes.
                        for field in (0x20,0x38):
                            pointer=struct.unpack_from('<Q',obj,field)[0]
                            if 0x10000<pointer<0x7fffffffffff:
                                sources.append(read(pointer,512))
                        for source in sources:
                            for key_offset in range(0,max(0,len(source)-31),16):
                                key=source[key_offset:key_offset+32]
                                if key in tested:
                                    continue
                                tested.add(key)
                                match=test(key)
                                if match:
                                    matches.append(match)
                                    print('Authenticated decryption verified:',json.dumps(match),flush=True)
                del data
        report={'private_megabytes_read':round(scanned/1048576,1),'objects':dict(Counter(objects)),
                'scoped_candidate_keys_tested':len(tested),'authenticated_matches':matches,
                'address_space_exhausted':exhausted,'elapsed_seconds':round(time.monotonic()-start,1),
                'keys_saved':False,'memory_written':False}
        (capture.parent/'object-probe-report.json').write_text(json.dumps(report,indent=2))
        return report
    finally:
        kernel.CloseHandle(handle)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pid',type=int)
    parser.add_argument('base',type=int)
    args=parser.parse_args()
    if sys.platform!='win32':parser.error('Windows/x64 crypto-object layouts are not valid for the macOS Player')
    print(json.dumps(probe(args.pid,args.base),indent=2))
