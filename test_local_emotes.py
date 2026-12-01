import copy
import json
import tempfile
import unittest
from pathlib import Path
from local_inventory import LocalInventory
from build_game_skin_plan import equipped_emote_records,batch_records
from decode_game_instances import DecoderState,BuildReader,ROOT
from packets.roblox_types import read_reference


def request(emotes):
    return {'updateTypes':[5],'avatarDefinition':{'updateAvatarConfig':{'emoteRequestModels':emotes}}}


class LocalEmotePersistenceTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.path=Path(self.directory.name)/'inventory.json'
        self.inventory=LocalInventory(self.path);self.inventory.data['activeUserId']=42
        self.baseline={'avatarModel':{'assets':[{'id':999}],'scales':{'height':1}},
                       'avatarConfigurations':{'background':{'id':7}}}

    def test_emote_only_patch_persists_slots_and_preserves_outfit(self):
        self.inventory.data['metadata']['emote']={'id':123,'name':'Wave','assetTypeId':61}
        self.inventory.apply_avatar('/v4/avatar',request([{'position':3,'assetId':123}]),self.baseline)
        restored=LocalInventory(self.path)
        result=restored.merge('avatar.roblox.com','/v4/avatar/users/42',self.baseline)
        self.assertEqual(result['avatarModel'],self.baseline['avatarModel'])
        self.assertEqual(result['avatarConfigurations']['background'],{'id':7})
        self.assertEqual(result['avatarConfigurations']['emotes'],[
            {'position':3,'assetId':123,'assetName':'Wave'}])
        self.assertNotIn('emotes',self.baseline['avatarConfigurations'])
        self.assertEqual(restored.merge('avatar.roblox.com','/v4/avatar/users/99',self.baseline),self.baseline)
        v2=restored.merge('avatar.roblox.com','/v2/avatar/avatar',{'assets':[],'emotes':[]})
        self.assertEqual(v2['emotes'][0]['assetId'],123)

    def test_empty_list_removes_emotes(self):
        self.inventory.apply_avatar('/v4/avatar',request([{'position':1,'assetId':123}]),self.baseline)
        self.inventory.apply_avatar('/v4/avatar',request([]),self.baseline)
        self.assertEqual(LocalInventory(self.path).data['localAvatarConfigurations']['42']['emotes'],[])

    def test_invalid_duplicate_slot_is_not_saved(self):
        before=copy.deepcopy(self.inventory.data)
        with self.assertRaises(ValueError):
            self.inventory.apply_avatar('/v4/avatar',request([
                {'position':1,'assetId':123},{'position':1,'assetId':456}]),self.baseline)
        self.assertEqual(self.inventory.data,before)


class EmoteWireTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        capture=ROOT/'diagnostics/game-udp/20261128-033912_9a46654b'
        if not (capture/'network-schema.json').exists():raise unittest.SkipTest('Local capture fixture unavailable')
        cls.state=DecoderState();cls.state.load_schema(capture/'network-schema.json')
        cls.own=json.loads((capture/'own-character-candidates.json').read_text())

    def test_observed_emote_strings_round_trip_to_captured_wire(self):
        description=next(x for x in self.own if x['class']=='HumanoidDescription')
        original={}
        for prop in description['properties']:
            if prop['name'] in ('EmotesDataInternal','EquippedEmotesDataInternal'):
                reader=BuildReader(bytes.fromhex(prop['encoded_hex']))
                original[prop['name']]=reader.read(reader.varuint()).decode()
        catalog={}
        for entry in original['EmotesDataInternal'].split('\\'):
            if entry:
                parts=entry.split('^');catalog[parts[0]]=int(parts[1])
        selected=[]
        for entry in original['EquippedEmotesDataInternal'].split('\\'):
            if entry:
                slot,name=entry.split('^');selected.append({'position':int(slot),'assetId':catalog[name],'assetName':name})
        records,actual=equipped_emote_records(self.state.schema,self.own,selected)
        self.assertEqual(actual,selected)
        for record in records:
            reader=BuildReader(record);self.assertEqual(reader.u8(),0x0d)
            self.assertEqual(read_reference(reader).format_short(),description['reference'])
            identifier=reader.u16le();self.assertEqual(reader.u8(),1)
            prop=next(p for p in self.state.schema.properties if p.network_id==identifier)
            self.assertEqual(reader.read(reader.varuint()).decode(),original[prop.name])
            self.assertEqual(reader.pos,len(record))

    def test_clear_and_delimiter_names_have_valid_bounded_records(self):
        records,selected=equipped_emote_records(self.state.schema,self.own,[])
        self.assertEqual(selected,[]);self.assertEqual(len(records),2)
        records,selected=equipped_emote_records(self.state.schema,self.own,[
            {'position':i,'assetId':1000+i,'assetName':'invalid^name\\'} for i in range(1,9)])
        self.assertTrue(all('^' not in item['assetName'] and '\\' not in item['assetName'] for item in selected))
        self.assertTrue(all(len(batch)<=900 for batch in batch_records(records)))


if __name__=='__main__':unittest.main()
