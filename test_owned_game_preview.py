import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import prepare_owned_game_preview as preview


class OwnedGamePreviewTests(unittest.TestCase):
    def state(self):
        return {'activeUserId':7,'localAvatars':{
            '7':{'assets':[{'id':1111,'assetType':{'id':41}}],'playerAvatarType':'R15'},
            '8':{'assets':[{'id':2222,'assetType':{'id':41}}],'playerAvatarType':'R15'}}}

    def test_missing_active_selection_never_borrows_another_account(self):
        state=self.state();state['localAvatars'].pop('7');before=copy.deepcopy(state)
        with self.assertRaisesRegex(ValueError,'no selected outfit'):preview.config_from_state(state,Path('/missing'))
        self.assertEqual(state,before)

    @unittest.skipIf(bool(preview.missing_studio_sources()), 'Optional upstream Studio source files are absent from the supplied repository')
    def test_package_and_test_share_active_outfit_without_mutating_inventory(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'diagnostics').mkdir()
            (root/'studio').symlink_to(preview.ROOT/'studio',target_is_directory=True)
            path=root/'diagnostics/local-inventory.json';path.write_text(json.dumps(self.state()));before=path.read_bytes()
            with patch.object(preview,'ROOT',root):report=preview.prepare(root/'output')
            self.assertEqual(path.read_bytes(),before);self.assertFalse(report['published'])
            self.assertFalse(report['automatically_follows_proxy_selection'])
            for filename in ['LocalAvatarPreviewPackage.rbxmx','LocalAvatarPlayerTest.rbxlx']:
                tree=ET.parse(root/'output'/filename)
                configs=[item for item in tree.findall('.//Item[@class="ModuleScript"]')
                         if item.findtext('Properties/string[@name="Name"]') in ('Config','Alternative')]
                selected=[item.findtext('Properties/ProtectedString[@name="Source"]') for item in configs]
                self.assertTrue(selected)
                for source in selected:
                    self.assertIn('1111',source);self.assertNotIn('2222',source)
            tree=ET.parse(root/'output/LocalAvatarPlayerTest.rbxlx')
            names=[item.findtext('Properties/string[@name="Name"]') for item in tree.findall('.//Item[@class="LocalScript"]')]
            self.assertIn('LocalAvatarPreview',names);self.assertIn('LocalAvatarPlayerTest',names)

    def test_installer_rejects_changed_account_before_writing_code(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'diagnostics').mkdir();output=root/'output';output.mkdir()
            (root/'diagnostics/local-inventory.json').write_text(json.dumps(self.state()))
            (output/'target-private.json').write_text(json.dumps({'userId':8,'placeId':1,'universeId':2}))
            with patch.object(preview,'ROOT',root),self.assertRaisesRegex(ValueError,'different active account'):
                preview.prepare_install(output)
            self.assertFalse((output/'InstallLocalAvatarPreviewCLI.luau').exists())


if __name__=='__main__':unittest.main()
