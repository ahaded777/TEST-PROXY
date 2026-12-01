import struct
import importlib.util
import tempfile
from pathlib import Path
import unittest

import macho_static
from trace_macos_tls import address_references,bounded_address_references,direct_branches,function_starts


def code(*words):return struct.pack('<'+'I'*len(words),*words)


class MacTLSTraceTests(unittest.TestCase):
    def test_function_boundaries_use_accumulated_uleb_deltas(self):
        self.assertEqual(function_starts(b'\x10\x80\x01\x04\x00\x00',0x1000),[0x1010,0x1090,0x1094])
        for data in (b'\x81',b'\x01',b'\xff'*10+b'\0',b'\x80\x00'):
            with self.subTest(data=data),self.assertRaises(ValueError):function_starts(data,0x1000)

    def test_adrp_add_and_scaled_pointer_load_resolve_distinct_targets(self):
        # ADRP X0, next page; ADD X0,X0,#0x1f8.
        refs=address_references(code(0xb0000000,0x9107e000),0x8000,{0x91f8})
        self.assertEqual(refs,[{'address':0x8000,'use_address':0x8004,'target':0x91f8,'mode':'address'}])
        refs=address_references(code(0xf0ffffe0,0x9107e000),0x8000,{0x71f8})
        self.assertEqual(refs[0]['target'],0x71f8)
        # ADRP X0, next page; LDR X1,[X0,#32].
        refs=address_references(code(0xb0000000,0xf9401001),0x8000,{0x9020})
        self.assertEqual(refs[0]['target'],0x9020);self.assertEqual(refs[0]['mode'],'pointer_load')

    def test_register_clobber_and_sp_are_not_false_string_references(self):
        self.assertEqual(address_references(code(0xb0000000,0xaa0103e0,0x9107e000),0x8000,{0x91f8}),[])
        self.assertEqual(len(address_references(code(0xb0000000,0xd503201f,0x9107e000),0x8000,{0x91f8})),1)
        self.assertEqual(address_references(code(0xb000001f,0x910403e0),0x8000,{0x9100}),[])

    def test_direct_backward_branch_and_forward_call_have_correct_pc(self):
        refs=direct_branches(code(0x17ffffff,0x94000002,0x54000000),0x1000,{0xffc,0x100c})
        self.assertEqual(refs,[{'address':0x1000,'target':0xffc,'link':False},
                               {'address':0x1004,'target':0x100c,'link':True}])

    @unittest.skipUnless(importlib.util.find_spec('capstone'),'Optional static disassembler required')
    def test_bounded_flow_follows_register_copy_and_interleaved_address_use(self):
        # ADRP X0; MOV X3,X0; MOV X1,#0; ADD X2,X3,#0x1f8.
        refs=bounded_address_references(code(0xb0000000,0xaa0003e3,0xd2800001,0x9107e062),0x8000,{0x91f8})
        self.assertEqual(len(refs),1);self.assertEqual(refs[0]['use_address'],0x800c)
        self.assertEqual(refs[0]['target'],0x91f8)

    @unittest.skipUnless(importlib.util.find_spec('capstone'),'Optional static disassembler required')
    def test_bounded_flow_stops_at_overwrites_branches_and_caller_saved_clobbers(self):
        for middle in (0xd2800000,0x52800000,0x14000001,0xb4000021,0x94000002):
            with self.subTest(middle=hex(middle)):
                self.assertEqual(bounded_address_references(code(0xb0000000,middle,0x9107e000),0x8000,{0x91f8}),[])
        # X19 is callee-saved; a call does not overwrite its address.
        refs=bounded_address_references(code(0xb0000013,0x94000002,0x9107e260),0x8000,{0x91f8})
        self.assertEqual(len(refs),1)
        # ADD W0 truncates the address rather than constructing the 64-bit target.
        self.assertEqual(bounded_address_references(code(0xb0000000,0x1107e000),0x8000,{0x91f8}),[])

    def test_function_table_file_range_is_checked_without_modifying_binary(self):
        table=b'\x04\x04\0';offset=32+72+16
        header=struct.pack('<IiiIIIII',0xfeedfacf,0x100000c,0,2,2,88,0,0)
        segment=struct.pack('<II16sQQQQiiII',0x19,72,b'__TEXT',0x100000000,
                            offset+len(table),0,offset+len(table),7,5,0,0)
        raw=header+segment+struct.pack('<IIII',0x26,16,offset,len(table))+table
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'Player';path.write_bytes(raw)
            result=macho_static.inspect(path,{})
            self.assertEqual(result['architectures'][0]['function_start_data'],{'file_offset':offset,'size':3})
            self.assertEqual(path.read_bytes(),raw)
            invalid=bytearray(raw);struct.pack_into('<I',invalid,32+72+8,offset+100)
            path.write_bytes(invalid)
            with self.assertRaises(ValueError):macho_static.inspect(path,{})


if __name__=='__main__':unittest.main()
