import sys
import json
import tempfile
import unittest
from pathlib import Path
from build_game_skin_plan import clothing_template,clothing_records,typed,ref
from decode_game_instances import DecoderState,candidate
import struct


class ClassicClothingPlanTests(unittest.TestCase):
    def test_xml_content_is_read_without_executing_scripts(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'shirt.rbxm'
            path.write_text('<roblox><Item class="Shirt"><Properties><Content name="ShirtTemplate"><url>rbxassetid://123</url></Content></Properties></Item></roblox>')
            self.assertEqual(clothing_template(path,'Shirt','ShirtTemplate'),'rbxassetid://123')
            path.write_text('<!DOCTYPE roblox><roblox/>')
            with self.assertRaises(ValueError):clothing_template(path,'Shirt','ShirtTemplate')

    def test_actual_clothing_creates_round_tripped_instances_without_property_updates(self):
        plan=Path('diagnostics/game-skin-plan.json')
        if not plan.exists():self.skipTest('Captured session fixtures required')
        source=json.loads(plan.read_text()).get('source_capture')
        if not source:self.skipTest('Current startup plan has no captured session fixture')
        capture=Path(source)
        if not (capture/'network-schema.json').exists():self.skipTest('Original captured schema is unavailable on this machine')
        state=DecoderState();state.load_schema(capture/'network-schema.json')
        own=json.loads((capture/'own-character-candidates.json').read_text())
        report=json.loads((capture/'replication-report.json').read_text())
        root=int(report['own_character_reference'].split('0x')[1],16)
        for asset,kind,cls,source,target in ((17347297826,11,'Shirt','ShirtTemplate','ShirtTemplateContent'),
                (6840725361,12,'Pants','PantsTemplate','PantsTemplateContent')):
            path=Path(f'diagnostics/avatar-models/{asset}.rbxm')
            if not path.exists():self.skipTest('Selected clothing fixtures required')
            records=clothing_records(state.schema,own,root,{'assetType':{'id':kind}},path,9999999)
            self.assertEqual(len(records),1)
            self.assertEqual(records[0][0],0xc2)
            decoded=candidate(records[0],0,DecoderState(schema=state.schema))
            self.assertEqual(decoded['class'],cls)
            self.assertEqual(decoded['record_end'],len(records[0]))
            value=next(p['value'] for p in decoded['properties'] if p['name']==target)
            self.assertEqual(value['uri'],clothing_template(path,cls,source))


if __name__=='__main__':unittest.main()
