"""Offline framing inventory; unknown tags never become mutation instructions."""
from collections import Counter
import json
from pathlib import Path

from aioquic.buffer import Buffer


def inspect_layout(capture):
    capture = Path(capture)
    tags, datagram_shapes = Counter(), Counter()
    streams = []
    for path in sorted((capture / 'payloads').glob('server-*.bin')):
        data = path.read_bytes()
        reader = Buffer(data=data)
        # This is the observed seven-byte application stream preamble, not a
        # heuristic resynchronization search through payload bytes.
        reader.seek(min(7, len(data)))
        local = Counter()
        complete = True
        while not reader.eof():
            try:
                packet = reader.pull_bytes(reader.pull_uint_var())
            except (ValueError, IndexError):
                complete = False
                break
            if packet:
                local[f'{packet[0]:02x}'] += 1
        tags.update(local)
        streams.append({'file': path.name, 'bytes': len(data),
                        'packet_tags': dict(local), 'framing_complete': complete})
    datagrams = capture / 'payloads/datagrams.jsonl'
    malformed = 0
    if datagrams.is_file():
        with datagrams.open() as source:
            for line in source:
                row = json.loads(line)
                if row.get('direction') != 'server':
                    continue
                reader = Buffer(data=bytes.fromhex(row['data_hex']))
                try:
                    flow = reader.pull_uint_var()
                    reader.pull_uint_var()  # sequence, not exported
                    flags = reader.pull_uint8()
                    tag = reader.pull_uint8()
                except (ValueError, IndexError):
                    malformed += 1
                    continue
                datagram_shapes[f'{flow}:{flags}:{tag:02x}'] += 1
    recognized = tags['c3'] + sum(count for shape, count in datagram_shapes.items()
                                  if shape.endswith(':0:c3'))
    return {'scope': 'offline_framing_inventory', 'server_streams': streams,
            'stream_packet_tags': dict(tags), 'server_datagram_shapes': dict(datagram_shapes),
            'malformed_datagram_envelopes': malformed,
            'known_c3_envelopes': recognized, 'schema_packet_observed': bool(tags['97']),
            'unknown_layout_observed': bool(tags['97'] and sum(tags.values()) >= 100 and not recognized),
            'live_wire_mapping_verified': False, 'packets_sent': False}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    args = parser.parse_args()
    result = inspect_layout(args.capture)
    (args.capture / 'replication-layout-report.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
