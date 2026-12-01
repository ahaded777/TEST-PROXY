"""Read-only property-decoder landmarks: native Mach-O or Windows PE/x64."""
import bisect
import json
import re
import struct
import sys
from pathlib import Path

if sys.platform == 'darwin':
    from macho_static import inspect
    from roblox_runtime import find_player
    terms = ['InitDeserializedChangePropertyItemFields', 'network/changepropertyitem',
             'Received property update for property not belonging to referenced class. Read offset=%X',
             'Invalid property network id. Read offset=%X', 'Error while deserializing item']
    report = inspect(find_player(), {'property_decoder': terms})
    output = Path(__file__).resolve().parent / 'diagnostics/reverse-engineering/macos-property-wire.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2))
    print(json.dumps({'report': str(output), 'format': report['format'],
                      'matched_literals': len(report['evidence']['property_decoder']),
                      'function_behavior_recovered': False}, indent=2))
else:
    import pefile
    import capstone
    from roblox_runtime import find_player
    binary=find_player()
    raw=binary.read_bytes();pe=pefile.PE(data=raw,fast_load=True)
    pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_EXCEPTION']])
    functions=sorted((e.struct.BeginAddress,e.struct.EndAddress) for e in getattr(pe,'DIRECTORY_ENTRY_EXCEPTION',[]))
    starts=[f[0] for f in functions]
    terms=['InitDeserializedChangePropertyItemFields','network/changepropertyitem',
        'Received property update for property not belonging to referenced class. Read offset=%X',
        'Invalid property network id. Read offset=%X','Error while deserializing item']
    targets={pe.get_rva_from_offset(raw.index(term.encode())):term for term in terms if term.encode() in raw}
    decoder=capstone.Cs(capstone.CS_ARCH_X86,capstone.CS_MODE_64)
    hits=[];selected={}
    for section in pe.sections:
        if not (section.Characteristics&0x20000000 or section.Name.rstrip(b'\0')==b'.text'):continue
        data=section.get_data()
        for m in re.finditer(rb'[\x48\x4c][\x8d\x8b][\x05\x0d\x15\x1d\x25\x2d\x35\x3d].{4}',data,re.S):
            rva=section.VirtualAddress+m.start()
            destination=rva+7+struct.unpack('<i',m[0][3:])[0]
            if destination not in targets:continue
            at=bisect.bisect_right(starts,rva)-1
            bounds=functions[at] if at>=0 and functions[at][1]>rva else (rva,rva+1200)
            hits.append({'term':targets[destination],'reference_rva':hex(rva),'function':list(map(hex,bounds))})
            selected[bounds]=True
    out=Path('diagnostics/reverse-engineering/property-wire');out.mkdir(parents=True,exist_ok=True)
    for start,end in selected:
        offset=pe.get_offset_from_rva(start)
        lines=[f'{ins.address-pe.OPTIONAL_HEADER.ImageBase:08x}: {ins.mnemonic} {ins.op_str}'
            for ins in decoder.disasm(raw[offset:offset+min(end-start,30000)],pe.OPTIONAL_HEADER.ImageBase+start)]
        (out/f'{start:08x}.asm').write_text('\n'.join(lines))
    (out/'references.json').write_text(json.dumps(hits,indent=2))
    print(json.dumps(hits,indent=2))
