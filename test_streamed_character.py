"""Regression checks for character replication in streaming experiences."""
import json
import struct
import unittest
from pathlib import Path
import zstandard
from aioquic.buffer import Buffer
from decode_game_instances import DecoderState,streamed_candidates
from build_game_skin_plan import build

ROOT=Path(__file__).resolve().parent
CAPTURES=['20261128-033828_d9a9cc13','20261128-033912_9a46654b']


class StreamingCharacterTests(unittest.TestCase):
    def test_captured_characters_and_saved_outfit(self):
        for name in CAPTURES:
            with self.subTest(capture=name):
                capture=ROOT/'diagnostics/game-udp'/name
                if not (capture/'network-schema.json').exists():
                    self.skipTest('Private local capture fixture unavailable')
                own=json.loads((capture/'own-character-candidates.json').read_text())
                state=DecoderState();state.load_schema(capture/'network-schema.json')
                source=max((capture/'payloads').glob('server-*.bin'),key=lambda p:p.stat().st_size)
                stream=Buffer(data=source.read_bytes());stream.seek(7)
                streamed={}
                while not stream.eof():
                    packet=stream.pull_bytes(stream.pull_uint_var())
                    if packet[:1]!=b'\xc3':continue
                    try:
                        for records in streamed_candidates(packet,state):
                            streamed.update((r['reference'],r) for r in records)
                    except (ValueError,EOFError,IndexError):
                        # Unrelated GUI blocks can contain unsupported FontFace.
                        continue
                body_ids={x['reference'] for x in own if x['class']=='MeshPart'}
                self.assertGreaterEqual(len(body_ids & streamed.keys()),15)
                self.assertGreaterEqual(sum(x['class']=='MeshPart' for x in own),15)
                attachments=[x for x in own if x['class']=='Attachment']
                self.assertTrue(any(x['name']=="'BodyFrontAttachment'" for x in attachments))
                result=build(capture,{'assets':[{'id':107451463616551,'assetType':{'id':65}}],
                                      'scales':{'head':1}},write_output=False)
                self.assertEqual(len(result['added_accessories']),1)
                self.assertEqual(result['unsupported_selected_assets'],[])

    def test_incomplete_block_is_rejected_before_records_are_returned(self):
        # A valid zstd frame with a forged declared compressed length must not
        # be accepted merely because decompression succeeds on its prefix.
        frame=zstandard.ZstdCompressor().compress(b'example')
        packet=b'\xc3\x7e'+struct.pack('<III',1,len(frame)+100,7)+frame
        with self.assertRaisesRegex(ValueError,'Incomplete'):
            list(streamed_candidates(packet,DecoderState()))

    def test_partial_instance_block_is_rejected(self):
        frame=zstandard.ZstdCompressor().compress(b'\x01')
        packet=b'\xc3\x7e'+struct.pack('<III',1,len(frame),1)+frame
        with self.assertRaises(EOFError):
            list(streamed_candidates(packet,DecoderState()))


if __name__=='__main__':unittest.main()
