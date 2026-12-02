import json
from pathlib import Path
import tempfile
import unittest

from game_skin_relay import vint
from replication_layout import inspect_layout


class ReplicationLayoutTests(unittest.TestCase):
    def write_stream(self, root, packets):
        directory = root / 'payloads'
        directory.mkdir()
        (directory / 'server-stream-15-part-0-offset-0.bin').write_bytes(
            b'\0' * 7 + b''.join(vint(len(p)) + p for p in packets))

    def test_unknown_active_layout_is_not_an_empty_waiting_session(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_stream(root, [b'\x97schema'] + [b'\xea\xe7\x01'] * 100)
            result = inspect_layout(root)
            self.assertTrue(result['unknown_layout_observed'])
            self.assertEqual(result['known_c3_envelopes'], 0)
            self.assertFalse(result['packets_sent'])

    def test_c3_in_body_or_outgoing_datagram_is_not_a_server_envelope(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_stream(root, [b'\x97schema'] + [b'\xea\xc3'] * 100)
            path = root / 'payloads/datagrams.jsonl'
            path.write_text(json.dumps({'direction': 'client', 'data_hex': '050000c3'}) + '\n')
            self.assertTrue(inspect_layout(root)['unknown_layout_observed'])
            path.write_text(json.dumps({'direction': 'server', 'data_hex': '050000c3'}) + '\n')
            result = inspect_layout(root)
            self.assertFalse(result['unknown_layout_observed'])
            self.assertEqual(result['known_c3_envelopes'], 1)

    def test_truncated_stream_is_reported_without_scanning_for_embedded_tags(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_stream(root, [])
            path = next((root / 'payloads').glob('*.bin'))
            path.write_bytes(b'\0' * 7 + vint(10) + b'\xc3')
            result = inspect_layout(root)
            self.assertFalse(result['server_streams'][0]['framing_complete'])
            self.assertEqual(result['known_c3_envelopes'], 0)
