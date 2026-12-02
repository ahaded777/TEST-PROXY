"""Offline character-event candidates; never arms a live appearance plan."""
import argparse
import json
from pathlib import Path
import re

from aioquic.buffer import Buffer
from decode_game_instances import DecoderState, BuildReader
from packets.roblox_types import read_reference
from packets.value_decoder import read_typed_value


def character_event(packet, schema, offset=1):
    if packet[:1] not in (b'\xea',b'\xa9') or not 0<offset<len(packet) or packet[offset]!=0x67:
        raise ValueError('Not the observed current event envelope')
    reader=BuildReader(packet)
    reader.pos=offset+1
    player=read_reference(reader)
    event_id=reader.u16le()
    event=next((event for event in schema.events if event.network_id==event_id),None)
    if (event is None or event.instance_name!='Player'
            or event.name not in ('CharacterAdded','CharacterAppearanceLoaded','CharacterRemoving')
            or len(event.arguments)!=1 or event.arguments[0].type_id!=28):
        raise ValueError('Not a schema-matching Player character event')
    character=read_reference(reader)
    if player.is_null or character.is_null:
        raise ValueError('Character event requires non-null references')
    return {'player_reference':player.format_short(),'character_reference':character.format_short(),
            'event':event.name,'event_end':reader.pos,'record_boundary_verified':False}


def inspect(capture, account_id):
    capture=Path(capture)
    transport=json.loads((capture/'quic-report.json').read_text())
    if (transport.get('application_protocol_kind')!='roblox_rtcio'
            or not transport.get('authenticated_application_packets')):
        raise ValueError('Authenticated game capture required')
    state=DecoderState()
    if not state.load_schema(capture/'network-schema.json'):
        raise ValueError('Captured schema required')
    player_class=next(cls for cls in state.schema.instances if cls.name=='Player')
    appearance_index=next(index for index,prop in enumerate(player_class.properties)
                          if prop.name=='CharacterAppearanceId' and prop.type_id==44)
    pattern=re.compile(b'\xe1\x01....'+re.escape(player_class.network_id.to_bytes(2,'little')),re.S)
    packets=[]
    total=0
    for path in sorted((capture/'payloads').glob('server-*.bin')):
        total+=path.stat().st_size
        if total>64*1024*1024:raise ValueError('Inspection exceeds stream-size bound')
        reader=Buffer(data=path.read_bytes());reader.seek(min(7,reader.capacity))
        while not reader.eof():
            try:packets.append(reader.pull_bytes(reader.pull_uint_var()))
            except (ValueError,IndexError):break
    player_candidates=set()
    for packet in packets:
        for match in pattern.finditer(packet):
            for offset in range(match.end(),min(len(packet)-1,match.end()+160)):
                if packet[offset]!=appearance_index:continue
                reader=BuildReader(packet);reader.pos=offset+1
                try:value=read_typed_value(reader,44,state)
                except (ValueError,EOFError,IndexError):continue
                if value==str(account_id):
                    player_candidates.add('p:0x'+int.from_bytes(packet[match.start()+2:match.start()+6],'little').to_bytes(4,'big').hex().upper())
    events=[]
    for player in player_candidates:
        needle=b'\x67\x01'+int(player.split('0x')[1],16).to_bytes(4,'little')
        for packet in packets:
            for match in re.finditer(re.escape(needle),packet):
                try:event=character_event(packet,state.schema,match.start())
                except (ValueError,EOFError,IndexError):continue
                if event['player_reference']==player:events.append(event)
    model_class=next(cls for cls in state.schema.instances if cls.name=='Model')
    for event in events:
        identifier=int(event['character_reference'].split('0x')[1],16)
        header=b'\xe1\x01'+identifier.to_bytes(4,'little')+model_class.network_id.to_bytes(2,'little')
        event['model_header_corroborated']=any(header in packet for packet in packets)
    roots={event['character_reference'] for event in events
           if event['event']!='CharacterRemoving' and event['model_header_corroborated']}
    return {'execution_scope':'offline_current_layout_inspection',
            'appearance_id_player_candidates':len(player_candidates), 'character_events':events,
            'character_root_candidates':sorted(roots),'own_identity_verified':False,
            'complete_character_graph_verified':False,'packets_sent':False,
            'limitation':'AppearanceId may differ from UserId. Full account identity and graph are not established.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture',type=Path)
    args=parser.parse_args()
    from xmodz_paths import diagnostics_root
    inventory=json.loads((diagnostics_root()/'local-inventory.json').read_text())
    report=inspect(args.capture,inventory['activeUserId'])
    (args.capture/'character-event-candidates.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
