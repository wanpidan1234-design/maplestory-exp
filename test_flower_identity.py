"""Reject scenery that resembles the countdown shadow but lacks icon artwork."""
from pathlib import Path
import unittest

import cv2
import numpy as np

from flower_buff import FlowerVision
from image_assets import read_image

ROOT = Path(__file__).parent


class FlowerIdentityTests(unittest.TestCase):
    def test_reported_fragment_is_not_a_buff_at_any_search_scale(self):
        fragment = read_image(ROOT/'tests/fixtures/flower/false-scenery-fragment.png')
        frame = np.full((160, 800, 3), 80, np.uint8)
        h, w = fragment.shape[:2]
        for x, y in ((20, 0), (450, 75)):
            with self.subTest(position=(x, y)):
                frame[:] = 80
                frame[y:y+h, x:x+w] = fragment
                vision = FlowerVision()
                self.assertFalse(vision.read(frame).present)
                self.assertFalse(vision.read(frame, preferred_size=36).present)

    def test_real_icon_remains_detectable_beside_false_fragment(self):
        fragment = read_image(ROOT/'tests/fixtures/flower/false-scenery-fragment.png')
        icon = read_image(ROOT/'assets/holy-symbol-anchor.png')
        frame = np.full((160, 800, 3), 80, np.uint8)
        frame[70:70+fragment.shape[0], 400:400+fragment.shape[1]] = fragment
        for fraction in (.1, .2, .3, .5, 1):
            with self.subTest(fraction=fraction):
                shaded = cv2.resize(icon, (52, 52), interpolation=cv2.INTER_AREA)
                shaded[round(52*fraction):] = np.uint8(shaded[round(52*fraction):]*.4)
                frame[3:55, 700:752] = shaded
                found = FlowerVision().locate(frame)
                self.assertTrue(found.present)
                self.assertEqual(found.box, (700, 3, 52, 52))


if __name__ == '__main__':
    unittest.main()
