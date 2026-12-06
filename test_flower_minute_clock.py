"""No blank timer after a clear minute read; approximation never becomes fact."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from flower_buff import FlowerReading, FlowerWatch
from flower_service import FlowerService


def minute(**changes):
    values = dict(present=True, minutes=1, score=.92, frame_complete=True,
                  fill_fraction=.75, timer_confidence=.98)
    return FlowerReading(**dict(values, **changes))


class MinuteClockTests(unittest.TestCase):
    def test_clear_minute_then_cover_displays_and_alerts_one_fixed_estimate(self):
        watch = FlowerWatch()
        watch.observe(minute(), 0)
        self.assertEqual(watch.deadline, 90)
        fired = []
        for t in range(1, 121):
            watch.occluded()
            snap = watch.snapshot(t)
            if t < 90:
                self.assertIsNotNone(snap.get('timer_label'))
                self.assertEqual(snap['remaining_seconds'], 90-t)
                self.assertEqual(snap['confidence']['source'], 'minute_clock')
                self.assertEqual(snap['confidence']['timer'], 'low')
            if watch.check_due(t):
                fired.append((t, watch.last_alert_threshold))
            self.assertFalse(watch.check_due(t))
        self.assertEqual(fired, [(70, 20), (80, 10), (85, 5)])
        self.assertEqual(watch.deadline, 90)

    def test_uncertain_or_clipped_minute_cannot_start_approximate_audio(self):
        for changes in ({'score': .8}, {'frame_complete': False}, {'timer_confidence': .9},
                        {'fill_fraction': .1}, {'fill_fraction': float('nan')}):
            with self.subTest(changes=changes):
                watch = FlowerWatch()
                watch.observe(minute(**changes), 0)
                watch.observe(minute(**changes), .5)
                watch.occluded()
                self.assertFalse(any(watch.check_due(t) for t in range(1, 150)))

    def test_seconds_calibration_keeps_consumed_alerts_and_removes_approximate_mark(self):
        watch = FlowerWatch()
        watch.observe(minute(), 0)
        watch.occluded()
        self.assertTrue(watch.check_due(70))
        watch.observe(FlowerReading(True, 25), 75)
        watch.observe(FlowerReading(True, 24), 76)
        watch.occluded()
        snap = watch.snapshot(77)
        self.assertEqual(snap['seconds'], 23)
        self.assertFalse(snap['timer_approximate'])
        self.assertNotIn('timer_label', snap)
        self.assertFalse(watch.check_due(80))
        self.assertTrue(watch.check_due(90))
        self.assertTrue(watch.check_due(95))

    def test_pause_and_clear_absence_cancel_estimated_audio(self):
        for stop in ('pause', 'absence'):
            watch = FlowerWatch()
            watch.observe(minute(), 0)
            if stop == 'pause':
                watch.unavailable()
            else:
                watch.observe(FlowerReading(False, absence_confirmed=True), 4)
                watch.observe(FlowerReading(False, absence_confirmed=True), 4.5)
            self.assertFalse(any(watch.check_due(t) for t in range(5, 130)))

    def test_fresh_artwork_without_readable_digits_does_not_erase_seconds(self):
        with tempfile.TemporaryDirectory() as directory, patch('flower_service.threading.Thread'):
            service = FlowerService(Path(directory)/'flower.json')
            service.active = True
            service.sound = Mock()
            service.watch.observe(FlowerReading(True, 40), 0)
            service.watch.observe(FlowerReading(True, 39), 1)
            service.results.put((service.epoch, 2, FlowerReading(True, score=.9,
                frame_complete=True, fill_fraction=.25, hud_png='clear-art-no-digits'), None))
            with patch('flower_service.time.monotonic', return_value=2):
                service.poll(True)
                snap = service.snapshot()
            self.assertEqual(snap['seconds'], 38)
            self.assertIsNone(snap['hud_png'])
            self.assertEqual(snap['hud_reference']['png'], 'clear-art-no-digits')
            service.close()

    def test_estimated_label_is_rendered_in_existing_timer_position(self):
        from ui_midnight import MidnightPanel
        view = MidnightPanel.__new__(MidnightPanel)
        view.canvas = Mock()
        view.flower_ended = Mock()
        view.scale = 1
        view.flower_images = {True: 'active', False: 'inactive'}
        view.flower_icon, view.flower_timer = 'icon', 'timer'
        view.flower_outline = ['outline']
        view.paint_flower(dict(enabled=True, state='soon', seconds=19, minutes=None,
                              timer_label='19'), True)
        view.canvas.itemconfigure.assert_any_call('timer', text='19')


if __name__ == '__main__':
    unittest.main()
