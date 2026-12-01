"""Read-only PE reference and RTTI tracing for game-crypto landmarks."""
import json
import struct
import argparse
import sys
import ctypes
from ctypes import wintypes
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent
EXE = Path(r'C:\Users\User\AppData\Local\Fishstrap\Versions\version-2c6fd5e09aaf4cfa\RobloxPlayerBeta.exe')


def read_loaded_text(pid, module_base, pe):
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x410, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    overrides, count = {}, 0
    try:
        for section in pe.sections:
            if section.Name.rstrip(b'\0') != b'.text':
                continue
            raw = bytearray(section.SizeOfRawData)
            # Mixed page protections make a large ReadProcessMemory span fail.
            # Read each page without changing any protections.
            for offset in range(0, len(raw), 4096):
                size = min(4096, len(raw)-offset)
                buffer = ctypes.create_string_buffer(size)
                read = ctypes.c_size_t()
                kernel.ReadProcessMemory(handle, module_base+section.VirtualAddress+offset,
                                         buffer, size, ctypes.byref(read))
                raw[offset:offset+read.value] = buffer.raw[:read.value]
                count += read.value
            overrides[section.VirtualAddress] = bytes(raw)
    finally:
        kernel.CloseHandle(handle)
    return overrides, count


def trace(pid=None, module_base=None):
    if sys.platform!='win32':raise RuntimeError('Windows PE/x64 tracing requires its original build; use inspect_roblox_avatar.py for macOS')
    import capstone
    import pefile
    data = EXE.read_bytes()
    pe = pefile.PE(data=data, fast_load=True)
    overrides, loaded_bytes = read_loaded_text(pid, module_base, pe) if pid else ({}, 0)
    base = pe.OPTIONAL_HEADER.ImageBase
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    md.detail = True
    targets = {}
    for term in (b'UniqueNumbeR', b'UniqueNumber', b'RakNetEarlyPublicKey',
                 b'.?AVRakPeerCrypto@Security@RBX@@', b'.?AVSessionCrypto@Security@RBX@@',
                 b'.?AVQuicSessionCrypto@Security@RBX@@',
                 b'.?AVClientRuppGenerator@Rupp@RBX@@', b'.?AVRuppTokenProcessor@Rupp@RBX@@',
                 b'.?AUCryptoCtxOwner@Impl@RbxTransport@RBX@@',
                 b'.?AVQuicCryptoClientContext@Protocol@RbxTransport@RBX@@',
                 b'.?AVQuicCryptoRpkClientContext@Protocol@RbxTransport@RBX@@'):
        offset = data.find(term)
        if offset >= 0:
            targets[pe.get_rva_from_offset(offset)] = term.decode()
    refs = []
    for section in pe.sections:
        if not section.Characteristics & 0x20000000 and section.Name.rstrip(b'\0') != b'.text':
            continue
        raw = overrides.get(section.VirtualAddress, section.get_data())
        for phase in range(4):
            size = (len(raw)-phase)//4
            disps = np.frombuffer(raw, dtype='<i4', count=size, offset=phase)
            positions = np.arange(size, dtype=np.int64)*4 + phase
            destinations = disps.astype(np.int64) + positions + 4 + section.VirtualAddress
            for index in np.flatnonzero(np.isin(destinations, list(targets))):
                offset = int(positions[index])
                destination = int(destinations[index])
                for start in range(max(0, offset-12), offset):
                    instruction = next(md.disasm(raw[start:offset+4], base+section.VirtualAddress+start), None)
                    if instruction and instruction.address + instruction.size == base+section.VirtualAddress+offset+4:
                        if any(op.type == capstone.x86.X86_OP_MEM and op.mem.base == capstone.x86.X86_REG_RIP
                               and instruction.address+instruction.size+op.mem.disp == base+destination
                               for op in instruction.operands):
                            refs.append({'term': targets[destination], 'rva': hex(instruction.address-base),
                                         'instruction': f'{instruction.mnemonic} {instruction.op_str}'})
                
    classes = []
    for string_rva, term in targets.items():
        if not term.startswith(('.?AV','.?AU')):
            continue
        type_rva = string_rva - 16
        needle = struct.pack('<I', type_rva)
        offset = 0
        while (offset := data.find(needle, offset)) >= 0:
            locator = offset - 12
            offset += 1
            if locator < 0 or locator+24 > len(data):
                continue
            fields = struct.unpack_from('<6I', data, locator)
            rva = pe.get_rva_from_offset(locator)
            if fields[0] != 1 or fields[5] != rva:
                continue
            cursor = 0
            pointer = struct.pack('<Q', base+rva)
            while (cursor := data.find(pointer, cursor)) >= 0:
                vtable_offset = cursor+8
                cursor += 1
                functions = []
                for slot in range(20):
                    pointer_value = struct.unpack_from('<Q', data, vtable_offset+8*slot)[0]
                    func_rva = pointer_value-base
                    func_section = pe.get_section_by_rva(func_rva)
                    if not func_section or not (func_section.Characteristics & 0x20000000 or func_section.Name.rstrip(b'\0') == b'.text'):
                        break
                    func_offset = pe.get_offset_from_rva(func_rva)
                    func_data = overrides.get(func_section.VirtualAddress)
                    if func_data is not None:
                        relative = func_rva-func_section.VirtualAddress
                        func_data = func_data[relative:relative+80]
                    else:
                        func_data = data[func_offset:func_offset+80]
                    instructions = list(md.disasm(func_data, pointer_value))[:10] if any(func_data) else []
                    functions.append({'slot':slot,'rva':hex(func_rva),
                                      'first_instructions':[f'{i.mnemonic} {i.op_str}' for i in instructions]})
                classes.append({'class':term,'type_descriptor_rva':hex(type_rva),
                                'locator_rva':hex(rva),'vtable_rva':hex(pe.get_rva_from_offset(vtable_offset)),
                                'functions':functions})
    return {'image_base':hex(base),'loaded_code_bytes_read':loaded_bytes,
            'landmarks':{name:hex(rva) for rva,name in targets.items()},
            'rip_references':refs,'crypto_vtables':classes,
            'limitation':'Static references and RTTI do not establish which implementation runs in a game session.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid', type=int)
    parser.add_argument('--base', type=int)
    args = parser.parse_args()
    if sys.platform!='win32':parser.error('Windows PE/x64 tracing requires its original build; use inspect_roblox_avatar.py for macOS')
    if bool(args.pid) != bool(args.base):
        parser.error('--pid and --base must be provided together')
    result = trace(args.pid, args.base)
    output = ROOT / ('diagnostics/reverse-engineering/game-crypto-loaded-trace.json' if args.pid else 'diagnostics/reverse-engineering/game-crypto-trace.json')
    output.write_text(json.dumps(result,indent=2))
    print(json.dumps({'loaded_code_bytes_read':result['loaded_code_bytes_read'],
                      'rip_references':result['rip_references'],
                      'vtables':[{'class':item['class'],'rva':item['vtable_rva'],
                                  'methods':[f['rva'] for f in item['functions']]}
                                 for item in result['crypto_vtables']]},indent=2))
