"""Occlusion keeps the last verified visual frame without a frozen timer."""
import base64
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from flower_buff import FlowerReading
from flower_service import FlowerService
from ui_midnight import MidnightPanel, flower_timer_background


class OcclusionStyleTests(unittest.TestCase):
    def test_background_preserves_frame_and_art_outside_digit_region(self):
        # A connected yellow digit with a black stroke at the bottom-left.
        image = Image.new('RGB', (60,60), '#234567')
        from PIL import ImageDraw
        draw = ImageDraw.Draw(image)
        draw.rectangle((0,0,59,59),outline='white',width=2)
        draw.rectangle((4,41,12,55),fill='#ffe000',outline='black')
        result = flower_timer_background(image, dict(box=(2,3,52,52),hud_box=(0,0,60,60)),
                                         Image.new('RGB',(56,56),'#88aacc'))
        before, after = np.array(image), np.array(result)
        self.assertTrue(np.array_equal(before[:39],after[:39]))
        self.assertTrue(np.array_equal(before[:,30:],after[:,30:]))
        self.assertTrue(np.array_equal(before[-2:],after[-2:]))
        self.assertFalse(np.any(np.all(after[42:55,5:12] == (255,224,0),axis=2)))

    @patch('flower_service.threading.Thread')
    def test_reference_survives_cover_but_not_end_pause_or_disabled(self, thread):
        with tempfile.TemporaryDirectory() as directory:
            service = FlowerService(Path(directory)/'flower.json')
            service.sound = Mock()
            service.active = True
            for now, sec in ((10,30),(11,29)):
                service.results.put((service.epoch,now,FlowerReading(True,sec,hud_png='good',
                                    frame_complete=True,box=(2,3,52,52),hud_box=(0,0,60,60)),None))
                with patch('flower_service.time.monotonic',return_value=now):
                    service.poll(True)
            for now in (15,20):
                service.results.put((service.epoch,now,None,'covered'))
                with patch('flower_service.time.monotonic',return_value=now):
                    service.poll(True)
                    snap=service.snapshot()
                self.assertIsNone(snap['hud_png'])
                self.assertEqual(snap['hud_reference']['png'],'good')
                self.assertEqual(snap['seconds'],40-now)
            with patch('flower_service.time.monotonic',return_value=41):
                self.assertIsNone(service.snapshot()['hud_reference'])
            service.hud_reference=FlowerReading(True,hud_png='stale')
            with patch('flower_service.time.monotonic',return_value=42):
                service.poll(False)
                self.assertIsNone(service.snapshot()['hud_reference'])
            service.hud_reference=FlowerReading(True,hud_png='stale')
            service.configure(False,True,15)
            self.assertIsNone(service.hud_reference)
            service.close()

    @patch('flower_service.threading.Thread')
    def test_minute_reference_survives_coarse_expiry_and_recovers_live_pixels(self, thread):
        with tempfile.TemporaryDirectory() as directory:
            service = FlowerService(Path(directory)/'flower.json')
            service.sound = Mock()
            service.active = True
            for now in (1, 2):
                service.results.put((service.epoch, now, FlowerReading(
                    True, minutes=1, fill_fraction=.5, hud_png='minute',
                    frame_complete=True), None))
                with patch('flower_service.time.monotonic', return_value=now):
                    service.poll(True)
            for now in (10, 63, 90):
                service.results.put((service.epoch, now, None, 'covered'))
                with patch('flower_service.time.monotonic', return_value=now):
                    service.poll(True)
                    snap = service.snapshot()
                self.assertEqual(snap['hud_reference']['png'], 'minute')
                self.assertIsNone(snap['seconds'])
                self.assertFalse(snap['absence_confirmed'])
            service.sound.play.assert_not_called()
            for now, seconds in ((91, 25), (92, 24)):
                service.results.put((service.epoch, now, FlowerReading(
                    True, seconds, hud_png='seconds', frame_complete=True), None))
                with patch('flower_service.time.monotonic', return_value=now):
                    service.poll(True)
                    snap = service.snapshot()
            self.assertEqual(snap['hud_png'], 'seconds')
            self.assertEqual(snap['seconds'], 24)
            with patch('flower_service.time.monotonic', return_value=93):
                service.poll(False)
                self.assertIsNone(service.snapshot()['hud_reference'])
            service.close()

    @patch('flower_service.threading.Thread')
    def test_single_clear_new_minute_keeps_its_real_image_across_long_cover(self, thread):
        with tempfile.TemporaryDirectory() as directory:
            service = FlowerService(Path(directory)/'flower.json')
            service.sound = Mock()
            service.active = True
            for now, seconds in ((1, 4), (2, 3)):
                service.results.put((service.epoch, now, FlowerReading(
                    True, seconds, fill_fraction=.1, frame_complete=True, hud_png='old'), None))
                with patch('flower_service.time.monotonic', return_value=now):
                    service.poll(True)
            service.sound.play.reset_mock()
            service.results.put((service.epoch, 3, FlowerReading(True, minutes=1,
                score=.9, fill_fraction=1, frame_complete=True, timer_confidence=.96, hud_png='new'), None))
            with patch('flower_service.time.monotonic', return_value=3):
                service.poll(True)
            for now in (8, 20, 70):
                service.results.put((service.epoch, now, None, 'covered'))
                with patch('flower_service.time.monotonic', return_value=now):
                    service.poll(True)
                    snap = service.snapshot()
                self.assertEqual(snap['hud_reference']['png'], 'new')
                self.assertEqual(snap['seconds'], 52 if now == 70 else None)
                self.assertTrue(snap['timer_label'].isdigit())
                self.assertIsNone(snap['last_ended_at'])
            service.sound.play.assert_not_called()
            with patch('flower_service.time.monotonic', return_value=124):
                self.assertIsNone(service.snapshot()['hud_reference'])
            service.close()

    @patch('flower_service.threading.Thread')
    def test_clipped_or_rejected_image_does_not_replace_reference(self, thread):
        with tempfile.TemporaryDirectory() as directory:
            service = FlowerService(Path(directory)/'flower.json')
            service.active = True
            service.hud_reference = FlowerReading(True,hud_png='clean')
            service.results.put((service.epoch,10,FlowerReading(True,1,hud_png='covered',
                                 frame_complete=False),None))
            with patch('flower_service.time.monotonic',return_value=10):
                service.poll(True)
            self.assertEqual(service.hud_reference.hud_png,'clean')
            service.close()

    def test_same_physical_image_bounds_and_timer_advances(self):
        view = MidnightPanel.__new__(MidnightPanel)
        view.canvas = Mock()
        view.scale=1.5
        view.flower_hud_key=view.flower_reference_key=None
        view.flower_icon,view.flower_timer,view.flower_ended='icon','timer','ending'
        view.flower_outline=['o1','o2','o3','o4']
        view.flower_anchor=Image.new('RGB',(56,56))
        image=Image.new('RGB',(60,60))
        encoded=io.BytesIO(); image.save(encoded,format='PNG')
        png=base64.b64encode(encoded.getvalue()).decode('ascii')
        photo=Mock(); photo.width.return_value=60; photo.height.return_value=60
        reference=dict(png=png,box=(2,3,52,52),hud_box=(0,0,60,60),seconds=30,minutes=None)
        with patch('ui_midnight.ImageTk.PhotoImage',return_value=photo):
            view.paint_flower(dict(enabled=True,state='active',hud_png=png),True)
            initial=[c for c in view.canvas.coords.call_args_list if c.args[0]=='icon'][-1]
            for sec in (29,28):
                view.paint_flower(dict(enabled=True,state='active',hud_reference=reference,
                                      seconds=sec,minutes=None,remaining_seconds=sec),True)
                view.canvas.itemconfigure.assert_any_call('timer',text=str(sec))
                self.assertEqual(initial,[c for c in view.canvas.coords.call_args_list if c.args[0]=='icon'][-1])


if __name__ == '__main__':
    unittest.main()
