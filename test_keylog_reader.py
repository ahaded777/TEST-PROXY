import tempfile
import unittest
from pathlib import Path
from session_currency_proxy import Keys

class KeyLogReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'keys.log';self.keys=Keys(self.path)
        self.random='ab'*32;self.secret='cd'*48
        self.line=f'CLIENT_TRAFFIC_SECRET_0 {self.random} {self.secret}\n'.encode()

    def test_partial_line_append_and_bad_line_do_not_hide_later_key(self):
        self.path.write_bytes(self.line[:90])
        self.assertIsNone(self.keys.get('CLIENT_TRAFFIC_SECRET_0',self.random))
        with self.path.open('ab') as out:out.write(self.line[90:]+b'BAD invalid ZZZ\n'+self.line.replace(b'CLIENT_',b'SERVER_'))
        self.assertEqual(self.keys.get('CLIENT_TRAFFIC_SECRET_0',self.random),bytes.fromhex(self.secret))
        self.assertEqual(self.keys.get('SERVER_TRAFFIC_SECRET_0',self.random),bytes.fromhex(self.secret))
        offset=self.keys.offset
        self.assertEqual(self.keys.get('CLIENT_TRAFFIC_SECRET_0',self.random),bytes.fromhex(self.secret))
        self.assertEqual(self.keys.offset,offset);self.assertEqual(self.keys.pending,b'')

    def test_truncation_and_atomic_replacement_drop_old_entries(self):
        self.path.write_bytes(self.line)
        self.assertIsNotNone(self.keys.get('CLIENT_TRAFFIC_SECRET_0',self.random))
        self.path.write_bytes(b'# reset\n')
        self.assertIsNone(self.keys.get('CLIENT_TRAFFIC_SECRET_0',self.random))
        replacement=self.path.with_suffix('.new');replacement.write_bytes(self.line.replace(b'CLIENT_',b'SERVER_'))
        replacement.replace(self.path)
        self.assertIsNotNone(self.keys.get('SERVER_TRAFFIC_SECRET_0',self.random))
        self.assertIsNone(self.keys.get('CLIENT_TRAFFIC_SECRET_0',self.random))

if __name__=='__main__':unittest.main()
