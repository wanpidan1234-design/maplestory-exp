"""Brief HUD exposure can be recovered across occlusion without trusting stale digits."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from flower_buff import FlowerReading, FlowerVision, FlowerWatch
from flower_service import FlowerService


def seconds(value, **changes):
    return FlowerReading(**dict(dict(present=True, seconds=value, score=.93,
        timer_confidence=.999, frame_complete=True, fill_fraction=value/120), **changes))


class GlimpseTests(unittest.TestCase):
    def test_separate_clear_glimpses_confirm_clock_despite_cover_between_them(self):
        watch = FlowerWatch()
        watch.observe(seconds(47), 1)
        self.assertIsNone(watch.deadline)
        for t in (1.02, 2, 3, 4, 5):
            watch.observe(FlowerReading(False), t)
        watch.observe(seconds(42), 6)
        watch.occluded()
        self.assertEqual(watch.snapshot(8)['seconds'], 40)
        self.assertEqual(watch.snapshot(8)['confidence']['source'], 'confirmed_seconds')

    def test_external_cover_also_preserves_candidate_but_pause_and_minutes_do_not(self):
        for stop in ('cover', 'pause', 'minute'):
            with self.subTest(stop=stop):
                watch = FlowerWatch()
                watch.observe(seconds(47), 1)
                if stop == 'cover':
                    watch.occluded()
                elif stop == 'pause':
                    watch.unavailable()
                else:
                    watch.observe(FlowerReading(True, minutes=1), 2)
                    watch.occluded()
                watch.observe(seconds(42), 6)
                if stop == 'cover':
                    self.assertEqual(watch.deadline, 48)
                else:
                    self.assertIsNone(watch.deadline)

    def test_frozen_inconsistent_old_and_weak_candidates_do_not_confirm(self):
        for start, finish, gap in ((seconds(47),seconds(47),5),
                                   (seconds(47),seconds(30),5),
                                   (seconds(47),seconds(40),7),
                                   (seconds(47, timer_confidence=.95),seconds(42),5),
                                   (seconds(47),seconds(42, frame_complete=False),5)):
            with self.subTest(start=start,finish=finish,gap=gap):
                watch = FlowerWatch()
                watch.observe(start, 1)
                watch.occluded()
                watch.observe(finish, 1+gap)
                self.assertIsNone(watch.deadline)

    def test_fast_scale_search_keeps_same_real_reading_when_slot_moves(self):
        from image_assets import read_image
        source = read_image(Path(__file__).parent/'assets/holy-symbol-anchor.png')
        vision = FlowerVision(recognizer=Mock())
        for x in (200,800):
            frame = np.zeros((160,1400,3), dtype=np.uint8)
            frame[3:59,x:x+56] = cv2.resize(source,(56,56))
            full = vision.locate(frame)
            fast = vision.locate(frame, full.box[2])
            self.assertEqual(full.box,fast.box)
            self.assertEqual(full.score,fast.score)

    @patch('game_capture.game_geometry')
    @patch('flower_service.flower_pixels_visible', return_value=True)
    @patch('mss.mss')
    def test_service_uses_known_scale_and_periodically_rechecks_all_sizes(self, capture, visible, geometry):
        geometry.return_value = dict(hwnd=7,dpi=144,client=dict(left=0,top=0,width=2560,height=1440))
        capture.return_value.__enter__.return_value.grab.return_value = np.zeros((160,1400,4),dtype=np.uint8)
        with tempfile.TemporaryDirectory() as directory:
            service = FlowerService(Path(directory)/'flower.json')
            service.vision = Mock()
            service.vision.read.return_value = seconds(40,box=(1000,3,52,52),hud_box=(998,0,60,60))
            for t in (1,1.02,1.6):
                with patch('flower_service.time.monotonic',return_value=t):
                    service._capture(0)
                service.results.get_nowait()
            calls = service.vision.read.call_args_list
            self.assertEqual(calls[0].kwargs,{})
            self.assertEqual(calls[1].kwargs,dict(preferred_size=52))
            self.assertEqual(calls[2].kwargs,{})
            service.close()


if __name__ == '__main__':
    unittest.main()
