"""Extract authenticated QUIC STREAM and DATAGRAM bytes from local decoded captures."""
import json
from collections import Counter, defaultdict
from pathlib import Path
from aioquic.buffer import Buffer
from aioquic.quic.packet import pull_ack_frame

ROOT=Path(__file__).resolve().parent



from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
def extract(capture_dir=None):
    source=Path(capture_dir)/'quic-decrypted.jsonl' if capture_dir else sorted((_data_root()/'game-udp').glob('*/quic-decrypted.jsonl'))[-1]
    output_dir=source.parent/'payloads'
    output_dir.mkdir(exist_ok=True)
    streams=defaultdict(list)
    frame_types=Counter()
    directions=Counter()
    errors=datagrams=payload_bytes=0
    with (output_dir/'datagrams.jsonl').open('w') as output:
        for line in source.read_text().splitlines():
            row=json.loads(line)
            direction='client' if row['from_client'] else 'server'
            directions[direction]+=1
            buf=Buffer(data=bytes.fromhex(row['plaintext_hex']))
            try:
                while not buf.eof():
                    kind=buf.pull_uint_var()
                    frame_types[hex(kind)]+=1
                    if kind in (0,1,0x1e): continue
                    if kind in (2,3):
                        pull_ack_frame(buf)
                        if kind==3:
                            for _ in range(3): buf.pull_uint_var()
                    elif kind in (4,):
                        for _ in range(3): buf.pull_uint_var()
                    elif kind in (5,0x11,0x15):
                        for _ in range(2): buf.pull_uint_var()
                    elif kind==6:
                        buf.pull_uint_var()
                        buf.pull_bytes(buf.pull_uint_var())
                    elif kind==7:
                        buf.pull_bytes(buf.pull_uint_var())
                    elif 8<=kind<=15:
                        stream_id=buf.pull_uint_var()
                        offset=buf.pull_uint_var() if kind&4 else 0
                        length=buf.pull_uint_var() if kind&2 else buf.capacity-buf.tell()
                        data=buf.pull_bytes(length)
                        streams[(direction,stream_id)].append((offset,data))
                        payload_bytes+=len(data)
                    elif kind in (0x10,0x12,0x13,0x14,0x16,0x17,0x19):
                        buf.pull_uint_var()
                    elif kind==0x18:
                        buf.pull_uint_var(); buf.pull_uint_var()
                        buf.pull_bytes(buf.pull_uint8()+16)
                    elif kind in (0x1a,0x1b):
                        buf.pull_bytes(8)
                    elif kind in (0x1c,0x1d):
                        buf.pull_uint_var()
                        if kind==0x1c: buf.pull_uint_var()
                        buf.pull_bytes(buf.pull_uint_var())
                    elif kind in (0x30,0x31):
                        length=buf.pull_uint_var() if kind==0x31 else buf.capacity-buf.tell()
                        data=buf.pull_bytes(length)
                        output.write(json.dumps({'capture_index':row['index'],'direction':direction,
                                                 'data_hex':data.hex()})+'\n')
                        datagrams+=1
                        payload_bytes+=len(data)
                    else:
                        raise ValueError(f'Unsupported frame {kind:#x}')
            except (ValueError,IndexError):
                errors+=1
    files=[]
    conflicts=0
    for (direction,stream_id),fragments in streams.items():
        begin=None
        data=bytearray()
        part=0
        def save():
            filename=f'{direction}-stream-{stream_id}-part-{part}-offset-{begin}.bin'
            (output_dir/filename).write_bytes(data)
            files.append({'file':filename,'direction':direction,'stream_id':stream_id,
                          'offset':begin,'bytes':len(data)})
        for offset,fragment in sorted(fragments):
            if begin is None:
                begin=offset
            if offset>begin+len(data):
                save(); part+=1; begin=offset; data=bytearray()
            overlap=max(0,begin+len(data)-offset)
            compared=min(overlap,len(fragment))
            if compared and data[offset-begin:offset-begin+compared]!=fragment[:compared]:
                conflicts+=1
            if overlap<len(fragment): data.extend(fragment[overlap:])
        if begin is not None: save()
    report={'authenticated_packet_directions':dict(directions),'frame_counts':dict(frame_types),
            'unsupported_or_malformed_packets':errors,'datagrams':datagrams,
            'stream_count':len(streams),'stream_parts':files,'overlap_conflicts':conflicts,
            'payload_bytes_with_retransmissions':payload_bytes}
    (output_dir/'manifest.json').write_text(json.dumps(report,indent=2))
    return report


if __name__=='__main__':
    result=extract()
    print(json.dumps({k:v for k,v in result.items() if k!='stream_parts'},indent=2))
    print('Stream files:',len(result['stream_parts']))
