"""Offline schema-guided inspection of candidate replicated instance records.

No live traffic changes. Record boundaries are validated structurally, not
assumed to constitute a complete decoder of every current replication message.
"""
import json
import re
import sys
import struct
import zstandard
from collections import Counter
from pathlib import Path
from aioquic.buffer import Buffer

ROOT=Path(__file__).resolve().parent

from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
from decoder_sources import activate_decoder
activate_decoder('modern_decoder')
from core.state import DecoderState
from core.stream import StreamReader
from packets.roblox_types import read_reference
from packets.value_decoder import read_typed_value, DeferredStringState, resolve_deferred_strings


class BuildReader(StreamReader):
    # The observed build's float properties use little-endian IEEE values.
    def f32be(self):
        return struct.unpack('<f',self.read(4))[0]


def separate_shared_data(packet):
    """Read the observed dedicated C3/16/01 shared-string definition packet."""
    if not packet.startswith(b'\xc3\x16\x01'):return {}
    if packet[11:15]!=b'\x28\xb5\x2f\xfd':return {}
    reader=BuildReader(packet);reader.pos=3
    compressed_size=reader.u32le();plain_size=reader.u32le()
    if not 0<plain_size<=32*1024*1024 or compressed_size>32*1024*1024:
        raise ValueError('Shared-data block exceeds bounds')
    compressed=reader.read(compressed_size)
    if packet[reader.pos:] not in (b'',b'\0'):raise ValueError('Unexpected shared-data packet trailer')
    plain=zstandard.ZstdDecompressor().decompress(compressed,max_output_size=plain_size,allow_extra_data=False)
    if len(plain)!=plain_size:raise ValueError('Shared-data decompressed length mismatch')
    data=BuildReader(plain);result={}
    while data.pos<len(plain):
        digest=data.read(16).hex();kind=data.u8()
        if kind!=0:raise ValueError('Unverified shared-data definition format')
        value=data.read(data.varuint())
        if digest in result and result[digest]!=value:raise ValueError('Conflicting shared-data definitions')
        result[digest]=value
    return result


class UnverifiedRecordBoundary(ValueError):
    """Retain a diagnostic candidate without accepting it as a decoded record."""
    def __init__(self, record, next_tag):
        super().__init__('unsupported record boundary')
        self.record = record
        self.next_tag = next_tag


def candidate(payload,offset,schema_state,*,join=False,allow_unresolved_shared=False,trace=None):
    state=DecoderState(schema=schema_state.schema)
    state.string_cache=list(schema_state.string_cache)
    state.shared_strings=dict(schema_state.shared_strings)
    reader=BuildReader(payload)
    reader.pos=offset if join else offset+1
    reference=read_reference(reader)
    class_id=reader.u16le()
    if class_id>=len(state.schema.instances): raise ValueError('class outside schema')
    cls=state.schema.instances[class_id]
    props=[]
    deferred=DeferredStringState()
    for group in range(1 if join else 2):
        previous=-1
        while True:
            field_start=reader.pos
            index=reader.u8()
            if index==255: break
            if index>=len(cls.properties) or index<=previous:
                raise ValueError(f'property indices must be ordered within class: '
                                 f'{cls.name} index {index} after {previous} at byte {field_start}')
            previous=index
            prop=cls.properties[index]
            begin=reader.pos
            if join and prop.type_id in (1,33):
                value=repr(reader.read(reader.varuint()).decode('utf-8'))
            elif prop.type_id==68:
                value={'opaque_user_fields':[reader.varuint() for _ in range(4)]}
            elif prop.type_id==61:
                kind=reader.u8()
                if kind==0: value={'kind':'none'}
                elif kind==1: value={'kind':'uri','uri':reader.read(reader.varuint()).decode('utf-8')}
                else: raise ValueError(f'unsupported current Content union kind {kind}')
            elif prop.type_id==12:
                # Captured NumberValue scale records use little-endian doubles,
                # just as the current build uses little-endian float values.
                value=f'{struct.unpack("<d",reader.read(8))[0]:.6f}'
            else:
                value=read_typed_value(reader,prop.type_id,state,prop.enum_id,deferred=deferred)
            props.append({'name':prop.name,'type':prop.type_id,'value':value,
                          'group':group,'field_offset':field_start,'value_offset':begin,
                          'value_end':reader.pos,'encoded_hex':payload[begin:reader.pos].hex()})
            if trace is not None:
                trace.append({'name':prop.name,'type':prop.type_id,'group':group,
                              'index':index,'field_offset':field_start,
                              'value_bytes':reader.pos-begin})
    # Streamed join records reference the separate shared-string table; they
    # do not append deferred string definitions to each instance record.
    unresolved=[]
    if not join:
        if (allow_unresolved_shared and deferred.pending_hashes and
                payload[reader.pos:reader.pos+16].hex() not in deferred.pending_hashes):
            # Some creation records reference shared data sent separately. Keep
            # its hash opaque, and still require an exact parent/boundary below.
            unresolved=list(deferred.pending_hashes)
        else:resolve_deferred_strings(reader,state,deferred)
    parent=read_reference(reader)
    if unresolved and parent.peer_id not in (0,1):raise ValueError('Unresolved shared data has invalid parent encoding')
    result={'reference':reference.format_short(),'peer':reference.peer_id,'instance_id':reference.instance_id,
            'class':cls.name,'class_id':class_id,'parent':parent.format_short(),
            'record_start':offset,'record_end':reader.pos,'properties':props}
    if not join and reader.pos<len(payload) and payload[reader.pos] not in (0,0xc2,0x0d,0x4f,0x45,0x99,0x96,0xc1,0x64):
        raise UnverifiedRecordBoundary(result, payload[reader.pos])
    schema_state.string_cache=state.string_cache
    schema_state.shared_strings.update(state.shared_strings)
    schema_state.shared_strings=state.shared_strings
    if join: result['shared_string_hashes']=deferred.pending_hashes
    if unresolved:result['unresolved_shared_string_hashes']=unresolved
    return result


def streamed_candidates(packet,state):
    """Read bounded 0x7e join blocks, including their shared-string trailer.

    These blocks may follow other submessages in a C3 packet. Validate the
    complete compressed block before returning any records from it.
    """
    for match in re.finditer(re.escape(bytes.fromhex('28b52ffd')),packet):
        start=match.start()-13
        if start<1 or packet[start]!=0x7e:continue
        count,compressed_size,plain_size=struct.unpack_from('<III',packet,start+1)
        if not 0<count<=20000 or not 0<plain_size<=32*1024*1024:continue
        end=match.start()+compressed_size
        if end>len(packet):raise ValueError('Incomplete streamed join block')
        plain=zstandard.ZstdDecompressor().decompress(packet[match.start():end],max_output_size=plain_size,allow_extra_data=False)
        if len(plain)!=plain_size:raise ValueError('Streamed join size mismatch')
        scoped=DecoderState(schema=state.schema)
        scoped.string_cache=list(state.string_cache)
        scoped.shared_strings=dict(state.shared_strings)
        records=[];position=0;deferred=DeferredStringState()
        for _ in range(count):
            record=candidate(plain,position,scoped,join=True)
            position=record['record_end']
            for digest in record.pop('shared_string_hashes'):
                deferred.defer(digest,scoped)
            records.append(record)
        trailer=BuildReader(plain);trailer.pos=position
        # Shared strings can also have arrived in earlier 0x16 table messages.
        # Resolve definitions present here; retain other hashes as unresolved
        # references rather than consuming the next instance as a definition.
        referenced={h for record in records for prop in record['properties']
                    if prop['type'] in (46,47) for h in [prop['encoded_hex'][:32]]}
        while trailer.pos<len(plain):
            digest=trailer.read(16).hex();kind=trailer.u8()
            if digest not in referenced:raise ValueError('Unexpected streamed shared-string definition')
            if kind==0:
                scoped.shared_strings[digest]=trailer.read(trailer.varuint()).decode('utf-8',errors='replace')
            elif kind!=1:raise ValueError('Invalid streamed shared-string format')
        state.string_cache=scoped.string_cache
        state.shared_strings=scoped.shared_strings
        yield records


def decode(capture=None):
    capture=Path(capture) if capture else _data_root()/'game-udp/20261127-225613'
    state=DecoderState()
    from replication_layout import inspect_layout
    layout=inspect_layout(capture)
    (capture/'replication-layout-report.json').write_text(json.dumps(layout,indent=2))
    streams=list((capture/'payloads').glob('server-*.bin'))
    if not streams:raise ValueError('Waiting for authenticated server replication streams')
    main_stream=max(streams,key=lambda x:x.stat().st_size)
    data=main_stream.read_bytes()
    if not (capture/'network-schema.json').exists():
        from packets.packet_97_new_schema import decode as decode_schema
        packets=Buffer(data=data); packets.seek(7)
        while not packets.eof():
            try: packet=packets.pull_bytes(packets.pull_uint_var())
            except Exception: break
            if packet[:1]==b'\x97':
                decode_schema(packet[1:],state)
                state.save_schema(capture/'network-schema.json')
                break
    if not state.load_schema(capture/'network-schema.json'):
        raise ValueError('network schema not captured yet')
    for cls in state.schema.instances:
        for prop in cls.properties:
            prop.enum_id=((prop.enum_id&255)<<8)|(prop.enum_id>>8)
    buf=Buffer(data=data)
    buf.seek(7)
    instances={}
    failures=Counter()
    root=None
    player=None
    own_id=json.loads((_data_root()/'local-inventory.json').read_text())['activeUserId']
    own_player_records=[]
    shared_data={}
    while not buf.eof():
        stream_offset=buf.tell()
        try: packet=buf.pull_bytes(buf.pull_uint_var())
        except Exception: break
        if packet[:1]!=b'\xc3': continue
        if packet.startswith(b'\xc3\x16\x01'):
            try:
                definitions=separate_shared_data(packet)
                shared_data.update(definitions)
                state.shared_strings.update({k:v.decode('utf8',errors='replace') for k,v in definitions.items()})
            except (ValueError,EOFError,zstandard.ZstdError) as error:
                failures['shared_data:'+type(error).__name__+':'+str(error)[:60]]+=1
            continue
        try:
            for records in streamed_candidates(packet,state):
                for item in records:
                    item['stream_offset']=stream_offset
                    item['encoding']='streamed_join'
                    props={x['name']:x['value'] for x in item['properties']}
                    item['name']=props.get('Name')
                    instances[item['reference']]=item
        except (ValueError,EOFError,IndexError,zstandard.ZstdError) as error:
            failures['streamed_join:'+type(error).__name__+':'+str(error)[:60]]+=1
        # Candidate creation records in this build have a C2 tag followed by
        # the reference peer byte 01. Do not resynchronize and edit live traffic.
        for match in re.finditer(b'\xc2\x01',packet):
            try:
                item=candidate(packet,match.start(),state)
                item['stream_offset']=stream_offset
                props={x['name']:x['value'] for x in item['properties']}
                item['name']=props.get('Name')
                instances[item['reference']]=item
                if item['class']=='Player' and props.get('UserId')==str(own_id):
                    player=item['reference']
                    own_player_records.append(item)
            except Exception as error:
                failures[type(error).__name__+':'+str(error)[:60]]+=1
    if player:
        reference=instances[player]
        needle=b'\x0d\x01'+reference['instance_id'].to_bytes(4,'little')
        prop=next(x for x in state.schema.properties if x.instance_name=='Player' and x.name=='Character')
        pos=data.find(needle+prop.network_id.to_bytes(2,'little'))
        if pos>=0:
            reader=StreamReader(data)
            reader.pos=pos+len(needle)+2
            version=reader.u8()
            character=read_reference(reader)
            root=character.format_short()
    descendants=set([root]) if root else set()
    for _ in range(20):
        additions={ref for ref,item in instances.items() if item['parent'] in descendants}
        if additions<=descendants: break
        descendants.update(additions)
    own=[item for ref,item in instances.items() if ref in descendants]
    report={'candidate_instances':len(instances),'classes':dict(Counter(x['class'] for x in instances.values())),
            'main_stream_file':main_stream.name,
            'own_player_reference':player,'own_character_reference':root,
            'own_character_candidate_instances':len(own),
            'own_character_classes':dict(Counter(x['class'] for x in own)),
            'candidate_failures':dict(failures.most_common(8)),
            'separate_shared_definitions':len(shared_data),
            'stream_packet_tags':layout['stream_packet_tags'],
            'known_replication_envelopes':layout['known_c3_envelopes'],
            'unknown_layout_observed':layout['unknown_layout_observed'],
            'decode_blocker':'current_replication_layout_unsupported' if layout['unknown_layout_observed'] and not root else None,
            'live_mutation_enabled':False}
    (capture/'instances-candidates.json').write_text(json.dumps(list(instances.values()),indent=2))
    (capture/'own-character-candidates.json').write_text(json.dumps(own,indent=2))
    (capture/'replication-report.json').write_text(json.dumps(report,indent=2))
    marker=capture/'game-session-marker.json'
    if root and marker.exists():
        from atomic_game_plan import publish
        publish(marker,{**json.loads(marker.read_text()),'game_session':True,'replication_verified':True})
    (capture/'shared-data-table.json').write_text(json.dumps({k:v.hex() for k,v in shared_data.items()},indent=2))
    return report


if __name__=='__main__':
    print(json.dumps(decode(sys.argv[1] if len(sys.argv)>1 else None),indent=2))
