import struct
import tempfile
import unittest
from pathlib import Path
from read_avatar_model import Reader,read_model


def string(value):
    data=value.encode();return struct.pack('<I',len(data))+data


class AvatarContentTests(unittest.TestCase):
    def test_observed_new_uri_content(self):
        uri='rbxassetid://100241576172688'
        data=bytes.fromhex('00000002')+struct.pack('<I',1)+string(uri)+bytes(8)
        reader=Reader(data)
        self.assertEqual(reader.contents(1),[uri])
        self.assertEqual(reader.pos,len(data))

    def test_interleaved_none_and_uri(self):
        uri='rbxassetid://77944280506048'
        types=bytes.fromhex('0000000000000002')
        reader=Reader(types+struct.pack('<I',1)+string(uri)+bytes(8))
        self.assertEqual(reader.contents(2),['',uri])
        self.assertEqual(reader.pos,len(reader.data))

    def test_model_preserves_legacy_and_new_content_fields(self):
        def chunk(tag,data):return tag+struct.pack('<III',0,len(data),0)+data
        def prop(name,kind,data):return chunk(b'PROP',struct.pack('<I',0)+string(name)+bytes([kind])+data)
        uri='rbxassetid://100241576172688'
        header=b'<roblox!\x89\xff\r\n\x1a\n'+struct.pack('<HIIQ',0,1,1,0)
        instance=struct.pack('<I',0)+string('SpecialMesh')+b'\0'+struct.pack('<I',1)+bytes(4)
        content=bytes.fromhex('00000002')+struct.pack('<I',1)+string(uri)+bytes(8)
        data=header+chunk(b'INST',instance)+prop('MeshContent',34,content)+prop('TextureId',1,string('rbxassetid://123'))+chunk(b'END\0',b'</roblox>')
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'model.rbxm';path.write_bytes(data)
            result=read_model(path)
        self.assertEqual(result[0]['properties']['MeshContent'],uri)
        self.assertEqual(result[0]['properties']['TextureId'],'rbxassetid://123')


if __name__=='__main__':unittest.main()
