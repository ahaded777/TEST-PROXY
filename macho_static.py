"""Read-only 64-bit Mach-O metadata/literal inspection, including universal files.

Layout reference: llvm/include/llvm/BinaryFormat/MachO.h in llvm-project.
This does not recover executable behavior or inspect another process's memory.
"""
import hashlib
from pathlib import Path
import struct
import uuid


def _range(data, offset, size):
    if offset < 0 or size < 0 or offset + size > len(data):
        raise ValueError('Mach-O range extends beyond file')


def _name(data):
    return data.split(b'\0', 1)[0].decode('utf8', 'replace')


def slices(data):
    magic = data[:4]
    layouts = {b'\xca\xfe\xba\xbe': ('>', False), b'\xbe\xba\xfe\xca': ('<', False),
               b'\xca\xfe\xba\xbf': ('>', True), b'\xbf\xba\xfe\xca': ('<', True)}
    if magic not in layouts:
        return [(0, len(data))]
    endian, wide = layouts[magic]
    _range(data, 0, 8)
    count = struct.unpack_from(endian + 'I', data, 4)[0]
    fmt = endian + ('iiQQII' if wide else 'iiIII')
    stride = struct.calcsize(fmt)
    _range(data, 8, count * stride)
    result = []
    for index in range(count):
        row = struct.unpack_from(fmt, data, 8 + index * stride)
        offset, size = row[2:4]
        _range(data, offset, size)
        if offset < 8 + count * stride:
            raise ValueError('Mach-O slice overlaps its universal header')
        if any(offset < previous + length and previous < offset + size for previous, length in result):
            raise ValueError('Mach-O universal slices overlap')
        result.append((offset, size))
    if not result:
        raise ValueError('Mach-O universal file contains no slices')
    return result


def inspect(path, terms):
    path = Path(path)
    data = path.read_bytes()
    result = {'file': str(path), 'format': 'Mach-O', 'size': len(data),
              'sha256': hashlib.sha256(data).hexdigest(), 'architectures': [],
              'evidence': {category: [] for category in terms}, 'imports': [], 'exports': [],
              'direct_rip_references': [], 'direct_reference_scan_performed': False,'import_stubs':[]}
    for offset, size in slices(data):
        blob = data[offset:offset + size]
        endian = {b'\xcf\xfa\xed\xfe': '<', b'\xfe\xed\xfa\xcf': '>'}.get(blob[:4])
        if endian is None:
            raise ValueError('Expected a 64-bit Mach-O slice')
        _range(blob, 0, 32)
        _, cpu, subtype, filetype, count, command_bytes, flags, _ = struct.unpack_from(endian + 'IiiIIIII', blob)
        _range(blob, 32, command_bytes)
        if count > command_bytes // 8:
            raise ValueError('Invalid Mach-O load-command count')
        architecture = {0x100000c: 'arm64', 0x1000007: 'x86_64'}.get(cpu, hex(cpu))
        entry = {'architecture': architecture, 'cpu_subtype': subtype, 'file_type': filetype,
                 'file_offset': offset, 'flags': hex(flags), 'segments': [], 'sections': [], 'libraries': []}
        position = 32
        symbols=None;indirect=None
        for _ in range(count):
            _range(blob, position, 8)
            command, length = struct.unpack_from(endian + 'II', blob, position)
            if length < 8 or position + length > 32 + command_bytes:
                raise ValueError('Invalid Mach-O load-command length')
            if command == 0x19:  # LC_SEGMENT_64
                if length < 72:
                    raise ValueError('Truncated Mach-O segment')
                values = struct.unpack_from(endian + 'II16sQQQQiiII', blob, position)
                _, _, name, address, vmsize, fileoff, filesize, _, protection, sections, _ = values
                _range(blob, fileoff, filesize)
                if 72 + 80 * sections > length:
                    raise ValueError('Truncated Mach-O section table')
                entry['segments'].append({'name': _name(name), 'address': address, 'virtual_size': vmsize,
                                          'file_offset': fileoff, 'file_size': filesize,
                                          'executable': bool(protection & 4)})
                for index in range(sections):
                    row = struct.unpack_from(endian + '16s16sQQIIIIIIII', blob, position + 72 + index * 80)
                    section, segment, address, section_size, section_offset = row[:5]
                    # Zero-fill sections have no corresponding file bytes.
                    zero_fill = row[8] & 0xff in (1, 0xc, 0x12)
                    if not zero_fill:
                        _range(blob, section_offset, section_size)
                    entry['sections'].append({'name': _name(section), 'segment': _name(segment),
                                              'address': address, 'size': section_size,
                                              'file_offset': section_offset, 'zero_fill': zero_fill,
                                              'type':row[8]&0xff,'indirect_symbol_index':row[9],
                                              'stub_size':row[10]})
            elif command==0x2:  # LC_SYMTAB
                if length<24:raise ValueError('Truncated Mach-O symbol command')
                symoff,nsyms,stroff,strsize=struct.unpack_from(endian+'IIII',blob,position+8)
                _range(blob,symoff,nsyms*16);_range(blob,stroff,strsize)
                symbols=(symoff,nsyms,stroff,strsize)
            elif command==0xb:  # LC_DYSYMTAB
                if length<80:raise ValueError('Truncated Mach-O dynamic symbol command')
                values=struct.unpack_from(endian+'18I',blob,position+8)
                indirect=(values[12],values[13]);_range(blob,indirect[0],indirect[1]*4)
            elif command == 0x1b:  # LC_UUID
                if length < 24:
                    raise ValueError('Truncated Mach-O UUID')
                entry['uuid'] = str(uuid.UUID(bytes=blob[position + 8:position + 24]))
            elif command == 0x26:  # LC_FUNCTION_STARTS (encoded address deltas)
                if length < 16:raise ValueError('Truncated Mach-O function-start command')
                table_offset,table_size=struct.unpack_from(endian+'II',blob,position+8)
                _range(blob,table_offset,table_size)
                entry['function_start_data']={'file_offset':offset+table_offset,'size':table_size}
            elif command in (0xc, 0x80000018, 0x8000001f, 0x80000023, 0x20):
                if length < 24:
                    raise ValueError('Truncated Mach-O dylib command')
                name_offset = struct.unpack_from(endian + 'I', blob, position + 8)[0]
                if not 24 <= name_offset < length:
                    raise ValueError('Invalid Mach-O dylib name offset')
                entry['libraries'].append(_name(blob[position + name_offset:position + length]))
            position += length
        if position != 32 + command_bytes:
            raise ValueError('Mach-O load commands do not fill their declared range')
        if symbols is not None and indirect is not None:
            symoff,nsyms,stroff,strsize=symbols;tableoff,tablecount=indirect
            strings=blob[stroff:stroff+strsize]
            for section in entry['sections']:
                if section['type']!=8:continue  # S_SYMBOL_STUBS
                stride=section['stub_size'];first=section['indirect_symbol_index']
                if not stride or section['size']%stride:raise ValueError('Invalid Mach-O import stub stride')
                stubcount=section['size']//stride
                if first+stubcount>tablecount:raise ValueError('Mach-O stub index exceeds indirect symbols')
                for index in range(stubcount):
                    symbol=struct.unpack_from(endian+'I',blob,tableoff+4*(first+index))[0]
                    if symbol&0xc0000000:continue  # LOCAL / ABS entries have no symbol index.
                    if symbol>=nsyms:raise ValueError('Mach-O indirect symbol index outside symbol table')
                    strx,kind,_,descriptor,_=struct.unpack_from(endian+'IBBHQ',blob,symoff+symbol*16)
                    if kind&0xe0 or kind&0x0e:continue  # Only undefined non-debug imports.
                    if strx>=strsize:raise ValueError('Mach-O import name outside string table')
                    end=strings.find(b'\0',strx)
                    if end<0:raise ValueError('Unterminated Mach-O import name')
                    name=strings[strx:end].decode('utf8','replace')
                    if not name:continue
                    ordinal=(descriptor>>8)&255
                    library=entry['libraries'][ordinal-1] if 1<=ordinal<=len(entry['libraries']) else None
                    result['import_stubs'].append({'architecture':architecture,
                        'address':section['address']+stride*index,
                        'file_offset':offset+section['file_offset']+stride*index,
                        'symbol':name,'library':library})
        for category, literals in terms.items():
            for term in literals:
                needle = term.encode()
                found = blob.find(needle)
                if found < 0:
                    continue
                section = next((s for s in entry['sections'] if not s['zero_fill'] and
                                s['file_offset'] <= found < s['file_offset'] + s['size']), None)
                result['evidence'][category].append({'term': term, 'architecture': architecture,
                    'file_offset': hex(offset + found), 'slice_offset': hex(found),
                    'address': hex(section['address'] + found - section['file_offset']) if section else None,
                    'section': section['segment'] + ',' + section['name'] if section else None,
                    'occurrences': blob.count(needle)})
        result['architectures'].append(entry)
        result['imports'].extend(entry['libraries'])
    result['limitations'] = ['Literal presence does not establish execution, reachability, or recovered function behavior.',
                             'Static addresses are unslid; they are not live process addresses.',
                             'Import stubs are resolved from indirect symbols when those tables exist; exports and stripped local symbols are not recovered.',
                             'Instruction cross-reference analysis is not performed by this metadata reader.']
    return result
