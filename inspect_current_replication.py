"""Read-only candidate investigation. Never emits a relay plan or changes packets."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from aioquic.buffer import Buffer
from decode_game_instances import DecoderState, candidate, UnverifiedRecordBoundary


def inspect(capture, creation_tag):
    capture = Path(capture)
    transport = json.loads((capture / 'quic-report.json').read_text())
    if (transport.get('application_protocol_kind') != 'roblox_rtcio'
            or not transport.get('authenticated_application_packets')):
        raise ValueError('Authenticated game replication is required; HTTP/3 is not eligible')
    state = DecoderState()
    if not state.load_schema(capture / 'network-schema.json'):
        raise ValueError('Current capture schema is missing')
    for cls in state.schema.instances:
        for prop in cls.properties:
            prop.enum_id = ((prop.enum_id & 255) << 8) | (prop.enum_id >> 8)
    failures, classes, boundaries = Counter(), Counter(), Counter()
    records = []
    hits = 0
    inspected_bytes = 0
    pattern = re.compile(re.escape(bytes([creation_tag, 1])))
    for path in sorted((capture / 'payloads').glob('server-*.bin')):
        inspected_bytes += path.stat().st_size
        if inspected_bytes > 64 * 1024 * 1024:
            raise ValueError('Offline stream inspection exceeds the 64 MiB bound')
        reader = Buffer(data=path.read_bytes())
        reader.seek(min(7, reader.capacity))
        while not reader.eof():
            try:
                packet = reader.pull_bytes(reader.pull_uint_var())
            except (ValueError, IndexError):
                failures['incomplete_stream_frame'] += 1
                break
            for match in pattern.finditer(packet):
                hits += 1
                if hits > 100000:
                    raise ValueError('Offline marker inspection exceeds the candidate bound')
                trace = []
                # A speculative record must never seed the next candidate's
                # cache. Only the captured schema is shared between trials.
                trial = DecoderState(schema=state.schema)
                try:
                    record = candidate(packet, match.start(), trial, trace=trace)
                    boundary_verified = True
                except UnverifiedRecordBoundary as error:
                    record = error.record
                    boundaries[f'{error.next_tag:02x}'] += 1
                    boundary_verified = False
                except (ValueError, EOFError, IndexError) as error:
                    # Export field identities and byte counts, never values,
                    # account identifiers, script source or raw packet bytes.
                    field = trace[-1]['name'] if trace else 'record_header'
                    failures[f'{type(error).__name__}:after:{field}'] += 1
                    continue
                classes[record['class']] += 1
                records.append({'class': record['class'], 'reference': record['reference'],
                                'parent': record['parent'], 'properties': len(record['properties']),
                                'boundary_verified_by_legacy_reader': boundary_verified})
    return {'execution_scope': 'offline_current_layout_inspection',
            'creation_tag_hypothesis': f'{creation_tag:02x}', 'marker_matches': hits,
            'candidate_classes': dict(classes), 'unverified_boundary_tags': dict(boundaries),
            'failures_by_last_field': dict(failures), 'candidates': records,
            'current_wire_mapping_verified': False, 'own_character_verified': False,
            'all_candidates_unverified': True,
            'relay_plan_written': False, 'packets_sent': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    parser.add_argument('--creation-tag', type=lambda value: int(value, 16), required=True)
    args = parser.parse_args()
    if not 0 <= args.creation_tag <= 255:
        parser.error('Creation tag must fit in a byte')
    report = inspect(args.capture, args.creation_tag)
    (args.capture / 'current-layout-inspection.json').write_text(json.dumps(report, indent=2))
    print(json.dumps({key: value for key, value in report.items() if key != 'candidates'}, indent=2))
