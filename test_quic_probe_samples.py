import unittest
import json
from pathlib import Path
import tempfile
from probe_quic_secrets import application_samples
from probe_quic_secrets import probe


class ProbeSampleTests(unittest.TestCase):
    def test_wrong_player_capture_is_rejected_before_process_access(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'quic-session.json').write_text(json.dumps({'client_random':'00'*32}))
            (root/'packets.hex').write_text('')
            (root/'metadata.jsonl').write_text(json.dumps({'player_pid':123})+'\n')
            with self.assertRaisesRegex(ValueError,'does not match'):
                probe(456,capture_dir=root)

    def test_direct_quic_synthetic_wrappers_are_valid_game_samples(self):
        body = b'\x40' + b'\x12' * 24
        rows = [(b'\x01\x00\x00\x04' + body).hex()] * 2
        metadata = [{'peer': ['127.0.0.1', 1234], 'from_client': direction,
                     'synthetic_wrapper': True} for direction in (True, False)]
        self.assertEqual(application_samples(rows, metadata), {True: body, False: body})

    def test_different_peers_do_not_supply_missing_direction(self):
        body = b'\x40' + b'\x12' * 24
        rows = [(b'\x01\x00\x00\x04' + body).hex()] * 3
        metadata = [{'peer': ['127.0.0.1', port], 'from_client': direction}
                    for port, direction in ((1234, True), (1234, True), (5678, False))]
        with self.assertRaisesRegex(ValueError, 'both directions'):
            application_samples(rows, metadata)
