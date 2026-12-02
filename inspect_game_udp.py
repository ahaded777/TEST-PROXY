"""Check local game captures against the pinned research decoder without exposing payloads."""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent

from xmodz_paths import diagnostics_root, project_root

def _data_root():
    return diagnostics_root() if ROOT.resolve() == project_root() else ROOT / 'diagnostics'
from decoder_sources import activate_decoder
activate_decoder('legacy_decoder')
from rbxraknet.framing import parse


def inspect(path):
    directions, epochs, failures = Counter(), set(), 0
    with path.open(encoding='ascii') as source:
        for line in source:
            try:
                packet = parse(bytes.fromhex(line.strip()))
                directions[f'0x{packet.direction:02x}'] += 1
                epochs.add(packet.epoch_tag)
            except ValueError:
                failures += 1
    return {'parsed_packets': sum(directions.values()), 'parse_failures': failures,
            'directions': dict(directions), 'distinct_epoch_tags': len(epochs),
            'authenticated_decryption_verified': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', nargs='?', type=Path)
    args = parser.parse_args()
    captures = sorted((_data_root()/'game-udp').glob('*/packets.hex'))
    path = args.capture or (captures[-1] if captures else None)
    if path is None:
        print('No matching game datagrams captured yet. Join an experience with the capture relay running.')
        sys.exit(2)
    result = inspect(path)
    (path.parent / 'framing-report.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
