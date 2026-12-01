"""Model format regressions; model data is parsed and never executed."""
import unittest

from read_avatar_model import read_model_bytes


FRAME='<CoordinateFrame name="CFrame"><X>1</X><Y>2</Y><Z>3</Z>'+''.join(
    f'<R{r}{c}>{int(r==c)}</R{r}{c}>' for r in range(3) for c in range(3))+'</CoordinateFrame>'


class AvatarXMLTests(unittest.TestCase):
    def test_legacy_accessory_has_binary_compatible_geometry_and_parent_ids(self):
        raw=f'''<roblox version="4"><Item class="Accessory" referent="acc">
          <Properties><string name="Name">Hat</string></Properties>
          <Item class="Part" referent="handle"><Properties>
            <string name="Name">Handle</string><bool name="CanCollide">false</bool>
            <Vector3 name="size"><X>1</X><Y>2</Y><Z>3</Z></Vector3>
            <Color3uint8 name="Color3uint8">4279312947</Color3uint8>
          </Properties><Item class="SpecialMesh" referent="mesh"><Properties>
            <Content name="MeshId"><url>rbxassetid://123</url></Content>
            <Content name="TextureId"><null/></Content><token name="MeshType">5</token>
          </Properties></Item><Item class="Attachment" referent="attach"><Properties>
            <string name="Name">HatAttachment</string>{FRAME}
          </Properties></Item></Item></Item></roblox>'''.encode()
        rows=read_model_bytes(raw)
        self.assertEqual([r['parent'] for r in rows],[-1,0,1,1])
        self.assertEqual(rows[1]['properties']['size'],[1,2,3])
        self.assertFalse(rows[1]['properties']['CanCollide'])
        self.assertEqual(rows[1]['properties']['Color3uint8'],[17,34,51])
        self.assertEqual(rows[2]['properties'],{'MeshId':'rbxassetid://123','TextureId':'','MeshType':5})
        self.assertEqual(rows[3]['properties']['CFrame'],{
            'position':[1,2,3],'rotation':[1,0,0,0,1,0,0,0,1]})

    def test_clothing_uri_and_forward_object_reference_are_preserved(self):
        rows=read_model_bytes(b'''\xef\xbb\xbf<?xml version="1.0"?><roblox version="4">
          <Item class="ObjectValue" referent="link"><Properties>
            <Ref name="Value">shirt</Ref></Properties></Item>
          <Item class="Shirt" referent="shirt"><Properties>
            <Content name="ShirtTemplate"><url>https://www.roblox.com/asset/?id=12</url></Content>
          </Properties></Item></roblox>''')
        self.assertEqual(rows[0]['properties']['Value'],1)
        self.assertEqual(rows[1]['properties']['ShirtTemplate'],'https://www.roblox.com/asset/?id=12')

    def test_script_source_is_never_included_as_a_visual_property(self):
        rows=read_model_bytes(b'''<roblox><Item class="Script"><Properties>
          <string name="Name">Unexecuted</string>
          <ProtectedString name="Source">error('must never run')</ProtectedString>
          </Properties></Item></roblox>''')
        self.assertEqual(rows[0]['properties'],{'Name':'Unexecuted'})

    def test_unknown_visual_encoding_and_duplicate_references_are_rejected(self):
        for raw in (
            b'<roblox><Item class="MeshPart"><Properties><SharedString name="MeshContent">x</SharedString></Properties></Item></roblox>',
            b'<roblox><Item class="Part" referent="same"/><Item class="Part" referent="same"/></roblox>',
            b'<roblox><Item class="ObjectValue"><Properties><Ref name="Value">missing</Ref></Properties></Item></roblox>',
            b'<roblox><Item class="Part"><Properties><float name="Transparency">nan</float></Properties></Item></roblox>',
        ):
            with self.subTest(raw=raw),self.assertRaises(ValueError):read_model_bytes(raw)

    def test_xml_entities_are_rejected_in_utf8_and_utf16(self):
        raw='<!DOCTYPE roblox [<!ENTITY value "expanded">]><roblox/>'
        for encoding in ('utf-8','utf-16','utf-16-le'):
            with self.subTest(encoding=encoding),self.assertRaises(ValueError):
                read_model_bytes(raw.encode(encoding))


if __name__=='__main__':unittest.main()
