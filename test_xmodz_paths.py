import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import xmodz_paths


class XmodzPathTests(unittest.TestCase):
    def test_source_mode_keeps_project_diagnostics_location(self):
        with patch.object(xmodz_paths.sys, 'frozen', False, create=True):
            self.assertEqual(xmodz_paths.diagnostics_root(), xmodz_paths.project_root() / 'diagnostics')

    def test_frozen_mode_migrates_only_known_data_without_deleting_legacy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / 'portable'
            legacy = project / 'diagnostics'
            legacy.mkdir(parents=True)
            (legacy / 'local-inventory.json').write_text('{"activeUserId":42}', encoding='utf-8')
            (legacy / 'roblox-tls.keys').write_text('secret', encoding='utf-8')
            models = legacy / 'avatar-models'
            models.mkdir()
            (models / '101.rbxm').write_bytes(b'model')
            appdata = root / 'appdata'
            with patch.object(xmodz_paths.sys, 'frozen', True, create=True), \
                 patch.object(xmodz_paths.sys, 'executable', str(project / 'XMODZ.exe')), \
                 patch.object(xmodz_paths, 'project_root', return_value=project), \
                 patch.dict(os.environ, {'LOCALAPPDATA': str(appdata)}, clear=False):
                target = xmodz_paths.diagnostics_root()
            self.assertEqual(target, appdata / 'XMODZ' / 'diagnostics')
            self.assertEqual((target / 'local-inventory.json').read_text(encoding='utf-8'), '{"activeUserId":42}')
            self.assertEqual((target / 'avatar-models' / '101.rbxm').read_bytes(), b'model')
            self.assertFalse((target / 'roblox-tls.keys').exists())
            self.assertTrue((legacy / 'local-inventory.json').exists())

    def test_existing_appdata_inventory_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / 'portable'
            legacy = project / 'diagnostics'
            legacy.mkdir(parents=True)
            (legacy / 'local-inventory.json').write_text('legacy', encoding='utf-8')
            appdata = root / 'appdata'
            target = appdata / 'XMODZ' / 'diagnostics'
            target.mkdir(parents=True)
            (target / 'local-inventory.json').write_text('newer', encoding='utf-8')
            with patch.object(xmodz_paths.sys, 'frozen', True, create=True), \
                 patch.object(xmodz_paths, 'project_root', return_value=project), \
                 patch.dict(os.environ, {'LOCALAPPDATA': str(appdata)}, clear=False):
                xmodz_paths.diagnostics_root()
            self.assertEqual((target / 'local-inventory.json').read_text(encoding='utf-8'), 'newer')


if __name__ == '__main__':
    unittest.main()
