import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_callouts import hull_planes, world_planes


class CalloutHullTests(unittest.TestCase):
    def test_face_planes_remain_separate_for_each_hull(self):
        faces = [(1, 0, 0, 1), (0, 1, 0, 2), (0, 0, 1, 3), (-1, -1, -1, 0)]
        raw = b"".join(struct.pack("<4f", *p) for p in faces).hex()
        hull = (
            "m_Hull = {\n  m_pRegionSVM = {\n    m_Planes = #[ FF ]\n  }\n"
            f"  m_Faces = #[ 00 01 02 03 ]\n  m_Planes = #[ {raw} ]\n}}\n"
        )
        self.assertEqual(list(hull_planes(hull + hull)), [faces, faces])

    def test_rotation_scale_and_translation(self):
        # Local x <= 2 becomes world y <= 26 after a 3x scale, 90° yaw and translation.
        (plane,) = world_planes([(1, 0, 0, 2)], (10, 20, 30), (0, 90, 0), (3, 1, 1))
        for actual, expected in zip(plane, (0, 1, 0, 26)):
            self.assertAlmostEqual(actual, expected)
