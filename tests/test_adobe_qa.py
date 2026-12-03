import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import adobe_qa as qa


class FrameQaHelperTests(unittest.TestCase):
    def frame(self, w, h, boxes):
        data = bytearray(w * h * 4)
        for x0, x1, y0, y1 in boxes:
            for y in range(y0, y1):
                for x in range(x0, x1):
                    data[(y * w + x) * 4 + 3] = 255
        return bytes(data)

    def test_alpha_extent_measures_visible_width(self):
        frame = self.frame(40, 10, [(5, 15, 2, 6)])
        self.assertEqual(qa.alpha_extent(frame, 40, 10, 0, 10), (5, 14))
        self.assertIsNone(qa.alpha_extent(frame, 40, 10, 7, 10))

    def test_best_shift_follows_the_peak(self):
        a = [9] * 20 + [3] + [9] * 19
        b = [9] * 24 + [3] + [9] * 15
        self.assertEqual(qa.best_shift(a, b), 4)

    def test_refuses_recipes_without_a_check(self):
        self.assertEqual(set(qa.CHECKS), set(qa.adobe_ae.craft.CRAFT))
        self.assertEqual(set(qa.COMPOSITE_CHECKS), set(qa.adobe_ae.composite.COMPOSITE))


if __name__ == '__main__':
    unittest.main()
