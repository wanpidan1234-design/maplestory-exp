import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from flower_buff import FlowerReading
from flower_service import FlowerService


class FlowerSoundSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'flower.json'

    def service(self):
        service = FlowerService(self.path)
        service.sound = Mock(error=None)
        service.active = True
        service.busy = True
        self.addCleanup(service.close)
        return service

    def test_default_and_legacy_missing_music_are_silent(self):
        for content in (None, '{}', '[]', '{broken', '{"voice": true}'):
            with self.subTest(content=content):
                if content is not None:
                    self.path.write_text(content, encoding='utf-8')
                service = self.service()
                self.assertFalse(service.music)
                self.assertTrue(service.enabled)

    def test_choice_persists_both_ways(self):
        service = self.service()
        for music in (True, False):
            service.configure(True, music, 20)
            self.assertEqual(self.service().music, music)

    def test_sound_toggle_preserves_clock_and_does_not_replay_muted_alert(self):
        service = self.service()
        service.watch.observe(FlowerReading(True, 40), 0)
        service.watch.observe(FlowerReading(True, 39), 1)
        with patch('flower_service.time.monotonic', return_value=20):
            service.poll(True)
            before = service.snapshot()['seconds']
            service.configure(True, True, 20)
            self.assertEqual(service.snapshot()['seconds'], before)
            service.poll(True)
        service.sound.play.assert_not_called()
        with patch('flower_service.time.monotonic', return_value=30):
            service.poll(True)
        service.sound.play.assert_called_once()
        service.configure(True, False, 20)
        service.sound.close.assert_called()
        with patch('flower_service.time.monotonic', return_value=35):
            service.poll(True)
        service.sound.play.assert_called_once()

    def test_sound_toggle_preserves_forecast_and_consumed_thresholds(self):
        service = self.service()
        service.cadence.end(0)
        service.cadence.check_due(100, True)
        before = service.cadence.snapshot(101)
        epoch = service.epoch
        for music in (True, False):
            service.configure(True, music, 20)
            self.assertEqual(service.cadence.snapshot(101), before)
            self.assertEqual(service.epoch, epoch)

    def test_failed_save_keeps_applied_choice(self):
        service = self.service()
        with patch.object(Path, 'replace', side_effect=OSError('read only')):
            with self.assertRaises(OSError):
                service.configure(True, True, 20)
        self.assertFalse(service.music)


if __name__ == '__main__':
    unittest.main()
