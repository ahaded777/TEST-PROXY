import unittest
import math
import numpy as np
from build_game_skin_plan import cframe,BuildReader,_read_physics_matrix
from decode_game_instances import _read_build_value
from body_0749 import _parse_cframe
import struct


class AccessoryRotationTests(unittest.TestCase):
    def test_received_negative_rotation_does_not_become_a_sheared_body_frame(self):
        # Independent captured-format signed X quaternion, positive omitted W.
        raw=struct.pack('<3f',1,2,3)+b'\0'+bytes.fromhex('6893c0000000')
        reader=BuildReader(raw)
        value=_read_build_value(reader,27,None,0,None,protocol='ea')
        frame=_parse_cframe({'CFrame':{'value':value}})
        matrix=np.array(frame['rotation']).reshape(3,3)
        angle=-math.pi/6
        expected=np.array([[1,0,0],[0,math.cos(angle),-math.sin(angle)],
                           [0,math.sin(angle),math.cos(angle)]])
        self.assertLess(np.max(abs(matrix-expected)),2e-4)
        self.assertEqual(reader.pos,len(raw))
        self.assertEqual(frame['position'],[1,2,3])
        self.assertEqual(len(cframe(frame)),19)

    def test_cowboy_hat_tilt_round_trips_in_network_encoding(self):
        rotation=[-1,0,0,0,0.976296067237854,0.2164396196603775,0,0.2164396196603775,-0.976296067237854]
        encoded=cframe({'position':[0.01,0.09,0.13],'rotation':rotation})
        self.assertEqual(len(encoded),19);self.assertEqual(encoded[12],0)
        actual=_read_physics_matrix(BuildReader(encoded[13:]))
        self.assertLess(np.max(abs(np.array(actual)-rotation)),2e-4)

    def test_cardinal_rotations_keep_compact_encoding(self):
        self.assertEqual(len(cframe({'position':[0,0,0],'rotation':np.eye(3).reshape(-1)})),13)

    def test_invalid_rotation_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'orthonormal'):
            cframe({'position':[0,0,0],'rotation':np.zeros(9)})

    def test_negative_components_decode_as_signed_fifteen_bit_values(self):
        # A separately packed negative X component with omitted positive W.
        # The old decoder treated this as a component greater than 1.
        packed=bytes.fromhex('6893c0000000')
        actual=np.array(_read_physics_matrix(BuildReader(packed))).reshape(3,3)
        angle=-math.pi/6
        expected=np.array([[1,0,0],[0,math.cos(angle),-math.sin(angle)],
                           [0,math.sin(angle),math.cos(angle)]])
        self.assertLess(np.max(abs(actual-expected)),2e-4)

    def test_general_rotations_keep_orientation_with_all_omitted_components(self):
        rng=np.random.default_rng(53);modes=set()
        for _ in range(120):
            q=rng.normal(size=4);q/=np.linalg.norm(q)
            x,y,z,w=q
            expected=np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
                [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
                [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])
            encoded=cframe({'position':[0,0,0],'rotation':expected.reshape(-1)})
            actual=np.array(_read_physics_matrix(BuildReader(encoded[13:]))).reshape(3,3)
            modes.add(int.from_bytes(encoded[15:19],'big')>>30)
            self.assertLess(np.max(abs(actual-expected)),2e-4)
        self.assertEqual(modes,{0,1,2,3})


if __name__=='__main__':unittest.main()
