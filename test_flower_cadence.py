import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from flower_buff import FlowerReading
from flower_cadence import FlowerCadence
from flower_service import FlowerService


class FlowerCadenceTests(unittest.TestCase):
    def test_first_end_immediately_starts_fixed_two_minutes(self):
        cadence = FlowerCadence()
        self.assertEqual(cadence.normal_period(), 120)
        self.assertIsNone(cadence.snapshot(0))
        cadence.end(500)
        self.assertEqual(cadence.snapshot(500)['text'], '02:00')
        self.assertEqual(cadence.snapshot(501)['source'], 'fixed_120_seconds')
        self.assertEqual(cadence.snapshot(501)['samples'], 0)

    def test_forecast_is_frozen_and_reminders_do_not_roll_or_repeat(self):
        cadence = FlowerCadence()
        cadence.end(500)
        for at in (501, 550, 596):
            cadence.end(500)
            self.assertEqual(cadence.target, 620)
        fired = [at for at in (600, 600.1, 610, 610.1, 615, 615.1, 620, 740)
                 if cadence.check_due(at, True)]
        self.assertEqual(fired, [600, 610, 615])
        self.assertEqual(cadence.snapshot(623)['state'], 'overdue')
        self.assertEqual(cadence.snapshot(623)['text'], '00:03')
        self.assertEqual(cadence.target, 620)

    def test_late_read_emits_nearest_once_and_reset_clears_phase(self):
        cadence = FlowerCadence()
        cadence.end(0)
        self.assertFalse(cadence.check_due(100, False))
        self.assertTrue(cadence.check_due(116, True))
        self.assertEqual(cadence.last_threshold, 5)
        self.assertEqual(cadence.alerted, {20, 10, 5})
        cadence.reset_phase()
        self.assertIsNone(cadence.snapshot(117))
        self.assertEqual(cadence.normal_period(), 120)


class FlowerCadenceServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'flower-buff.json'
        self.service = FlowerService(self.path)
        self.service.music = True  # Audio behavior tests explicitly opt in.
        self.service.sound = Mock(error=None)
        self.service.active = True
        self.service.busy = True
        self.service.next_capture = float('inf')

    def feed(self, now, reading=None, error=None, recording=True):
        if reading is not None or error:
            self.service.results.put((self.service.epoch, now, reading, error))
        with patch('flower_service.time.monotonic', return_value=now), \
                patch('flower_service.time.time', return_value=1_700_000_000+now):
            self.service.poll(recording)
            return self.service.snapshot()

    def observed_and_ended(self):
        for start in (0, 117, 234, 351):
            for at in (start+1, start+2):
                self.feed(at, FlowerReading(True, minutes=1, frame_complete=True))
            self.feed(start+70, FlowerReading(True, seconds=50, frame_complete=True))
            self.feed(start+71, FlowerReading(True, seconds=49, frame_complete=True))
        self.assertEqual(self.service.cadence.normal_period(), 120)
        self.feed(472, FlowerReading(False, absence_confirmed=True))
        snap = self.feed(472.5, FlowerReading(False, absence_confirmed=True))
        self.assertEqual(snap['next_application']['state'], 'countdown')
        self.assertEqual(self.service.cadence.target, 591)
        self.service.sound.play.reset_mock()

    def test_real_clear_absence_drives_three_deduplicated_audio_alerts(self):
        self.observed_and_ended()
        for at, expected in ((571, 1), (571.5, 1), (581, 2), (586, 3), (591, 3)):
            snap = self.feed(at, FlowerReading(False, absence_confirmed=True))
            self.assertEqual(self.service.sound.play.call_count, expected)
        self.assertEqual(snap['last_alert_kind'], 'next_application')
        self.assertEqual(snap['next_application']['alerted_thresholds'], [20, 10, 5])
        self.assertEqual(snap['next_application']['state'], 'overdue')
        self.assertEqual(snap['state'], 'waiting')

    def seed_expiring_clock(self):
        self.feed(0, FlowerReading(True, seconds=30, frame_complete=True))
        self.feed(1, FlowerReading(True, seconds=29, frame_complete=True))
        self.service.sound.play.reset_mock()

    def test_expired_clock_under_cover_starts_forecast_without_claiming_actual_end(self):
        self.seed_expiring_clock()
        snap = self.feed(31, error='covered')
        self.assertEqual(snap['next_application']['seconds'], 119)
        self.assertEqual(snap['next_application']['trigger'], 'expired_clock')
        self.assertFalse(snap['absence_confirmed'])
        self.assertIsNone(snap['last_ended_at'])
        self.assertFalse(self.service.ended_path.exists())
        self.assertEqual(self.service.cadence.target, 150)
        for at, count in ((130,1),(130.1,1),(140,2),(145,3),(151,3),(268,3)):
            snap = self.feed(at, error='covered')
            self.assertEqual(self.service.sound.play.call_count, count)
            self.assertEqual(self.service.cadence.target, 150)
        self.assertEqual(snap['next_application']['state'], 'overdue')

    def test_later_clear_absence_keeps_forecast_target_and_audio_latches(self):
        self.seed_expiring_clock()
        self.feed(31, error='covered')
        self.feed(130, error='covered')
        self.feed(131, FlowerReading(False, absence_confirmed=True))
        snap = self.feed(131.5, FlowerReading(False, absence_confirmed=True))
        self.assertTrue(snap['absence_confirmed'])
        self.assertEqual(self.service.cadence.target, 150)
        self.assertEqual(snap['next_application']['alerted_thresholds'], [20])
        self.assertEqual(self.service.sound.play.call_count, 1)

    def test_expiry_forecast_cancels_on_new_minute_and_pause(self):
        for stop in ('minute', 'pause'):
            self.service.cadence.reset_phase()
            self.service.watch.unavailable()
            self.service.active = True
            self.seed_expiring_clock()
            self.feed(31, error='covered')
            if stop == 'minute':
                snap = self.feed(35, FlowerReading(True, minutes=1, score=.9,
                    fill_fraction=1, timer_confidence=.99, frame_complete=True))
            else:
                snap = self.feed(35, recording=False)
            self.assertIsNone(snap['next_application'])
            self.assertIsNone(self.service.cadence.target)

    def test_low_seconds_flash_does_not_restart_expiry_prediction(self):
        self.seed_expiring_clock()
        self.feed(31, error='covered')
        self.feed(40, FlowerReading(True, seconds=2, frame_complete=True))
        self.feed(41, FlowerReading(True, seconds=1, frame_complete=True))
        snap = self.feed(43, error='covered')
        self.assertEqual(self.service.cadence.target, 150)
        self.assertEqual(snap['next_application']['seconds'], 107)
        self.feed(44, FlowerReading(True,score=.9,frame_complete=True))
        self.feed(45, error='covered')
        self.assertEqual(self.service.cadence.target,150)

    def test_unknown_without_any_clock_does_not_start_a_forecast(self):
        self.assertIsNone(self.feed(100, error='covered')['next_application'])

    def test_expiry_only_forecast_draws_without_faking_ended_label(self):
        from ui_midnight import MidnightPanel
        view = MidnightPanel.__new__(MidnightPanel)
        view.canvas = Mock()
        view.flower_ended = 'ended'
        view.flower_prediction_label = 'prediction-label'
        view.flower_prediction = 'prediction-value'
        view.paint_flower(dict(enabled=True,state='waiting',absence_confirmed=False,
            last_ended_at=None,next_application=dict(label='预计下次',text='01:30')),True)
        view.canvas.itemconfigure.assert_any_call('flower-ended',state='hidden')
        view.canvas.itemconfigure.assert_any_call('flower-prediction',state='normal')
        view.canvas.itemconfigure.assert_any_call('prediction-value',text='01:30')

    def test_unconfirmed_bright_glimpse_cannot_hide_forecast_forever(self):
        self.seed_expiring_clock()
        self.feed(25, FlowerReading(True, score=.9, fill_fraction=.8, frame_complete=True))
        self.assertTrue(self.service.watch.timer_disputed)
        snap = self.feed(31, error='covered')
        self.assertEqual(snap['next_application']['seconds'], 119)
        self.assertFalse(snap['absence_confirmed'])
        self.assertIsNone(snap['last_ended_at'])
        self.feed(130, error='covered')
        self.service.sound.play.assert_not_called()

    def test_confirmed_visual_refresh_does_not_reuse_previous_clock(self):
        self.seed_expiring_clock()
        for at in (25, 25.25, 25.5):
            self.feed(at, FlowerReading(True, score=.9, fill_fraction=.8, frame_complete=True))
        self.assertEqual(self.service.watch.visual_source, 'confirmed_icon_refresh')
        self.assertIsNone(self.feed(150, error='covered')['next_application'])

    def test_ended_forecast_returns_after_transient_icon_then_cover(self):
        self.observed_and_ended()
        self.feed(571, FlowerReading(False, absence_confirmed=True))
        snap = self.feed(572, FlowerReading(True, score=.9, fill_fraction=1, frame_complete=True))
        self.assertIsNone(snap['next_application'])
        snap = self.feed(576, error='covered')
        self.assertEqual(snap['next_application']['seconds'], 15)
        self.assertEqual(self.service.cadence.target, 591)
        self.assertEqual(snap['next_application']['alerted_thresholds'], [20])
        self.feed(581, error='covered')
        self.assertEqual(self.service.sound.play.call_count, 1)

    def test_restart_keeps_fixed_period_without_reviving_old_forecast(self):
        self.observed_and_ended()
        with patch('flower_service.time.time', return_value=1_700_010_000):
            restored = FlowerService(self.path)
        self.addCleanup(restored.close)
        self.assertEqual(restored.cadence.normal_period(), 120)
        self.assertIsNone(restored.cadence.target)

    @patch('game_capture.game_geometry', return_value=dict(hwnd=7))
    def test_maintenance_migrates_old_period_and_preserves_end_and_consumed_alerts(self, geometry):
        self.service.active = None
        self.service.pending_forecast_restore = json.dumps(dict(created_at=1_700_000_140,
            ended_at=1_700_000_030,target_at=1_700_000_147,period=117,game_hwnd=7,alerted=[20,10]))
        snap = self.feed(141)
        self.assertEqual(snap['next_application']['seconds'],9)
        self.assertEqual(snap['next_application']['alerted_thresholds'],[20,10])
        self.assertIsNone(snap['last_ended_at'])
        self.assertFalse(snap['absence_confirmed'])
        self.feed(145)
        self.assertEqual(self.service.sound.play.call_count,1)
        self.assertIsNone(self.service.pending_forecast_restore)

    @patch('game_capture.game_geometry', return_value=dict(hwnd=7))
    def test_stale_or_different_game_maintenance_carry_is_rejected(self, geometry):
        for created, hwnd in ((1_700_000_000,7),(1_700_000_140,8)):
            self.service.active = None
            self.service.pending_forecast_restore = json.dumps(dict(created_at=created,
                ended_at=1_700_000_030,target_at=1_700_000_147,period=117,game_hwnd=hwnd,alerted=[]))
            self.assertIsNone(self.feed(141)['next_application'])

    def test_unknown_cover_and_stale_frames_cannot_trigger_forecast_music(self):
        self.observed_and_ended()
        self.feed(571)
        self.feed(581, error='covered')
        self.feed(586, FlowerReading(False))
        self.service.sound.play.assert_not_called()
        self.feed(587, FlowerReading(False, absence_confirmed=True))
        self.assertEqual(self.service.sound.play.call_count, 1)
        self.assertEqual(self.service.cadence.last_threshold, 5)

    def test_recast_cancels_prediction_before_new_timer_is_confirmed(self):
        self.observed_and_ended()
        snap = self.feed(560, FlowerReading(True, minutes=1, score=.9, fill_fraction=1,
                         timer_confidence=.96, frame_complete=True, hud_png='fresh'))
        self.assertIsNone(snap['next_application'])
        self.assertIsNone(self.service.cadence.target)
        self.feed(571)
        self.service.sound.play.assert_not_called()

    def test_expiry_flash_preserves_forecast_target_and_consumed_reminders(self):
        self.observed_and_ended()
        self.feed(571, FlowerReading(False, absence_confirmed=True))
        ended = self.service.watch.last_ended_at
        snap = self.feed(572, FlowerReading(True, score=.9, fill_fraction=1,
                                          frame_complete=True, hud_png='flash'))
        self.assertIsNone(snap['next_application'])
        self.feed(572.5, FlowerReading(False, absence_confirmed=True))
        snap = self.feed(573, FlowerReading(False, absence_confirmed=True))
        self.assertEqual(self.service.watch.last_ended_at, ended)
        self.assertEqual(self.service.cadence.target, 591)
        self.assertEqual(snap['next_application']['alerted_thresholds'], [20])
        self.assertEqual(self.service.sound.play.call_count, 1)
        self.feed(581, FlowerReading(False, absence_confirmed=True))
        self.assertEqual(self.service.sound.play.call_count, 2)

    def test_pause_clears_phase_and_music_switch_still_applies(self):
        self.observed_and_ended()
        self.service.music = False
        snap = self.feed(571, FlowerReading(False, absence_confirmed=True))
        self.assertEqual(snap['next_application']['last_alert_threshold'], 20)
        self.service.sound.play.assert_not_called()
        snap = self.feed(573, recording=False)
        self.assertIsNone(snap['next_application'])
        snap = self.feed(581, recording=True)
        self.assertIsNone(snap['next_application'])
        self.feed(582, FlowerReading(False, absence_confirmed=True))
        snap = self.feed(583, FlowerReading(False, absence_confirmed=True))
        self.assertIsNone(snap['next_application'])
        self.service.sound.play.assert_not_called()

    def test_old_cycle_files_are_ignored_and_never_rewritten(self):
        legacy = self.path.with_name('flower-cadence.json')
        for content in ('{"updated": 1700000500, "intervals": [117, 118, 116]}', '[]', 'broken'):
            legacy.write_text(content, encoding='utf-8')
            restored = FlowerService(self.path)
            self.addCleanup(restored.close)
            self.assertEqual(restored.cadence.normal_period(), 120)
            self.assertIsNone(restored.cadence.target)
            restored.cadence.end(500)
            self.assertEqual(restored.cadence.target, 620)
            self.assertEqual(legacy.read_text(encoding='utf-8'), content)

    def test_first_buff_expiry_requires_no_history_or_cycle_file(self):
        self.seed_expiring_clock()
        snap = self.feed(30, error='covered')
        self.assertEqual(snap['next_application']['text'], '02:00')
        self.assertEqual(snap['normal_cycle_seconds'], 120)
        self.assertEqual(snap['normal_cycle_samples'], 0)
        self.assertFalse(self.path.with_name('flower-cadence.json').exists())

    def test_original_slot_forecast_hides_when_buff_returns(self):
        from ui_midnight import MidnightPanel
        view = MidnightPanel.__new__(MidnightPanel)
        view.canvas = Mock()
        view.flower_ended = 'ended'
        view.flower_prediction_label = 'prediction-label'
        view.flower_prediction = 'prediction-value'
        buff = dict(enabled=True, state='waiting', absence_confirmed=True,
                    last_ended_at=123, last_ended_elapsed_text='00:12',
                    next_application=dict(label='预计下次', text='01:45'))
        view.paint_flower(buff, True)
        view.canvas.itemconfigure.assert_any_call('flower-prediction', state='normal')
        view.canvas.itemconfigure.assert_any_call('prediction-value', text='01:45')
        view.paint_flower(buff, False)
        view.canvas.itemconfigure.assert_any_call('flower-prediction', state='hidden')


if __name__ == '__main__':
    unittest.main()
