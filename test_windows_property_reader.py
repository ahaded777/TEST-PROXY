import struct
import unittest

from inspect_windows_property_reader import contiguous_spans, rip_references, direct_call_references


class ReadOnlyCodeTests(unittest.TestCase):
    def test_direct_call_targets_are_resolved_without_executing_code(self):
        code=b'\xe8'+struct.pack('<i',0x800-0x1005)
        self.assertEqual(list(direct_call_references(code,0x1000,{0x800:'constructor'})),
                         [(0x1000,'constructor')])
        self.assertEqual(list(direct_call_references(code[:4],0x1000,{0x800:'constructor'})),[])
        self.assertEqual(list(direct_call_references(code,0x1000,{0x900:'other'})),[])

    def test_rip_displacement_resolves_forward_and_backward_targets(self):
        code = b'\x48\x8d\x0d' + struct.pack('<i', 0x2000-0x1007)
        code += b'\x4c\x8b\x05' + struct.pack('<i', 0x800-0x100e)
        self.assertEqual(list(rip_references(code, 0x1000, {0x2000: 'first', 0x800: 'second'})),
                         [(0x1000, 'first'), (0x1007, 'second')])

    def test_unrelated_or_truncated_code_is_not_a_landmark(self):
        self.assertEqual(list(rip_references(b'\x48\x8d\x0d\0\0', 0x1000, {0x1007: 'x'})), [])
        self.assertEqual(list(rip_references(b'\x48\x8d\x0d\0\0\0\0', 0x1000, {0x2000: 'x'})), [])

    def test_missing_guarded_page_stays_a_gap(self):
        self.assertEqual(contiguous_spans([(0, 4096), (4096, 4096), (12288, 4096)]),
                         [(0, 8192), (12288, 4096)])
        self.assertEqual(contiguous_spans([]), [])
        self.assertEqual(contiguous_spans([(0, 0)]), [])
