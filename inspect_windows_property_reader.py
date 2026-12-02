"""Bounded read-only property-code landmarks in the current installed Windows Player.

Uses ordinary process query/read access. Never changes protections, writes memory,
attaches a debugger, injects code, or dumps memory. Only code-site disassembly and
aggregate access results are saved locally.
"""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import time


TERMS = ('InitDeserializedChangePropertyItemFields', 'network/changepropertyitem',
         'Received property update for property not belonging to referenced class. Read offset=%X',
         'Invalid property network id. Read offset=%X', 'Error while deserializing item',
         'Replication: Bad re-binding in deserialize new instance %s-%s << %s, %s-%s')


def rip_references(data, rva, targets):
    for match in re.finditer(rb'[\x48\x4c][\x8d\x8b][\x05\x0d\x15\x1d\x25\x2d\x35\x3d].{4}', data, re.S):
        site = rva + match.start()
        destination = site + 7 + struct.unpack_from('<i', match[0], 3)[0]
        if destination in targets:
            yield site, targets[destination]


def direct_call_references(data, rva, targets):
    for match in re.finditer(rb'\xe8....', data, re.S):
        site = rva + match.start()
        destination = site + 5 + struct.unpack_from('<i', match[0], 1)[0]
        if destination in targets:
            yield site, targets[destination]


def contiguous_spans(spans):
    result = []
    for offset, size in spans:
        if size <= 0:
            continue
        if result and result[-1][0]+result[-1][1] == offset:
            begin, old_size = result[-1]
            result[-1] = (begin, old_size+size)
        else:
            result.append((offset, size))
    return result


def inspect(pid, output, ranges=(), tables=(), extra_targets=(), call_targets=()):
    if sys.platform != 'win32':
        raise RuntimeError('Windows process inspection only')
    import capstone
    import pefile
    from roblox_runtime import find_player
    from probe_game_session import MBI
    executable = find_player().resolve()
    binary = executable.read_bytes()
    pe = pefile.PE(data=binary, fast_load=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    psapi = ctypes.WinDLL('psapi', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                       ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    kernel.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
    kernel.VirtualQueryEx.restype = ctypes.c_size_t
    psapi.EnumProcessModulesEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                         ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
    psapi.GetModuleFileNameExW.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.LPWSTR, wintypes.DWORD]
    report = {'binary_sha256': hashlib.sha256(binary).hexdigest(), 'pid': pid,
              'scope': 'ordinary_read_only_code_landmarks', 'process_memory_written': False,
              'protection_changes': False, 'read_bytes': 0, 'unreadable_pages': 0,
              'guard_or_uncommitted_pages': 0, 'references': []}
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    handle = kernel.OpenProcess(0x410, False, pid)
    if not handle:
        report.update(stage='OpenProcess', winerror=ctypes.get_last_error())
        (output / 'report.json').write_text(json.dumps(report, indent=2))
        return report
    started = time.monotonic()
    try:
        modules = (ctypes.c_void_p * 1024)()
        needed = wintypes.DWORD()
        if not psapi.EnumProcessModulesEx(handle, modules, ctypes.sizeof(modules), ctypes.byref(needed), 3):
            raise ctypes.WinError(ctypes.get_last_error())
        base = None
        for module in list(modules)[:min(1024, needed.value // ctypes.sizeof(ctypes.c_void_p))]:
            path = ctypes.create_unicode_buffer(32768)
            if psapi.GetModuleFileNameExW(handle, module, path, len(path)) and Path(path.value).resolve() == executable:
                base = module
                break
        if base is None:
            raise ValueError('PID does not expose the resolved installed Player module')
        if len(ranges) > 8 or len(tables) > 8:
            raise ValueError('At most eight bounded code ranges may be inspected')
        report['jump_tables'] = []
        for rva, count in tables:
            if not 0 < count <= 256 or not any(
                    section.Name.rstrip(b'\0') == b'.text'
                    and section.VirtualAddress <= rva
                    and rva + count*4 <= section.VirtualAddress + section.Misc_VirtualSize
                    for section in pe.sections):
                raise ValueError('Jump table must be bounded inside Player code')
            region = MBI()
            if (not kernel.VirtualQueryEx(handle, base+rva, ctypes.byref(region), ctypes.sizeof(region))
                    or region.State != 0x1000 or region.Protect & 0x101):
                raise ValueError('Jump table is not ordinarily readable')
            buffer = ctypes.create_string_buffer(count*4)
            read = ctypes.c_size_t()
            kernel.ReadProcessMemory(handle, base+rva, buffer, len(buffer), ctypes.byref(read))
            if read.value != count*4:
                raise ValueError('Jump table could not be read completely')
            report['read_bytes'] += read.value
            values = struct.unpack('<'+'I'*count, buffer.raw)
            if any(value >= pe.OPTIONAL_HEADER.SizeOfImage for value in values):
                raise ValueError('Table is not an array of image-relative destinations')
            report['jump_tables'].append({'rva': hex(rva), 'destinations': [hex(value) for value in values]})
        for rva, length in ranges:
            if not 0 < length <= 65536 or not any(
                    section.Name.rstrip(b'\0') == b'.text'
                    and section.VirtualAddress <= rva
                    and rva + length <= section.VirtualAddress + section.Misc_VirtualSize
                    for section in pe.sections):
                raise ValueError('Requested range must be a bounded span inside Player code')
            code = bytearray(length)
            readable_spans = []
            for offset in range(0, length, 4096):
                address = base + rva + offset
                region = MBI()
                if (not kernel.VirtualQueryEx(handle, address, ctypes.byref(region), ctypes.sizeof(region))
                        or region.State != 0x1000 or region.Protect & 0x101):
                    report['guard_or_uncommitted_pages'] += 1
                    continue
                count = ctypes.c_size_t()
                size = min(4096, length-offset)
                buffer = ctypes.create_string_buffer(size)
                kernel.ReadProcessMemory(handle, address, buffer, size, ctypes.byref(count))
                code[offset:offset+count.value] = buffer.raw[:count.value]
                report['read_bytes'] += count.value
                if count.value:
                    readable_spans.append((offset, count.value))
                if count.value != size:
                    report['unreadable_pages'] += 1
            disassembler = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
            # Missing/guarded pages are not zero-filled instructions. Preserve
            # their absence explicitly instead of disassembling invented bytes.
            contiguous = contiguous_spans(readable_spans)
            lines = [f'; requested RVA {rva:x}, bytes {length}; readable spans {len(contiguous)}']
            for offset, size in contiguous:
                lines.extend(f'{instruction.address:08x}: {instruction.mnemonic} {instruction.op_str}'
                             for instruction in disassembler.disasm(bytes(code[offset:offset+size]), rva+offset))
            (output / f'code-{rva:x}.asm').write_text('\n'.join(lines))
        targets = {}
        for term in TERMS:
            position = binary.find(term.encode())
            if position >= 0:
                targets[pe.get_rva_from_offset(position)] = term
        if len(extra_targets) > 8 or any(not 0 <= rva < pe.OPTIONAL_HEADER.SizeOfImage for rva in extra_targets):
            raise ValueError('At most eight image-relative reference targets may be inspected')
        targets.update({rva: f'image_reference_{rva:x}' for rva in extra_targets})
        if len(call_targets)>8 or any(not 0<=rva<pe.OPTIONAL_HEADER.SizeOfImage for rva in call_targets):
            raise ValueError('At most eight image-relative call targets may be inspected')
        call_names={rva:f'direct_call_{rva:x}' for rva in call_targets}
        disassembler = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
        inspected = 0
        for section in ([] if ranges or tables else pe.sections):
            if section.Name.rstrip(b'\0') != b'.text':
                continue
            size = min(section.SizeOfRawData, section.Misc_VirtualSize)
            if inspected + size > 128 * 1024 * 1024:
                raise ValueError('Code inspection exceeds the 128 MiB bound')
            inspected += size
            data = bytearray(size)
            readable_spans = []
            for offset in range(0, size, 4096):
                if time.monotonic() - started > 45:
                    raise TimeoutError('Read-only inspection reached its 45-second bound')
                address = base + section.VirtualAddress + offset
                region = MBI()
                if (not kernel.VirtualQueryEx(handle, address, ctypes.byref(region), ctypes.sizeof(region))
                        or region.State != 0x1000 or region.Protect & 0x101):
                    report['guard_or_uncommitted_pages'] += 1
                    continue
                count = ctypes.c_size_t()
                length = min(4096, size - offset)
                buffer = ctypes.create_string_buffer(length)
                kernel.ReadProcessMemory(handle, address, buffer, length, ctypes.byref(count))
                data[offset:offset + count.value] = buffer.raw[:count.value]
                report['read_bytes'] += count.value
                if count.value:
                    readable_spans.append((offset, count.value))
                if count.value != length:
                    report['unreadable_pages'] += 1
            spans = contiguous_spans(readable_spans)
            references=list(rip_references(data, section.VirtualAddress, targets))
            references.extend(direct_call_references(data, section.VirtualAddress, call_names))
            for site, term in references:
                if len(report['references']) >= 64:
                    break
                offset = site - section.VirtualAddress
                span = next(((begin, length) for begin, length in spans
                             if begin <= offset and offset+7 <= begin+length), None)
                if span is None:
                    continue
                begin, length = span
                start = max(begin, offset - 96)
                end = min(begin+length, offset+512)
                lines = [f'{instruction.address:08x}: {instruction.mnemonic} {instruction.op_str}'
                         for instruction in disassembler.disasm(bytes(data[start:end]),
                                                                 section.VirtualAddress + start)]
                filename = f'property-site-{site:x}.asm'
                (output / filename).write_text('\n'.join(lines))
                report['references'].append({'term': term, 'site_rva': hex(site), 'code_file': filename})
            del data
        report['stage'] = 'completed'
    except (OSError, ValueError, TimeoutError) as error:
        report.update(stage='stopped', error_type=type(error).__name__,
                      winerror=getattr(error, 'winerror', None))
    finally:
        kernel.CloseHandle(handle)
    report['elapsed_seconds'] = round(time.monotonic() - started, 3)
    report['all_requested_code_readable'] = not (report['guard_or_uncommitted_pages'] or report['unreadable_pages'])
    (output / 'report.json').write_text(json.dumps(report, indent=2))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pid', type=int)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--code-rva', action='append', type=lambda value: int(value, 0), default=[])
    parser.add_argument('--code-size', type=lambda value: int(value, 0), default=4096)
    parser.add_argument('--jump-table-rva', action='append', type=lambda value: int(value, 0), default=[])
    parser.add_argument('--jump-table-count', type=int, default=71)
    parser.add_argument('--target-rva', action='append', type=lambda value: int(value, 0), default=[])
    parser.add_argument('--call-target-rva', action='append', type=lambda value: int(value, 0), default=[])
    args = parser.parse_args()
    print(json.dumps(inspect(args.pid, args.output,
                             [(rva, args.code_size) for rva in args.code_rva],
                             [(rva, args.jump_table_count) for rva in args.jump_table_rva],
                             args.target_rva, args.call_target_rva), indent=2))
