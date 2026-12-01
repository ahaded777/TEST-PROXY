import json
from pathlib import Path
import tempfile
import unittest

from collect_studio_cli import collect


class StudioCLICollectorTests(unittest.TestCase):
    def collect(self,lines):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'output.log';p.write_text('\n'.join(lines),encoding='utf8')
            return collect(p)

    def sample(self):
        report={'scope':'StudioNPC','complete':True,'results':[{'passed':True,'case':'FullAvatar'}]}
        data=json.dumps(report);mid=len(data)//2
        parts=[{'id':'run','index':i,'total':2,'data':chunk} for i,chunk in enumerate((data[:mid],data[mid:]),1)]
        lines=['AVATAR_CLI_REPORT_PART '+json.dumps(p) for p in parts]
        return report,parts,lines+['AVATAR_CLI_REPORT_END '+json.dumps({'id':'run','total':2})]

    def test_complete_out_of_order_report_is_not_a_proxy_verification(self):
        report,parts,lines=self.sample()
        r=self.collect([lines[1],lines[0],lines[0],lines[2]])
        self.assertTrue(r['complete']);self.assertTrue(r['all_cases_passed']);self.assertEqual(r['report'],report)
        self.assertFalse(r['proxy_transport_verified']);self.assertFalse(r['account_writes'])
        r=self.collect(['print("AVATAR_CLI_REPORT_PART " .. encoded)']+lines)
        self.assertEqual(r['malformed_lines'],0)

    def test_missing_or_conflicting_chunks_cannot_be_reported_as_complete(self):
        report,parts,lines=self.sample()
        self.assertFalse(self.collect(lines[1:])['complete'])
        changed={**parts[0],'data':'conflict'}
        self.assertFalse(self.collect(lines+['AVATAR_CLI_REPORT_PART '+json.dumps(changed)])['complete'])
        self.assertFalse(self.collect(lines[:-1])['complete'])

    def test_complete_failed_or_empty_test_is_not_a_pass(self):
        for cases in ([{'passed':False,'failures':['missing accessory']}],[]):
            report={'scope':'StudioNPC','complete':True,'results':cases}
            rows=['AVATAR_CLI_REPORT_PART '+json.dumps({'id':'run','index':1,'total':1,'data':json.dumps(report)}),
                  'AVATAR_CLI_REPORT_END '+json.dumps({'id':'run','total':1})]
            r=self.collect(rows);self.assertFalse(r['all_cases_passed'])
            self.assertEqual(r['complete'],bool(cases))

    def test_player_result_requires_explicit_matching_scope(self):
        report={'scope':'StudioPlayerAppearance','complete':True,'results':[{'passed':True}]}
        rows=['AVATAR_CLI_REPORT_PART '+json.dumps({'id':'run','index':1,'total':1,'data':json.dumps(report)}),
              'AVATAR_CLI_REPORT_END '+json.dumps({'id':'run','total':1})]
        self.assertFalse(self.collect(rows)['complete'])
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'output.log';path.write_text('\n'.join(rows))
            result=collect(path,'StudioPlayerAppearance')
        self.assertTrue(result['all_cases_passed']);self.assertFalse(result['proxy_transport_verified'])


if __name__=='__main__':unittest.main()
