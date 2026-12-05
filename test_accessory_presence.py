"""Description-only accessories must not suppress physical accessory creation."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import build_game_skin_plan as builder
import decode_game_instances as decoder
from test_0749_replication_and_relay import build_synthetic_0749_capture, layered_accessory_xml


ROOT_REF = 'p:0x00000064'
ACC_REF = 'p:0x0000006e'


def accessory(parent=ROOT_REF, source=None):
    return {'reference': ACC_REF, 'class': 'Accessory', 'parent': parent,
            'properties': [] if source is None else [{'name': 'SourceAssetId', 'value': str(source)}]}


def description(instance=None, aid=5002):
    props = [{'name': 'AssetId', 'value': str(aid)}]
    if instance is not None:
        props.append({'name': 'Instance', 'value': instance})
    return {'reference': 'p:0x00000067', 'class': 'AccessoryDescription', 'properties': props}


class AccessoryPresenceTests(unittest.TestCase):
    def test_description_without_instance_is_not_physical_equipment(self):
        self.assertEqual(builder._present_accessory_ids([description()], ROOT_REF), set())

    def test_stale_instance_reference_is_not_physical_equipment(self):
        self.assertEqual(builder._present_accessory_ids([description(ACC_REF)], ROOT_REF), set())

    def test_description_must_link_to_accessory_on_target_character(self):
        rows = [description(ACC_REF), accessory(parent='p:0x00000999')]
        self.assertEqual(builder._present_accessory_ids(rows, ROOT_REF), set())

    def test_linked_description_identifies_existing_accessory(self):
        rows = [description(ACC_REF), accessory()]
        self.assertEqual(builder._present_accessory_ids(rows, ROOT_REF), {5002})

    def test_source_asset_id_preserves_accessory_without_description(self):
        self.assertEqual(builder._present_accessory_ids([accessory(source=5002)], ROOT_REF), {5002})

    def test_invalid_or_default_asset_ids_do_not_count_as_equipment(self):
        for value in (0, -1, 'invalid', None):
            with self.subTest(value=value):
                rows = [accessory(source=value), description(ACC_REF, aid=value)]
                self.assertEqual(builder._present_accessory_ids(rows, ROOT_REF), set())

    def test_build_recreates_selected_accessory_when_only_description_was_replicated(self):
        avatar = {'assets': [{'id': 5002, 'assetType': {'id': 65}}]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture, _, _, _ = build_synthetic_0749_capture(
                root, avatar, models=[(5002, layered_accessory_xml())])
            with patch.object(decoder, 'ROOT', root), patch.object(builder, 'ROOT', root):
                decoder.decode(capture)
                for name in ('own-character-candidates.json', 'instances-candidates.json'):
                    path = capture / name
                    rows = json.loads(path.read_text())
                    desc = next(row for row in rows if row['class'] == 'AccessoryDescription')
                    desc['properties'] = description()['properties']
                    path.write_text(json.dumps(rows))
                result = builder.build(capture, write_output=False)
        self.assertEqual([item['asset_id'] for item in result['added_accessories']], [5002])


if __name__ == '__main__':
    unittest.main()
