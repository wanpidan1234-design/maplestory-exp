"""Confirmed clock reminders survive cover; invalid evidence cannot rearm them."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from flower_buff import FlowerReading, FlowerWatch
from flower_service import FlowerService


class TimedCoverTests(unittest.TestCase):
    def clock(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 40), 0)
        watch.observe(FlowerReading(True, 39), 1)
        return watch

    def test_long_cover_fires_each_threshold_once_and_never_extends_deadline(self):
        for external in (False, True):
            with self.subTest(external=external):
                watch = self.clock()
                fired = []
                for step in range(40, 1401):
                    now = step/20
                    if external:
                        watch.occluded()
                    if watch.check_due(now):
                        fired.append((now, watch.last_alert_threshold))
                self.assertEqual(fired, [(20, 20), (30, 10), (35, 5)])
                self.assertEqual(watch.deadline, 40)

    def test_suspected_recast_then_cover_does_not_ring_old_clock(self):
        watch = self.clock()
        watch.observe(FlowerReading(True, 55), 19)
        watch.occluded()
        self.assertFalse(watch.check_due(20))
        self.assertFalse(watch.check_due(30))
        watch.observe(FlowerReading(True, 44), 31)
        watch.observe(FlowerReading(True, 43), 32)
        self.assertTrue(watch.check_due(55))

    def test_minutes_alone_and_clear_absence_never_ring_under_cover(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, minutes=1), 0)
        watch.observe(FlowerReading(True, minutes=1), 1)
        watch.occluded()
        self.assertFalse(any(watch.check_due(t) for t in range(2, 160)))
        watch = self.clock()
        watch.observe(FlowerReading(False, absence_confirmed=True), 10)
        watch.observe(FlowerReading(False, absence_confirmed=True), 10.5)
        watch.occluded()
        self.assertFalse(any(watch.check_due(t) for t in range(11, 50)))

    def test_service_covered_audio_and_pause(self):
        with tempfile.TemporaryDirectory() as directory, patch('flower_service.threading.Thread'):
            service = FlowerService(Path(directory)/'flower.json')
            service.music = True
            service.active = True
            service.watch = self.clock()
            service.sound = Mock()
            for now in (2, 20, 20.05, 30, 30.05, 35, 35.05, 40, 70):
                service.results.put((service.epoch, now, None, '花 Buff 被其他窗口遮挡'))
                with patch('flower_service.time.monotonic', return_value=now):
                    service.poll(True)
            self.assertEqual(service.sound.play.call_count, 3)
            service.watch = self.clock()
            with patch('flower_service.time.monotonic', return_value=19):
                service.poll(False)
            with patch('flower_service.time.monotonic', return_value=20):
                service.poll(True)
            self.assertEqual(service.sound.play.call_count, 3)
            service.close()

    def test_missing_or_minimized_game_cancels_old_reminder(self):
        for error in ('未找到冒险岛怀旧服窗口', '游戏已最小化，请恢复窗口',
                      '游戏窗口已变化，重新识别花'):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as directory, \
                    patch('flower_service.threading.Thread'):
                service = FlowerService(Path(directory)/'flower.json')
                service.active = True
                service.watch = self.clock()
                service.sound = Mock()
                service.results.put((service.epoch, 20, None, error))
                with patch('flower_service.time.monotonic', return_value=20):
                    service.poll(True)
                service.sound.play.assert_not_called()
                self.assertIsNone(service.watch.deadline)
                service.close()

    def test_fast_scheduler_keeps_one_worker_and_rejects_old_results(self):
        with tempfile.TemporaryDirectory() as directory, patch('flower_service.threading.Thread') as worker:
            service = FlowerService(Path(directory)/'flower.json')
            for now in (0, .01, .02, .03):
                with patch('flower_service.time.monotonic', return_value=now):
                    service.poll(True)
                if now in (0, .02):
                    service.results.put((service.epoch, now, FlowerReading(False), None))
            self.assertEqual(worker.call_count, 2)
            for now in (.04, .05, .06):
                with patch('flower_service.time.monotonic', return_value=now):
                    service.poll(True)
            self.assertEqual(worker.call_count, 3)
            service.close()


if __name__ == '__main__':
    unittest.main()
