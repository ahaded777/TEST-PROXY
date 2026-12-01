import struct
import unittest
from pathlib import Path
from build_game_skin_plan import attachment_frame,build

ROOT=Path(__file__).resolve().parent
CAPTURE=ROOT/'diagnostics/game-udp/20261129-215205_201832fd'

class AttachmentDefaultTests(unittest.TestCase):
    def test_omitted_default_frame_is_identity_and_explicit_frame_is_preserved(self):
        identity=struct.pack('<3f',0,0,0)+b'\x02'
        self.assertEqual(attachment_frame({'properties':[{'name':'Name','value':'FaceCenterAttachment'}]}),identity)
        explicit=struct.pack('<3f',1,2,3)+b'\x02'
        self.assertEqual(attachment_frame({'properties':[{'name':'CFrame','encoded_hex':explicit.hex()}]}),explicit)
        with self.assertRaises(ValueError):attachment_frame({'properties':[{'name':'CFrame','encoded_hex':'00'}]})

    @unittest.skipUnless((CAPTURE/'network-schema.json').exists(),'Local regression capture required')
    def test_purchased_outfit_accessories_no_longer_abort_on_default_face_attachment(self):
        assets=[{'id':aid,'assetType':{'id':kind}} for aid,kind in
            ((94603029615128,42),(98565338971809,43),(7168335822,8),(80791543324449,41))]
        result=build(CAPTURE,{'assets':assets,'scales':{'head':1}},write_output=False)
        self.assertEqual(len(result['added_accessories']),4)
        self.assertEqual(result['structural_round_trips_passed'],20)
        self.assertEqual(result['deferred_model_assets'],[])

if __name__=='__main__':unittest.main()
