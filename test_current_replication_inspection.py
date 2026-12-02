import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from decode_game_instances import DecoderState, candidate, UnverifiedRecordBoundary
from core.state import NetworkSchema, SchemaInstance, SchemaProperty
from game_skin_relay import GameSkinRelay, vint
import game_skin_relay
from inspect_current_replication import inspect


class CurrentInspectionTests(unittest.TestCase):
    def state(self):
        prop = SchemaProperty('Enabled', 9, 'bool', 0, 0, 'Fixture')
        return DecoderState(schema=NetworkSchema(instances=[
            SchemaInstance('Fixture', 0, 65535, properties=[prop])], properties=[prop]))

    def record(self):
        return b'\xe1\x01\x07\0\0\0\0\0\xff\0\x01\xff\0\xe7'

    def test_diagnostic_boundary_keeps_normal_decoder_rejection(self):
        state = self.state()
        with self.assertRaises(UnverifiedRecordBoundary) as context:
            candidate(self.record(), 0, state)
        self.assertEqual(context.exception.record['class'], 'Fixture')
        self.assertEqual(context.exception.next_tag, 0xe7)
        self.assertFalse(state.instances)

    def test_inspection_cannot_be_loaded_as_a_live_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'game-skin-plan.json').write_text(json.dumps({
                'enabled': True, 'execution_scope': 'offline_current_layout_inspection',
                'keys_file': 'must-not-be-opened'}))
            with patch.object(game_skin_relay, '_data_root', return_value=root):
                relay = GameSkinRelay()
                self.assertFalse(relay.load())
                self.assertIsNone(relay.plan)
                self.assertFalse(relay.contexts)
                self.assertEqual(json.loads((root / 'game-skin-status.json').read_text())['phase'],
                                 'offline_inspection_blocked')

    def test_inspector_reports_unknown_boundary_without_exporting_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'quic-report.json').write_text(json.dumps({
                'application_protocol_kind': 'roblox_rtcio', 'authenticated_application_packets': 1}))
            self.state().save_schema(root / 'network-schema.json')
            (root / 'payloads').mkdir()
            packet = b'\xa9' + self.record()
            (root / 'payloads/server-stream-15-part-0-offset-0.bin').write_bytes(
                b'\0' * 7 + vint(len(packet)) + packet)
            report = inspect(root, 0xe1)
            self.assertEqual(report['unverified_boundary_tags'], {'e7': 1})
            self.assertTrue(report['all_candidates_unverified'])
            self.assertFalse(report['relay_plan_written'])
            self.assertNotIn('encoded_hex', json.dumps(report))
            self.assertNotIn('value', report['candidates'][0])

    def test_http3_is_rejected_before_schema_or_payload_access(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'quic-report.json').write_text(json.dumps({
                'application_protocol_kind': 'http3', 'authenticated_application_packets': 100}))
            with self.assertRaisesRegex(ValueError, 'HTTP/3'):
                inspect(root, 0xe1)
