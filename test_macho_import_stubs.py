import struct
import unittest
import test_macho_static as fixtures


def fixture():
    library=b'/usr/lib/libSystem.B.dylib\0';libsize=(24+len(library)+7)&~7
    lib=struct.pack('<6I',0xc,libsize,24,0,0,0)+library
    lib=lib.ljust(libsize,b'\0')
    stuboff=32+152+24+80+len(lib);indoff=stuboff+12;symoff=indoff+4;stroff=symoff+16
    strings=b'\0_strcpy\0';total=stroff+len(strings)
    header=struct.pack('<IiiIIIII',0xfeedfacf,0x100000c,0,2,4,stuboff-32,0,0)
    segment=struct.pack('<II16sQQQQiiII',0x19,152,b'__TEXT',0x100000000,total,0,total,7,5,1,0)
    section=struct.pack('<16s16sQQIIIIIIII',b'__stubs',b'__TEXT',0x100000000+stuboff,12,stuboff,2,0,0,8,0,12,0)
    symbols=struct.pack('<6I',2,24,symoff,1,stroff,len(strings))
    values=[0]*18;values[12]=indoff;values[13]=1
    dynamic=struct.pack('<20I',0xb,80,*values)
    raw=header+segment+section+symbols+dynamic+lib+b'\0'*12+struct.pack('<I',0)+struct.pack('<IBBHQ',1,1,0,256,0)+strings
    return raw,{'stuboff':stuboff,'indoff':indoff,'symoff':symoff,'symcommand':32+152}


class MachOImportStubTests(unittest.TestCase):
    inspect=fixtures.MachOStaticTests.inspect

    def test_symbol_stub_resolves_undefined_symbol_and_library_without_changing_file(self):
        data,fields=fixture();r=self.inspect(data)
        self.assertEqual(r['import_stubs'],[{'architecture':'arm64','address':0x100000000+fields['stuboff'],
            'file_offset':fields['stuboff'],'symbol':'_strcpy','library':'/usr/lib/libSystem.B.dylib'}])

    def test_fat_file_stubs_keep_absolute_file_offsets_and_unslid_virtual_addresses(self):
        data,fields=fixture();header=struct.pack('>IIiiIII',0xcafebabe,1,0x100000c,0,28,len(data),0)
        stub=self.inspect(header+data)['import_stubs'][0]
        self.assertEqual(stub['file_offset'],28+fields['stuboff'])
        self.assertEqual(stub['address'],0x100000000+fields['stuboff'])

    def test_symbol_indices_names_and_stub_stride_are_bounded(self):
        data,fields=fixture()
        for position,value in ((fields['indoff'],1),(fields['symoff'],999),(32+72+72,0),
                              (fields['symcommand']+20,8)):
            invalid=bytearray(data);struct.pack_into('<I',invalid,position,value)
            with self.subTest(position=position),self.assertRaises(ValueError):self.inspect(invalid)

    def test_local_indirect_entries_are_not_mistaken_for_import_indices(self):
        data,fields=fixture();raw=bytearray(data);struct.pack_into('<I',raw,fields['indoff'],0x80000000)
        self.assertEqual(self.inspect(raw)['import_stubs'],[])


if __name__=='__main__':unittest.main()
