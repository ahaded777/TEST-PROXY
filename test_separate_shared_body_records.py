import json
import unittest
from pathlib import Path
from aioquic.buffer import Buffer
from decode_game_instances import candidate,DecoderState,separate_shared_data


class SeparateSharedBodyTests(unittest.TestCase):
    def fixture(self):
        capture=Path('diagnostics/game-udp/20261129-143756_df3c96d5')
        if not (capture/'own-character-candidates.json').exists():self.skipTest('Passive body capture required')
        report=json.loads((capture/'replication-report.json').read_text())
        own=json.loads((capture/'own-character-candidates.json').read_text())
        item=next(i for i in own if i['class']=='MeshPart' and any(p['name']=='PhysicalConfigData' for p in i['properties']))
        stream=Buffer(data=(capture/'payloads'/report['main_stream_file']).read_bytes())
        stream.seek(item['stream_offset']);packet=stream.pull_bytes(stream.pull_uint_var())
        state=DecoderState();state.load_schema(capture/'network-schema.json')
        for cls in state.schema.instances:
            for prop in cls.properties:prop.enum_id=((prop.enum_id&255)<<8)|(prop.enum_id>>8)
        shared=json.loads((capture/'shared-data-table.json').read_text())
        return packet,item,state,shared

    def test_actual_body_record_decodes_with_opaque_separate_shared_data(self):
        packet,item,state,shared=self.fixture()
        with self.assertRaises(ValueError):candidate(packet,item['record_start'],state)
        state.shared_strings.update({k:bytes.fromhex(v).decode('utf8',errors='replace') for k,v in shared.items()})
        decoded=candidate(packet,item['record_start'],state)
        self.assertEqual(decoded['reference'],item['reference'])
        self.assertEqual(decoded['parent'],item['parent'])
        self.assertEqual(decoded['class'],'MeshPart')
        self.assertEqual(decoded['record_end'],item['record_end'])
        self.assertNotIn('unresolved_shared_string_hashes',decoded)

    def test_bad_parent_is_rejected_instead_of_accepting_an_arbitrary_boundary(self):
        packet,item,state,shared=self.fixture()
        state.shared_strings.update({k:bytes.fromhex(v).decode('utf8',errors='replace') for k,v in shared.items()})
        damaged=bytearray(packet)
        damaged[item['record_end']]=0xfe
        with self.assertRaises(ValueError):candidate(bytes(damaged),item['record_start'],state)

    def test_shared_table_packet_and_malformed_lengths(self):
        fixture=Path('diagnostics/real-avatar-comparison/shared-data-packet.bin')
        if not fixture.exists():self.skipTest('Private shared-data packet fixture required')
        packet=fixture.read_bytes()
        table=separate_shared_data(packet)
        self.assertEqual(list(table.values()),[b'CSGPHS\0\0\0\0BLOCK'])
        with self.assertRaises(ValueError):separate_shared_data(packet+b'garbage')
        bad=bytearray(packet);bad[7:11]=(33*1024*1024).to_bytes(4,'little')
        with self.assertRaises(ValueError):separate_shared_data(bytes(bad))


if __name__=='__main__':unittest.main()
