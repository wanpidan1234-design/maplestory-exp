"""Last completed buff: evidence, lifecycle and persistent wall-clock time."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from flower_buff import FlowerReading, FlowerWatch
from flower_service import FlowerService


class FlowerEndingTests(unittest.TestCase):
    def test_original_slot_only_when_no_recast_is_confirmed(self):
        from ui_midnight import MidnightPanel
        for state, enabled, running, absence, stamp, visible in (
                ('waiting', True, True, True, 123, True),
                ('waiting', True, True, False, 123, False),
                ('waiting', True, True, True, None, False),
                ('waiting', True, False, True, 123, False),
                ('waiting', False, True, True, 123, False)):
            view = MidnightPanel.__new__(MidnightPanel)
            view.canvas = Mock()
            view.flower_ended = 'ended-time'
            view.paint_flower(dict(state=state, enabled=enabled, absence_confirmed=absence,
                                   last_ended_at=stamp, last_ended_text='10-17 12:34:56',
                                   last_ended_elapsed_text='00:12'), running)
            view.canvas.itemconfigure.assert_any_call('flower-ended', state='normal' if visible else 'hidden')
            if visible:
                view.canvas.itemconfigure.assert_any_call('ended-time', text='00:12')

    def test_elapsed_updates_each_second_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'flower-buff.json'
            service = FlowerService(path)
            self.assertIsNone(service.snapshot()['last_ended_elapsed_seconds'])
            service.last_ended_at = 1_700_000_000
            service.last_ended_source = 'confirmed_absence'
            service._save_ending()
            for elapsed, expected in ((12, '00:12'), (13, '00:13'), (60, '01:00'),
                                      (3600, '01:00:00'), (86401, '24:00:01'), (-1, '00:00')):
                with patch('flower_service.time.time', return_value=1_700_000_000+elapsed):
                    self.assertEqual(service.snapshot()['last_ended_elapsed_text'], expected)
            again = FlowerService(path)
            with patch('flower_service.time.time', return_value=1_700_000_025):
                self.assertEqual(again.snapshot()['last_ended_elapsed_text'], '00:25')

    def known(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, seconds=3), 10)
        watch.observe(FlowerReading(True, seconds=2), 11)
        return watch

    def absent(self, watch, at):
        watch.observe(FlowerReading(False, absence_confirmed=True), at)
        watch.observe(FlowerReading(False, absence_confirmed=True), at+.5)

    def test_natural_end_uses_deadline_once(self):
        watch = self.known()
        self.absent(watch, 14)
        self.assertEqual(watch.last_ended_at, 13)
        self.assertEqual(watch.last_ended_source, 'confirmed_seconds')
        self.absent(watch, 17)
        self.assertEqual(watch.last_ended_at, 13)

    def test_expiry_flashes_do_not_restart_the_same_ending(self):
        watch = self.known()
        self.absent(watch, 14)
        for now in (16, 19, 22):
            watch.observe(FlowerReading(True, score=.89, fill_fraction=1,
                                       frame_complete=True), now)
            self.absent(watch, now+.5)
            self.assertEqual(watch.last_ended_at, 13)
        # A clear new minute is a new application, even if cancelled early.
        watch.observe(FlowerReading(True, minutes=1, score=.9, fill_fraction=1,
                                   timer_confidence=.96, frame_complete=True), 25)
        self.absent(watch, 26)
        self.assertEqual(watch.last_ended_at, 26)

    def test_new_visual_round_can_rearm_ending_without_ocr(self):
        watch = self.known()
        self.absent(watch, 14)
        for now in (20, 20.25, 20.5):
            watch.observe(FlowerReading(True, score=.9, fill_fraction=.95,
                                       frame_complete=True), now)
        self.absent(watch, 22)
        self.assertEqual(watch.last_ended_at, 22)
        self.assertEqual(watch.last_ended_source, 'confirmed_absence')

    def test_low_timer_flash_after_end_cannot_repeat_expiry_music(self):
        watch = self.known()
        self.absent(watch, 14)
        self.assertFalse(watch.observe(FlowerReading(True, seconds=2, frame_complete=True), 16))
        self.assertFalse(watch.observe(FlowerReading(True, seconds=1, frame_complete=True), 17))
        self.assertFalse(watch.check_due(17.5))
        self.absent(watch, 18)
        self.assertEqual(watch.last_ended_at, 13)

    def test_early_removal_uses_first_clear_absence(self):
        watch = self.known()
        self.absent(watch, 11.5)
        self.assertEqual(watch.last_ended_at, 11.5)
        self.assertEqual(watch.last_ended_source, 'confirmed_absence')

    def test_unreadable_timer_still_records_clear_end(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True), 10)
        self.absent(watch, 12)
        self.assertEqual(watch.last_ended_at, 12)

    def test_no_history_for_unknown_pause_occlusion_or_recast(self):
        watch = FlowerWatch()
        self.absent(watch, 10)
        self.assertIsNone(watch.last_ended_at)
        watch = self.known()
        watch.occluded()
        watch.snapshot(20)
        self.assertIsNone(watch.last_ended_at)
        watch.observe(FlowerReading(True, minutes=1), 21)
        watch.observe(FlowerReading(True, minutes=1), 22)
        self.assertIsNone(watch.last_ended_at)
        watch.unavailable()
        self.absent(watch, 23)
        self.assertIsNone(watch.last_ended_at)

    def test_new_buff_and_pause_preserve_previous_ending(self):
        watch = self.known()
        self.absent(watch, 14)
        watch.observe(FlowerReading(True, minutes=1), 20)
        watch.unavailable()
        self.assertEqual(watch.last_ended_at, 13)

    def test_restart_persists_wall_time_and_beijing_date(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'flower-buff.json'
            service = FlowerService(path)
            service.watch = self.known()
            self.absent(service.watch, 14)
            with patch('flower_service.time.time', return_value=1_700_000_000):
                service._remember_ending(15)
            stamp = service.snapshot()['last_ended_at']
            self.assertEqual(stamp, 1_699_999_998)
            restored = FlowerService(path)
            self.assertEqual(restored.snapshot()['last_ended_at'], stamp)
            self.assertEqual(restored.snapshot()['last_ended_text'], '11-15 06:13:18')

    def test_corrupt_history_is_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'flower-buff.json'
            for value in ('broken', json.dumps({'timestamp': float('nan')}), '[]'):
                path.with_name('flower-last-ended.json').write_text(value, encoding='utf-8')
                self.assertEqual(FlowerService(path).snapshot()['last_ended_text'], '暂无记录')

    def test_save_failure_keeps_current_session_record(self):
        with tempfile.TemporaryDirectory() as directory:
            service = FlowerService(Path(directory)/'flower-buff.json')
            service.watch = self.known()
            self.absent(service.watch, 14)
            with patch.object(Path, 'write_text', side_effect=OSError('disk')):
                service._remember_ending(15)
            self.assertIsNotNone(service.snapshot()['last_ended_at'])
            self.assertIsNotNone(service.snapshot()['ended_save_error'])


if __name__ == '__main__':
    unittest.main()
