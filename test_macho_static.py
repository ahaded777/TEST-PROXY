import struct
import tempfile
from pathlib import Path
import unittest

import macho_static


def thin(cpu=0x100000c, literal=b'HumanoidDescription\0'):
    offset=32+72+80
    header=struct.pack('<IiiIIIII',0xfeedfacf,cpu,0,2,1,152,0,0)
    segment=struct.pack('<II16sQQQQiiII',0x19,152,b'__TEXT',0x100000000,offset+len(literal),0,offset+len(literal),7,5,1,0)
    section=struct.pack('<16s16sQQIIIIIIII',b'__cstring',b'__TEXT',0x100000000+offset,len(literal),offset,0,0,0,2,0,0,0)
    return header+segment+section+literal


class MachOStaticTests(unittest.TestCase):
    def inspect(self,data):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'Player';path.write_bytes(data)
            result=macho_static.inspect(path,{'avatar':['HumanoidDescription']})
            self.assertEqual(path.read_bytes(),data)
            return result

    def test_arm64_metadata_and_literal_offsets_match_section(self):
        result=self.inspect(thin())
        self.assertEqual(result['architectures'][0]['architecture'],'arm64')
        evidence=result['evidence']['avatar'][0]
        self.assertEqual(evidence['section'],'__TEXT,__cstring')
        self.assertEqual(int(evidence['address'],16),0x100000000+184)
        self.assertEqual(evidence['file_offset'],'0xb8')
        self.assertFalse(result['direct_reference_scan_performed'])

    def test_universal_slice_offsets_are_absolute_and_architectures_distinct(self):
        arm=thin();intel=thin(0x1000007)
        header=struct.pack('>II',0xcafebabe,2)
        header+=struct.pack('>iiIII',0x100000c,0,48,len(arm),0)
        header+=struct.pack('>iiIII',0x1000007,0,48+len(arm),len(intel),0)
        result=self.inspect(header+arm+intel)
        self.assertEqual([a['architecture'] for a in result['architectures']],['arm64','x86_64'])
        self.assertEqual(int(result['evidence']['avatar'][1]['file_offset'],16),48+len(arm)+184)

    def test_truncated_and_overlapping_ranges_are_rejected(self):
        for data in (b'\xcf\xfa\xed\xfe',thin()[:100],
                     struct.pack('>IIiiIII',0xcafebabe,1,0x100000c,0,0,32,0)):
            with self.subTest(size=len(data)),self.assertRaises(ValueError):self.inspect(data)
        data=bytearray(thin());struct.pack_into('<I',data,36,4)
        with self.assertRaisesRegex(ValueError,'length'):self.inspect(bytes(data))


if __name__=='__main__':unittest.main()
