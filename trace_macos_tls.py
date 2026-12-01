"""Read-only ARM64 TLS landmark references and function boundaries.

Addresses are unslid file addresses. This does not attach to Player, recover
session secrets, modify executables, or establish runtime reachability.
"""
import argparse
import bisect
import json
from pathlib import Path
import struct

import numpy as np
from macho_static import inspect
from roblox_runtime import find_player

LANDMARKS=['SSLKEYLOGFILE','[DFLog::RbxTransportTls] SSL_CTX_new client: {}',
    '[DFLog::RbxTransportTls] ngtcp2_crypto_ossl_configure_client_session failed',
    'RbxTransportCacheTlsKeyingMaterial','SSL_CTX_new_ex','CLIENT_TRAFFIC_SECRET_0','SERVER_TRAFFIC_SECRET_0']


def function_starts(encoded,base):
    starts=[];value=shift=0;address=base
    for byte in encoded:
        if shift>=64 or shift==63 and byte&0x7e:raise ValueError('Function delta overflows uint64')
        value|=(byte&127)<<shift
        if byte&128:shift+=7;continue
        if not value:
            if shift:raise ValueError('Noncanonical zero function delta')
            return starts
        address+=value
        if address>0xffffffffffffffff:raise ValueError('Function address overflow')
        starts.append(address);value=shift=0
    if encoded:raise ValueError('Unterminated function-start table')
    return starts


def signed(value,bits):return value-(1<<bits) if value&(1<<(bits-1)) else value


def address_references(code,base,targets):
    """ADRP plus adjacent ADD/LDR, with intervening NOPs permitted only."""
    words=np.frombuffer(code[:len(code)//4*4],dtype='<u4')
    targets=set(targets);pages={target&~4095 for target in targets}
    refs=[]
    indices=np.flatnonzero((words&0x9f000000)==0x90000000)
    for index in indices:
        word=int(words[index]);pc=base+int(index)*4
        page=(pc&~4095)+(signed(((word>>5)&0x7ffff)<<2|((word>>29)&3),21)<<12)
        if page not in pages:continue
        register=word&31
        # Register 31 is SP in ADD addressing, rather than ADRP's XZR.
        if register==31:continue
        for gap in range(1,5):
            if index+gap>=len(words):break
            following=int(words[index+gap])
            if following==0xd503201f:continue
            target=None;mode=None
            if (following>>5)&31==register:
                if following&0xff000000==0x91000000:
                    target=page+(((following>>10)&4095)<<(12 if following&(1<<22) else 0));mode='address'
                elif following&0xffc00000==0xf9400000:
                    target=page+((following>>10)&4095)*8;mode='pointer_load'
            if target in targets:refs.append({'address':pc,'use_address':pc+gap*4,'target':target,'mode':mode})
            break
    return refs


def direct_branches(code,base,targets):
    words=np.frombuffer(code[:len(code)//4*4],dtype='<u4')
    indices=np.flatnonzero((words&0x7c000000)==0x14000000)
    targets=set(targets);result=[]
    for index in indices:
        word=int(words[index]);address=base+int(index)*4
        target=address+(signed(word&0x3ffffff,26)<<2)
        if target in targets:result.append({'address':address,'target':target,'link':bool(word&0x80000000)})
    return result


def bounded_address_references(code,base,targets,window=32):
    """Track address registers after relevant ADRPs within one linear path.

    Calls invalidate caller-saved registers. Control-flow joins are not guessed;
    conditional/unconditional branches and returns end the scan. This recovers
    interleaved address construction without treating overwritten registers as
    string references. It does not resolve loaded pointers or indirect calls.
    """
    import capstone
    from capstone import arm64 as arm
    if type(window)!=int or not 1<=window<=128:raise ValueError('Invalid reference window')
    words=np.frombuffer(code[:len(code)//4*4],dtype='<u4')
    targets=set(targets);pages={target&~4095 for target in targets};result=[]
    md=capstone.Cs(capstone.CS_ARCH_ARM64,capstone.CS_MODE_ARM);md.detail=True
    def register(identifier):
        name=md.reg_name(identifier)
        if name in ('fp','lr'):return {'fp':'x29','lr':'x30'}[name]
        return 'x'+name[1:] if name.startswith('w') and name[1:].isdigit() else name
    for index in np.flatnonzero((words&0x9f000000)==0x90000000):
        word=int(words[index]);pc=base+int(index)*4
        page=(pc&~4095)+(signed(((word>>5)&0x7ffff)<<2|((word>>29)&3),21)<<12)
        if page not in pages or word&31==31:continue
        values={};position=int(index)*4
        for instruction in md.disasm(code[position:position+window*4],pc):
            operands=instruction.operands;computed={};reference=None
            if instruction.mnemonic=='adrp' and len(operands)==2:
                computed[register(operands[0].reg)]=operands[1].imm
            elif instruction.mnemonic=='add' and len(operands)==3 and operands[2].type==arm.ARM64_OP_IMM:
                full_width=all(md.reg_name(op.reg).startswith('x') for op in operands[:2])
                source=values.get(register(operands[1].reg)) if full_width else None
                if source is not None:
                    shift=operands[2].shift
                    if shift.type not in (0,arm.ARM64_SFT_LSL):break
                    target=source+(operands[2].imm<<shift.value)
                    destination=register(operands[0].reg)
                    if destination.startswith('x') and destination[1:].isdigit():
                        computed[destination]=target
                        if target in targets:reference=(target,'address')
            elif instruction.mnemonic=='mov' and len(operands)==2 and operands[1].type==arm.ARM64_OP_REG:
                source=values.get(register(operands[1].reg));destination=register(operands[0].reg)
                if source is not None and all(md.reg_name(op.reg).startswith('x') for op in operands):
                    computed[destination]=source
            elif instruction.mnemonic=='ldr' and len(operands)==2 and operands[1].type==arm.ARM64_OP_MEM:
                memory=operands[1].mem;source=values.get(register(memory.base))
                if source is not None and not memory.index:
                    target=source+memory.disp
                    if target in targets:reference=(target,'pointer_load')
            if reference:
                result.append({'address':pc,'use_address':instruction.address,'target':reference[0],
                    'mode':reference[1],'scan':'bounded_register_flow'})
            # regs_access includes aliases such as W0; writing W0 destroys X0.
            for written in instruction.regs_access()[1]:values.pop(register(written),None)
            if instruction.mnemonic in ('bl','blr','blraa','blrab'):
                for number in range(19):values.pop(f'x{number}',None)
            elif instruction.group(capstone.CS_GRP_JUMP) or instruction.group(capstone.CS_GRP_RET):break
            values.update(computed)
            if not values:break
    return result


def trace(path,output,function_addresses=()):
    import capstone
    path=Path(path);raw=path.read_bytes();meta=inspect(path,{'tls':LANDMARKS})
    architecture=next((a for a in meta['architectures'] if a['architecture']=='arm64'),None)
    if architecture is None:raise ValueError('ARM64 Mach-O required')
    text=next(s for s in architecture['sections'] if s['name']=='__text')
    origin=architecture['file_offset']+text['file_offset']
    code=raw[origin:origin+text['size']];base=text['address']
    table=architecture.get('function_start_data')
    if not table:raise ValueError('Mach-O function boundaries unavailable')
    text_base=next(s['address'] for s in architecture['segments'] if s['name']=='__TEXT')
    starts=function_starts(raw[table['file_offset']:table['file_offset']+table['size']],text_base)
    starts=[a for a in starts if base<=a<base+len(code)]+[base+len(code)]
    def bounds(address):
        index=bisect.bisect_right(starts,address)-1
        if index<0:return None
        return starts[index],starts[index+1]
    targets={int(e['address'],16):e['term'] for e in meta['evidence']['tls']
             if e['architecture']=='arm64' and e['address'] is not None}
    pointer_slots={}
    for address in targets:
        needle=struct.pack('<Q',address);position=0
        while (position:=raw.find(needle,position))>=0:
            section=next((s for s in architecture['sections'] if not s['zero_fill'] and
                architecture['file_offset']+s['file_offset']<=position<architecture['file_offset']+s['file_offset']+s['size']),None)
            if section and section['name']!='__text':
                slot=section['address']+position-architecture['file_offset']-section['file_offset']
                pointer_slots[slot]=address
            position+=8
    references=address_references(code,base,set(targets)|set(pointer_slots))
    seen={(r['use_address'],r['target'],r['mode']) for r in references}
    for reference in bounded_address_references(code,base,set(targets)|set(pointer_slots)):
        key=(reference['use_address'],reference['target'],reference['mode'])
        if key not in seen:references.append(reference);seen.add(key)
    functions={};md=capstone.Cs(capstone.CS_ARCH_ARM64,capstone.CS_MODE_ARM)
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    for reference in references:
        target=reference['target'];reference['term']=targets.get(target,targets.get(pointer_slots.get(target)))
        boundary=bounds(reference['address'])
        if boundary:reference['function_start']=boundary[0]
    requested=[r['address'] for r in references]+list(function_addresses)
    for address in requested:
        if not base<=address<base+len(code):raise ValueError('Requested function is outside __text')
        boundary=bounds(address)
        if boundary is None:continue
        start,end=boundary
        if start in functions:continue
        instructions=list(md.disasm(code[start-base:end-base],start))
        calls=[{'address':i.address,'target':int(i.op_str[1:],16),'kind':i.mnemonic}
               for i in instructions if i.mnemonic in ('bl','b') and i.op_str.startswith('#0x')]
        filename=f'tls-function-{start:x}.asm'
        (output/filename).write_text('\n'.join(f'{i.address:#x}: {i.mnemonic} {i.op_str}' for i in instructions)+'\n')
        functions[start]={'start':start,'end':end,'bytes':end-start,'disassembly':filename,
                          'direct_branches':calls}
    callers=direct_branches(code,base,functions)
    report={'binary':str(path),'sha256':meta['sha256'],'architecture':'arm64',
        'function_boundaries_decoded':len(starts)-1,'references':references,
        'data_pointer_slots':{hex(k):targets[v] for k,v in pointer_slots.items()},
        'functions':list(functions.values()),'direct_callers':callers,
        'runtime_memory_read':False,'binary_modified':False,
        'limitations':['References identify static candidates, not runtime execution.',
          'ADRP address construction uses adjacent instructions and a bounded 32-instruction register scan; other references may exist.',
          'Indirect calls and authenticated pointers are not resolved; recovered names are literal landmarks only.']}
    (output/'macos-tls-call-paths.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary',type=Path)
    parser.add_argument('--output',type=Path,default=Path('diagnostics/reverse-engineering/macos-tls-paths'))
    parser.add_argument('--function',type=lambda v:int(v,0),action='append',default=[],help='Additional unslid static function address')
    args=parser.parse_args();result=trace(args.binary or find_player(),args.output,args.function)
    print(json.dumps({'functions':len(result['functions']),'references':len(result['references']),
                      'direct_callers':len(result['direct_callers']),'binary_modified':False}))
