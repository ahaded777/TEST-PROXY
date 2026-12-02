import unittest
from types import SimpleNamespace

from inspect_character_events import character_event


class CharacterEventTests(unittest.TestCase):
    def schema(self, name='CharacterAdded', kind=28):
        event=SimpleNamespace(network_id=12,instance_name='Player',name=name,
                              arguments=[SimpleNamespace(type_id=kind)])
        return SimpleNamespace(events=[event])

    def packet(self):
        return b'\xea\x67\x01\x11\0\0\0\x0c\0\x01\x22\0\0\0\0'

    def test_schema_typed_reference_event_keeps_unverified_boundary(self):
        result=character_event(self.packet(),self.schema())
        self.assertEqual(result['character_reference'],'p:0x00000022')
        self.assertEqual(result['player_reference'],'p:0x00000011')
        self.assertFalse(result['record_boundary_verified'])

    def test_noncharacter_or_wrong_argument_schema_is_rejected(self):
        for schema in (self.schema('Chatted'),self.schema(kind=10)):
            with self.assertRaises(ValueError):character_event(self.packet(),schema)

    def test_null_and_truncated_references_do_not_identify_a_character(self):
        with self.assertRaises(ValueError):character_event(self.packet()[:9]+b'\0',self.schema())
        with self.assertRaises(EOFError):character_event(self.packet()[:11],self.schema())
