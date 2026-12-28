import struct
import unittest

from em11.render import Camera, Model, project, view_of
from em11.simulator import DEFAULT_KEYS


class ModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = Model()

    def test_data_is_complete(self):
        info = self.model.info
        self.assertEqual(len(self.model.vertices), info["vertices"] * 12)
        self.assertEqual(len(self.model.indices), info["indices"] * 4)
        self.assertEqual(len(self.model.side), info["side"][2] * info["side"][3] * 4)
        highest = max(struct.unpack(f"<{info['indices']}I", self.model.indices))
        self.assertEqual(highest, info["vertices"] - 1)

    def test_every_button_can_be_turned_into_view(self):
        self.assertEqual(set(self.model.anchors), set(DEFAULT_KEYS))
        for slot, (point, normal) in self.model.anchors.items():
            camera = Camera(*view_of(normal))
            facing = sum(a * b for a, b in zip(normal, camera.offset()))
            self.assertGreater(facing, 0.55, slot)
            x, y = project(camera.matrix(1.2), point, 600, 500)
            self.assertTrue(0 < x < 600 and 0 < y < 500, slot)


if __name__ == "__main__":
    unittest.main()
