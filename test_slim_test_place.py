"""The lab must retain genuine engine SLIM settings and a normal avatar pipeline."""
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from build_slim_test_place import build, ROOT


class SlimTestPlaceTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.output=Path(self.directory.name)/'AvatarSlimLab.rbxlx'
        self.manifest=build(self.output)
        self.root=ET.parse(self.output).getroot()

    def test_streaming_and_slim_are_serialized_as_engine_properties(self):
        properties=self.root.find('Item[@class="Workspace"]/Properties')
        values={p.attrib['name']:p.text for p in properties}
        self.assertEqual(values['StreamingEnabled'],'true')
        self.assertEqual(values['EnableSLIMAvatars'],'2')
        self.assertEqual(values['ModelStreamingBehavior'],'2')
        self.assertEqual(self.root.find('Item[@class="StarterPlayer"]/Properties/token[@name="GameSettingsAvatar"]').text,'1')
        self.assertLess(int(values['StreamingTargetRadius']),768)
        landmarks=[i for i in self.root.iter('Item') if i.attrib['class']=='Model']
        self.assertEqual(len(landmarks),5)
        self.assertTrue(all(i.find('Properties/token[@name="LevelOfDetail"]').text=='4' for i in landmarks))

    def test_server_controls_do_not_replace_or_patch_the_avatar_appearance(self):
        server=self.root.find('Item[@class="ServerScriptService"]/Item/Properties/ProtectedString').text
        for forbidden in ('ApplyDescription','CreateHumanoidModel','AddAccessory','TakeDamage','LoadCharacterWithHumanoidDescription','HttpService:GetAsync','loadstring'):
            self.assertNotIn(forbidden,server)
        self.assertIn('humanoid.MaxHealth = 1000000',server)
        self.assertIn('player:LoadCharacterAsync()',server)
        self.assertIn('local target = stations[action]',server)
        self.assertIn('local character = player.Character',server)
        self.assertIn('now - (lastRespawn[player]',server)
        self.assertIsNone(self.root.find('.//Item[@class="Tool"]'))
        self.assertIsNone(self.root.find('.//Item[@class="Humanoid"]'))

    def test_all_teleport_stations_and_run_route_are_over_the_floor(self):
        floor=self.root.find('Item[@class="Workspace"]/Item[@referent="FLOOR"]/Properties')
        center=float(floor.find('CoordinateFrame/X').text)
        extent=float(floor.find('Vector3/X').text)/2
        for x in self.manifest['stations_studs']:
            self.assertGreaterEqual(x-18,center-extent)
            self.assertLessEqual(x+18,center+extent)
        self.assertFalse(self.manifest['published'])
        self.assertFalse(self.manifest['cloud_slim_verified'])
        self.assertFalse(json.loads(self.output.with_suffix('.manifest.json').read_text())['avatar_appearance_overridden'])

    def test_client_has_movement_camera_and_respawn_checks_without_avatar_clones(self):
        source=(ROOT/'studio/AvatarSlimLab.client.luau').read_text()
        for action in ('Run loop','Walk / run','Jump','Sit / stand','Respawn','Front','Orbit'):
            self.assertIn(action,source)
        self.assertIn('player.CharacterAdded:Connect',source)
        self.assertNotIn(':Clone()',source)
        self.assertIn('Local Play alone does not prove SLIM',source)


if __name__=='__main__':unittest.main()
