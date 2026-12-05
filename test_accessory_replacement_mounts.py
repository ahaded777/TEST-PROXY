"""Accessories must bind to sockets introduced by replacement body meshes."""
import struct
import unittest
from unittest.mock import patch
import numpy as np

import build_game_skin_plan as builder
from decode_game_instances import DecoderState, candidate
from test_0749_replication_and_relay import synthetic_schema


IDENTITY = {'position': [0, 0, 0], 'rotation': [1, 0, 0, 0, 1, 0, 0, 0, 1]}


class AccessoryReplacementMountTests(unittest.TestCase):
    def append(self, sockets, attachment_name='FaceCenterAttachment', existing=False):
        schema = synthetic_schema()
        own = [
            {'reference': 'p:0x00000001', 'instance_id': 1, 'class': 'Model', 'name': "'Player'", 'properties': []},
            {'reference': 'p:0x00000002', 'instance_id': 2, 'class': 'Part', 'parent': 'p:0x00000001',
             'name': "'Head'", 'properties': []},
        ]
        if existing:
            own.append({'reference': 'p:0x00000003', 'instance_id': 3, 'class': 'Attachment',
                        'parent': 'p:0x00000002', 'name': repr(attachment_name), 'properties': []})
        models = [
            # Metadata and other parts can precede the actual Handle socket.
            {'id': 8, 'class': 'Attachment', 'parent': 99, 'properties': {'Name': 'Unrelated', 'CFrame': IDENTITY}},
            {'id': 9, 'class': 'SpecialMesh', 'parent': 99, 'properties': {}},
            {'id': 0, 'class': 'Accessory', 'properties': {'Name': 'Blindfold'}},
            {'id': 1, 'class': 'Part', 'parent': 0, 'properties': {'Name': 'Handle', 'size': [1, 1, 1]}},
            {'id': 2, 'class': 'Attachment', 'parent': 1, 'properties': {'Name': attachment_name, 'CFrame': IDENTITY}},
        ]
        payload = builder.RecordPayload(b'\xea')
        asset = {'id': 5001, 'assetType': {'id': 42}}
        with patch.object(builder, 'read_model', return_value=models):
            _, added = builder._append_physical_accessories(
                schema, own, 'p:0x00000001', 1, {}, [asset], sockets,
                {1, 2, 3}, 100, 0xe1, 'ea', payload)
        records = [candidate(record, 0, DecoderState(schema=schema), protocol='ea') for record in payload.records]
        return added, records

    def test_replacement_head_socket_binds_even_when_original_head_lacks_attachment(self):
        socket = {**IDENTITY, 'position': [0, 0.25, -0.5]}
        added, records = self.append({'Head': {'FaceCenterAttachment': socket}})
        self.assertEqual(added[0]['mount_reference'], 'p:0x00000002')
        self.assertEqual([r['class'] for r in records], ['Accessory', 'Part', 'Attachment', 'Weld'])
        weld = {p['name']: p for p in records[-1]['properties']}
        self.assertEqual(weld['Part1']['value'].split()[0], 'p:0x00000002')
        self.assertEqual(struct.unpack('<3f', bytes.fromhex(weld['C1']['encoded_hex'])[:12]), (0, 0.25, -0.5))

    def test_existing_socket_uses_replacement_frame(self):
        socket = {**IDENTITY, 'position': [0, 0.5, 0]}
        _, records = self.append({'Head': {'FaceCenterAttachment': socket}}, existing=True)
        weld = {p['name']: p for p in records[-1]['properties']}
        self.assertEqual(bytes.fromhex(weld['C1']['encoded_hex']), builder.cframe(socket))

    def test_existing_attachment_without_body_replacement_still_binds(self):
        added, records = self.append({}, existing=True)
        self.assertEqual(added[0]['attachment'], 'FaceCenterAttachment')
        self.assertEqual(records[-1]['class'], 'Weld')

    def test_missing_socket_does_not_bind_to_unrelated_body_part(self):
        with self.assertRaisesRegex(ValueError, 'Character attachment missing'):
            self.append({'Torso': {'FaceCenterAttachment': IDENTITY}})


class SlimPrimaryMountTests(unittest.TestCase):
    def fixture(self):
        rotation = [0, 0, 1, 0, 1, 0, -1, 0, 0]
        own = [{'reference': 'p:0x00000001', 'properties': [{'name': 'PrimaryPart', 'value': 'p:0x00000002'}]}]
        parts = [
            {'reference': 'p:0x00000011', 'class': 'Part', 'parent': 'p:0x00000010', 'name': "'HumanoidRootPart'",
             'properties': [{'name': 'CFrame', 'value': {'position': [10, 0, 20], 'rotation': rotation}}]},
            {'reference': 'p:0x00000012', 'class': 'MeshPart', 'parent': 'p:0x00000010', 'name': "'Head'",
             'properties': [{'name': 'CFrame', 'value': {'position': [10, 2, 20], 'rotation': rotation}}]},
            {'reference': 'p:0x00000013', 'class': 'Attachment', 'parent': 'p:0x00000012', 'name': "'FaceCenterAttachment'",
             'properties': [{'name': 'CFrame', 'value': {**IDENTITY, 'position': [0, 0, -0.5]}}]},
        ]
        return own, parts

    def test_socket_is_relative_to_captured_primary_part_not_template_world(self):
        own, parts = self.fixture()
        mounts = builder._slim_primary_mounts(own, 'p:0x00000001', parts, 'p:0x00000010')
        mount = mounts['FaceCenterAttachment']
        self.assertEqual(mount['part']['reference'], 'p:0x00000002')
        self.assertEqual(mount['part']['instance_id'], 2)
        np.testing.assert_allclose(mount['frame']['position'], [0, 2, -0.5])
        np.testing.assert_allclose(mount['frame']['rotation'], IDENTITY['rotation'])

    def test_missing_primary_part_never_guesses_a_reference(self):
        own, parts = self.fixture()
        for value in (None, 'null', 'p:0x00000000', 'p:0xinvalid'):
            with self.subTest(value=value):
                own[0]['properties'][0]['value'] = value
                self.assertEqual(builder._slim_primary_mounts(own, 'p:0x00000001', parts, 'p:0x00000010'), {})

    def test_flipped_hidden_template_root_does_not_put_hat_below_live_character(self):
        own, parts = self.fixture()
        parts[0]['properties'][0]['value'] = {'position': [0, 0, 0], 'rotation': [1, 0, 0, 0, -1, 0, 0, 0, -1]}
        parts[1]['properties'][0]['value'] = {**IDENTITY, 'position': [0, 2, 0]}
        parts.append({'reference': 'p:0x00000015', 'class': 'MeshPart', 'parent': 'p:0x00000010',
                      'name': "'LowerTorso'", 'properties': [{'name': 'CFrame', 'value': IDENTITY}]})
        mounts = builder._slim_primary_mounts(own, 'p:0x00000001', parts, 'p:0x00000010')
        np.testing.assert_allclose(mounts['FaceCenterAttachment']['frame']['position'], [0, 2, -0.5])

    def test_missing_template_root_has_no_fallback(self):
        own, parts = self.fixture()
        self.assertEqual(builder._slim_primary_mounts(own, 'p:0x00000001', parts[1:], 'p:0x00000010'), {})

    def test_socket_on_another_model_is_not_a_fallback(self):
        own, parts = self.fixture()
        parts[1]['parent'] = 'p:0x00000099'
        self.assertEqual(builder._slim_primary_mounts(own, 'p:0x00000001', parts, 'p:0x00000010'), {})

    def test_ambiguous_socket_is_rejected(self):
        own, parts = self.fixture()
        parts.append({**parts[-1], 'reference': 'p:0x00000014'})
        with self.assertRaisesRegex(ValueError, 'Ambiguous companion accessory socket'):
            builder._slim_primary_mounts(own, 'p:0x00000001', parts, 'p:0x00000010')


if __name__ == '__main__':
    unittest.main()
