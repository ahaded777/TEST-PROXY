import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import atomic_game_plan as plans

class AtomicPlanTests(unittest.TestCase):
    def test_transient_reader_lock_preserves_old_plan_until_complete_replace(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'plan.json';path.write_text('{"old":true}')
            replace=plans.os.replace;attempts=[0]
            def locked(source,target):
                attempts[0]+=1
                self.assertEqual(json.loads(path.read_text()),{'old':True})
                self.assertEqual(json.loads(Path(source).read_text()),{'enabled':True,'assets':[1,2]})
                if attempts[0]<=2:raise PermissionError('reader lock')
                replace(source,target)
            with patch.object(plans.os,'replace',side_effect=locked):
                result=plans.publish(path,{'enabled':True,'assets':[1,2]})
            self.assertEqual(result['attempts'],3)
            self.assertEqual(json.loads(path.read_text()),{'enabled':True,'assets':[1,2]})
            self.assertEqual(list(path.parent.glob('*.tmp')),[])

    def test_persistent_failure_is_bounded_and_cleans_temporary_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'plan.json';path.write_text('{"old":true}');clock=[0.0]
            def sleep(seconds):clock[0]+=seconds
            with patch.object(plans.os,'replace',side_effect=PermissionError('persistent')), \
                 patch.object(plans.time,'monotonic',side_effect=lambda:clock[0]), \
                 patch.object(plans.time,'sleep',side_effect=sleep):
                with self.assertRaises(PermissionError):plans.publish(path,{'enabled':True},timeout=.02)
            self.assertEqual(json.loads(path.read_text()),{'old':True})
            self.assertLessEqual(clock[0],.02)
            self.assertEqual(list(path.parent.glob('*.tmp')),[])

if __name__=='__main__':unittest.main()
