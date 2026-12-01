"""Read-only static inspection of the installed Roblox avatar/replication code."""
import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path



TERMS = {
    'appearance_interfaces': [
        'HumanoidDescription', 'ApplyDescription', 'ApplyDescriptionAsync',
        'LoadCharacterWithHumanoidDescriptionAsync', 'GetHumanoidDescriptionFromUserIdAsync',
        'CreateHumanoidModelFromDescriptionAsync', 'CharacterAppearanceId',
        'ClearCachedAvatarAppearance', 'SetCharacterAppearanceJson'],
    'avatar_http_parsing': [
        'AvatarFetchParser::parseUseR15', 'assetAndAssetTypeIds', 'animationAssetIds',
        'avatarFetchRequestTime', 'DebugDisableAvatarFetchCacheInEmergency',
        'AvatarFetchRCCCacheMaxEntries', 'BustAvatarFetchCache'],
    'character_assembly': [
        'loadCharacterStart', 'loadCharacterAppearanceAssets', 'applyCharacterAppearanceAssets',
        'finishCharacterLoading', 'loadCharacterLayeredClothing',
        'CharacterAppearanceLoaded', 'CharacterAdded'],
    'replication': [
        'ClientReplicator', 'DataModelReplicator', 'NetworkClient',
        'ServerApplyDescription', 'PlayerCharacterLoaded'],
    'runtime_checks': [
        'Humanoid::ApplyDescription() can only be called by the backend server',
        'Humanoid::ApplyDescription() on a server-created Humanoid can only be called on the server',
        'The current HumanoidDescription does not match the assets currently applied to the character',
        'Humanoid::ApplyDescription() Humanoid has no HumanoidRootPart'],
}


def string_at(data, pos):
    begin, end = pos, pos
    while begin and 32 <= data[begin-1] <= 126:
        begin -= 1
    while end < len(data) and 32 <= data[end] <= 126:
        end += 1
    if end - begin > 1200:
        begin, end = max(begin, pos-100), min(end, pos+300)
    return begin, data[begin:end].decode('ascii')


def inspect(path):
    path=Path(path)
    with path.open('rb') as source:magic=source.read(4)
    if magic in (b'\xcf\xfa\xed\xfe',b'\xfe\xed\xfa\xcf',b'\xca\xfe\xba\xbe',b'\xbe\xba\xfe\xca',b'\xca\xfe\xba\xbf',b'\xbf\xba\xfe\xca'):
        from macho_static import inspect as inspect_macho
        return inspect_macho(path,TERMS)
    import capstone
    import pefile
    data = path.read_bytes()
    pe = pefile.PE(data=data, fast_load=False)
    base = pe.OPTIONAL_HEADER.ImageBase
    sections = [{'name': s.Name.rstrip(b'\0').decode('ascii', 'replace'),
                 'file_offset': hex(s.PointerToRawData), 'rva': hex(s.VirtualAddress),
                 'raw_bytes': s.SizeOfRawData, 'executable': bool(s.Characteristics & 0x20000000)}
                for s in pe.sections]
    imports = {}
    for library in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', []):
        imports[library.dll.decode('ascii', 'replace')] = [
            item.name.decode('ascii', 'replace') if item.name else f'ordinal:{item.ordinal}'
            for item in library.imports]
    exports = [item.name.decode('ascii', 'replace') for item in getattr(getattr(pe, 'DIRECTORY_ENTRY_EXPORT', None), 'symbols', []) if item.name]
    result = {'file': str(path), 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
              'machine': hex(pe.FILE_HEADER.Machine), 'image_base': hex(base),
              'entry_point_rva': hex(pe.OPTIONAL_HEADER.AddressOfEntryPoint),
              'sections': sections, 'imports': imports, 'exports': exports,
              'embedded_pdb_paths': [], 'evidence': {}, 'direct_rip_references': []}
    for debug in getattr(pe, 'DIRECTORY_ENTRY_DEBUG', []):
        blob = data[debug.struct.PointerToRawData:debug.struct.PointerToRawData+debug.struct.SizeOfData]
        if blob.startswith(b'RSDS'):
            result['embedded_pdb_paths'].append(blob[24:].split(b'\0')[0].decode('utf8', 'replace'))
    targets = {}
    for category, terms in TERMS.items():
        found = []
        for term in terms:
            pos = data.find(term.encode())
            if pos < 0:
                continue
            start, literal = string_at(data, pos)
            rva = pe.get_rva_from_offset(start)
            section = pe.get_section_by_rva(rva)
            found.append({'term': term, 'literal': literal, 'file_offset': hex(start),
                          'rva': hex(rva), 'section': section.Name.rstrip(b'\0').decode('ascii', 'replace') if section else None,
                          'occurrences': data.count(term.encode())})
            targets[rva] = term
        result['evidence'][category] = found
    # This is a limited direct-reference scan, not a complete recovered call graph.
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    pattern = re.compile(rb'[\x48\x4c](?:\x8d|\x8b)[\x05\x0d\x15\x1d\x25\x2d\x35\x3d].{4}', re.S)
    for section in pe.sections:
        if not section.Characteristics & 0x20000000:
            continue
        raw = section.get_data()
        for match in pattern.finditer(raw):
            pos = match.start()
            rva = section.VirtualAddress + pos
            destination = rva + 7 + struct.unpack('<i', raw[pos+3:pos+7])[0]
            if destination in targets:
                instruction = next(md.disasm(raw[pos:pos+7], base+rva), None)
                if instruction:
                    result['direct_rip_references'].append({
                        'term': targets[destination], 'instruction_rva': hex(rva),
                        'instruction': instruction.mnemonic + ' ' + instruction.op_str})
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--version-dir',type=Path,help='Windows Player install directory')
    parser.add_argument('--binary',type=Path,help='Explicit Mach-O or Windows PE binary')
    parser.add_argument('--output', default='diagnostics/reverse-engineering/avatar-static-report.json')
    args = parser.parse_args()
    from roblox_runtime import find_player
    if args.binary:paths=[args.binary]
    elif sys.platform=='darwin':paths=[find_player()]
    else:
        install=args.version_dir or find_player().parent
        paths=[install/name for name in ('RobloxPlayerBeta.exe','RobloxPlayerBeta.dll') if (install/name).exists()]
    results = [inspect(path) for path in paths]
    output = Path(args.output); output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({'method': 'static binary metadata and literals; limited x64 references for PE only',
                                  'limitations': ['Embedded strings establish presence, not execution or reachability.',
                                                  'The direct-reference scan is not a complete disassembly or call graph.',
                                                  'No executable files or running process memory were modified.'],
                                  'binaries': results}, indent=2), encoding='utf8')
    for result in results:
        print(Path(result['file']).name, 'SHA256', result['sha256'])
        print('Matched literals:', sum(len(v) for v in result['evidence'].values()),
              'direct references:', len(result['direct_rip_references']),
              'linked libraries:', len(result['imports']), 'exports recovered:', len(result['exports']))
        for item in result['evidence']['runtime_checks']:
            print('Runtime check', item['file_offset'], item.get('literal',item['term']))
    print('Report:', str(output))
