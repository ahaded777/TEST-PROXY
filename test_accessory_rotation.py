import unittest
import numpy as np
from build_game_skin_plan import cframe,BuildReader,_read_physics_matrix


class AccessoryRotationTests(unittest.TestCase):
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


if __name__=='__main__':unittest.main()
