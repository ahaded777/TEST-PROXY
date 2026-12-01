import json
import tempfile
import unittest
from pathlib import Path
from collect_studio_body_results import collect


class StudioResultCollectionTests(unittest.TestCase):
    def test_latest_run_isolated_and_complete_only_when_all_results_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'studio.log'
            lines=['unrelated log output',
                'AVATAR_BODY_TEST_RESULT '+json.dumps({'runId':'old','case':'old'}),
                'AVATAR_BODY_TEST_SUMMARY '+json.dumps({'runId':'old','complete':True,'results':1}),
                'AVATAR_BODY_TEST_RESULT '+json.dumps({'runId':'new','case':'body'}),
                'AVATAR_BODY_TEST_SUMMARY '+json.dumps({'runId':'new','complete':True,'results':2})]
            path.write_text('\n'.join(lines))
            result=collect(path)
            self.assertFalse(result['complete']);self.assertEqual(result['results'],[{'runId':'new','case':'body'}])
            path.write_text('\n'.join(lines+['AVATAR_BODY_TEST_RESULT '+json.dumps({'runId':'new','case':'body2'})]))
            self.assertTrue(collect(path)['complete'])

    def test_truncated_result_is_reported_and_no_account_or_wire_success_is_inferred(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'studio.log'
            path.write_text('AVATAR_BODY_TEST_RESULT {"truncated":\nAVATAR_BODY_TEST_SUMMARY '+json.dumps({'runId':'a','complete':True,'results':1}))
            result=collect(path)
            self.assertFalse(result['complete']);self.assertEqual(result['malformed_lines'],1)
            self.assertFalse(result['proxy_transport_verified']);self.assertFalse(result['account_writes'])

    def test_long_geometry_results_reassemble_escaped_unicode_and_require_all_chunks(self):
        entry={'runId':'new','case':'geometry','detail':'quoted "data" and \\ paths / café',
               'geometryDeltas':[{'part':'RightFoot','sizeError':1e-7}]*50}
        encoded=json.dumps(entry,ensure_ascii=False)
        pieces=[encoded[i:i+240] for i in range(0,len(encoded),240)]
        lines=['AVATAR_BODY_TEST_RESULT_CHUNK '+json.dumps({'runId':'new','resultIndex':1,
            'index':i+1,'total':len(pieces),'data':value}) for i,value in enumerate(pieces)]
        summary='AVATAR_BODY_TEST_SUMMARY '+json.dumps({'runId':'new','results':1,'complete':True})
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'studio.log'
            path.write_text('\n'.join(lines[:-1]+[summary]),encoding='utf8')
            self.assertFalse(collect(path)['complete'])
            path.write_text('\n'.join(list(reversed(lines))+[summary]),encoding='utf8')
            result=collect(path)
            self.assertTrue(result['complete']);self.assertEqual(result['results'],[entry])
            conflict=json.loads(lines[0].split(' ',1)[1]);conflict['data']='conflicting duplicate'
            path.write_text('\n'.join(lines+['AVATAR_BODY_TEST_RESULT_CHUNK '+json.dumps(conflict),summary]),encoding='utf8')
            self.assertFalse(collect(path)['complete'])

if __name__=='__main__':unittest.main()
