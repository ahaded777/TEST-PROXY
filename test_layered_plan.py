import unittest
from pathlib import Path
from build_game_skin_plan import build,batch_records

ROOT=Path(__file__).resolve().parent
CAPTURE=ROOT/'diagnostics/game-udp/20261127-225613'


class BatchTests(unittest.TestCase):
    def test_split_preserves_record_boundaries_and_order(self):
        records=[bytes([n])*320 for n in range(1,6)]
        batches=batch_records(records)
        self.assertGreater(len(batches),1)
        self.assertTrue(all(len(part)<=900 for part in batches))
        self.assertEqual(b''.join(part[1:-1] for part in batches),b''.join(records))

    def test_oversized_record_is_reported(self):
        with self.assertRaisesRegex(ValueError,'exceeds'):
            batch_records([bytes(1000)])


@unittest.skipUnless((CAPTURE/'network-schema.json').exists(),'Local captured schema is needed')
class LayeredPlanTests(unittest.TestCase):
    def test_in_memory_plan_matches_summary_without_publishing(self):
        live=ROOT/'diagnostics/game-skin-plan.json'
        before=live.read_bytes() if live.exists() else None
        avatar={'assets':[],'emotes':[{'position':1,'assetId':3576686446,'assetName':'Hello'}]}
        original=build(CAPTURE,avatar,write_output=False)
        prepared=build(CAPTURE,avatar,write_output=False,return_plan=True)
        plan=prepared.pop('prepared_plan')
        self.assertEqual(prepared,original)
        self.assertFalse(plan['enabled'])
        self.assertTrue(plan['payloads_hex'])
        self.assertEqual(live.read_bytes() if live.exists() else None,before)

    def test_missing_model_does_not_block_independent_emote_updates(self):
        missing=999999999999999999
        avatar={'assets':[{'id':missing,'assetType':{'id':8}}],
                'emotes':[{'position':1,'assetId':3576686446,'assetName':'Hello'}]}
        result=build(CAPTURE,avatar,write_output=False,defer_missing_models=True)
        self.assertEqual(result['added_accessories'],[])
        self.assertEqual(result['emote_update_count'],2)
        self.assertEqual(result['deferred_model_assets'],[missing])
        with self.assertRaises(FileNotFoundError):build(CAPTURE,avatar,write_output=False)

    def test_real_rigid_and_layered_model_graphs(self):
        assets=[{'id':107451463616551,'assetType':{'id':65}},
                {'id':94403064396090,'assetType':{'id':66}},
                {'id':123123190239613,'assetType':{'id':8}}]
        if any(not (ROOT/f'diagnostics/avatar-models/{a["id"]}.rbxm').exists() for a in assets):
            self.skipTest('Local model fixtures are needed')
        result=build(CAPTURE,{'assets':assets,'scales':{'head':1}},write_output=False)
        self.assertEqual(len(result['added_accessories']),3)
        self.assertEqual(sum(item['layered'] for item in result['added_accessories']),2)
        self.assertGreater(result['payload_batch_count'],1)
        self.assertEqual(result['unsupported_selected_assets'],[])
        self.assertEqual(result['structural_round_trips_passed'],16)


if __name__=='__main__':unittest.main()
