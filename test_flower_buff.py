"""Reminder lifecycle, stale-frame rejection and icon movement regressions."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from flower_buff import FlowerReading, FlowerVision, FlowerWatch
from flower_service import FlowerService, FlowerSound, flower_pixels_visible
from image_assets import read_image


class FlowerWatchTests(unittest.TestCase):
    @staticmethod
    def fading_watch():
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 4, fill_fraction=.1, frame_complete=True), 1)
        watch.observe(FlowerReading(True, 3, fill_fraction=.1, frame_complete=True), 2)
        return watch

    def test_complete_minute_glimpse_keeps_approximate_clock_through_cover(self):
        watch = self.fading_watch()
        watch.observe(FlowerReading(True, minutes=1, score=.9, fill_fraction=1,
                                   frame_complete=True, timer_confidence=.96), 3)
        fired = []
        for now in (4, 7, 20, 65, 102, 112, 117, 122):
            watch.occluded('covered')
            snap = watch.snapshot(now)
            self.assertIn(snap['state'], ('active', 'soon'))
            self.assertTrue(snap['timer_approximate'])
            self.assertTrue(snap['timer_label'].isdigit())
            if watch.check_due(now):
                fired.append(watch.last_alert_threshold)
        self.assertEqual(fired, [20, 10, 5])
        self.assertEqual(watch.snapshot(123)['state'], 'waiting')

    def test_confirmed_bright_recast_has_fixed_presence_bound_without_new_clock(self):
        watch = self.fading_watch()
        for now in (3, 3.25, 3.5):
            watch.observe(FlowerReading(True, score=.9, fill_fraction=.95,
                                       frame_complete=True), now)
        watch.occluded('covered')
        for now in (7, 20, 70, 122):
            snap = watch.snapshot(now)
            self.assertEqual(snap['state'], 'active')
            self.assertIsNone(snap['seconds'])
            self.assertFalse(watch.check_due(now))
        # Repeated bright pixels do not grant a fresh full interval each time.
        for now in (100, 100.25, 100.5):
            watch.observe(FlowerReading(True, score=.9, fill_fraction=.95,
                                       frame_complete=True), now)
        watch.occluded('covered')
        self.assertEqual(watch.snapshot(124)['state'], 'waiting')

    def test_visual_recast_needs_complete_strong_stable_evidence_over_time(self):
        for times, score, fraction, complete in (
            ((3, 3.1, 3.2), .9, .95, True),
            ((3, 3.25), .9, .95, True),
            ((3, 3.25, 3.5), .83, .95, True),
            ((3, 3.25, 3.5), .9, .1, True),
            ((3, 3.25, 3.5), .9, .95, False),
            ((3, 3.25, 3.5), .9, float('nan'), True),
        ):
            with self.subTest(times=times, score=score, fraction=fraction, complete=complete):
                watch = self.fading_watch()
                for now in times:
                    watch.observe(FlowerReading(True, score=score, fill_fraction=fraction,
                                               frame_complete=complete), now)
                watch.occluded('covered')
                self.assertEqual(watch.snapshot(8)['state'], 'waiting')

    def test_partial_frame_interrupts_visual_recast_consensus(self):
        watch = self.fading_watch()
        for now in (3, 3.25):
            watch.observe(FlowerReading(True, score=.9, fill_fraction=.95, frame_complete=True), now)
        watch.observe(FlowerReading(True, score=.9, fill_fraction=.95, frame_complete=False), 3.4)
        watch.observe(FlowerReading(True, score=.9, fill_fraction=.95, frame_complete=True), 3.5)
        watch.occluded('covered')
        self.assertEqual(watch.snapshot(8)['state'], 'waiting')

    def test_supported_presence_clears_on_real_absence_and_pause(self):
        for stop in ('absence', 'pause'):
            with self.subTest(stop=stop):
                watch = self.fading_watch()
                watch.observe(FlowerReading(True, minutes=1, score=.9, fill_fraction=1,
                                           frame_complete=True, timer_confidence=.96), 3)
                watch.occluded('covered')
                self.assertEqual(watch.snapshot(8)['state'], 'active')
                if stop == 'pause':
                    watch.unavailable('paused')
                else:
                    watch.observe(FlowerReading(False, absence_confirmed=True), 9)
                    watch.observe(FlowerReading(False, absence_confirmed=True), 9.5)
                self.assertEqual(watch.snapshot(10)['state'], 'waiting')

    def test_visual_recast_waits_for_new_seconds_before_rearming_audio(self):
        watch = self.fading_watch()
        for now in (3, 3.25, 3.5):
            watch.observe(FlowerReading(True, score=.9, fill_fraction=.95, frame_complete=True), now)
        for now in range(4, 20):
            self.assertFalse(watch.observe(FlowerReading(False), now))
        self.assertFalse(watch.observe(FlowerReading(True, 40), 20))
        self.assertFalse(watch.observe(FlowerReading(True, 39), 21))
        fired = []
        for now, seconds in enumerate(range(38, 0, -1), 22):
            if watch.observe(FlowerReading(True, seconds), now):
                fired.append(watch.last_alert_threshold)
        self.assertEqual(fired, [20, 10, 5])

    def test_new_minute_after_visual_bound_expired_can_start_another_round(self):
        watch = self.fading_watch()
        for now in (3, 3.25, 3.5):
            watch.observe(FlowerReading(True, score=.9, fill_fraction=.95, frame_complete=True), now)
        watch.occluded('covered')
        self.assertEqual(watch.snapshot(124)['state'], 'waiting')
        watch.observe(FlowerReading(True, minutes=1, score=.9, fill_fraction=1,
                                   timer_confidence=.96, frame_complete=True), 130)
        watch.occluded('covered')
        self.assertEqual(watch.snapshot(150)['state'], 'active')
        self.assertIsNone(watch.snapshot(150)['seconds'])
        self.assertFalse(watch.check_due(150))

    def test_weak_or_dark_single_minute_does_not_grant_a_new_full_interval(self):
        for score, confidence, fraction, complete in (
            (.83, .99, 1, True), (.9, .8, 1, True), (.9, .99, .1, True),
            (.9, .99, float('nan'), True), (.9, .99, 1, False),
        ):
            with self.subTest(score=score, confidence=confidence, fraction=fraction, complete=complete):
                watch = self.fading_watch()
                watch.observe(FlowerReading(True, minutes=1, score=score,
                    timer_confidence=confidence, fill_fraction=fraction, frame_complete=complete), 3)
                watch.occluded('covered')
                self.assertEqual(watch.snapshot(8)['state'], 'waiting')

    def test_one_clear_minute_prevents_repeated_false_low_seconds_from_alerting(self):
        watch = self.fading_watch()
        watch.observe(FlowerReading(True, minutes=1, score=.9, fill_fraction=1,
                                   timer_confidence=.96, frame_complete=True), 3)
        for now, seconds in ((4, 15), (5, 14), (6, 10), (7, 9)):
            self.assertFalse(watch.observe(FlowerReading(True, seconds,
                score=.9, fill_fraction=.8, timer_confidence=.99, frame_complete=True), now))
            self.assertIsNone(watch.snapshot(now)['seconds'])
        self.assertFalse(watch.observe(FlowerReading(True, 59), 8))
        self.assertFalse(watch.observe(FlowerReading(True, 58), 9))
        self.assertEqual(watch.snapshot(9)['seconds'], 58)

    def test_minute_lower_bound_does_not_move_back_at_two_to_one_transition(self):
        watch = FlowerWatch()
        for now, minutes in ((0, 2), (1, 1), (2, 1)):
            watch.observe(FlowerReading(True, minutes=minutes, score=.9, fill_fraction=1,
                                       timer_confidence=.96, frame_complete=True), now)
        self.assertGreaterEqual(watch.minute_deadline_min, 120)
        self.assertFalse(watch.observe(FlowerReading(True, 15), 50))
        self.assertFalse(watch.observe(FlowerReading(True, 14), 51))
        self.assertFalse(watch.observe(FlowerReading(True, 59), 61))
        self.assertFalse(watch.observe(FlowerReading(True, 58), 62))
        self.assertEqual(watch.snapshot(62)['seconds'], 58)

    def test_minute_cover_survives_shading_estimate_until_interval_upper_bound(self):
        for cover in ('missing', 'partial', 'external'):
            with self.subTest(cover=cover):
                watch = FlowerWatch()
                for now in (1, 2):
                    watch.observe(FlowerReading(True, minutes=1, fill_fraction=.5,
                                               frame_complete=True), now)
                for now in (10, 61, 63, 90, 121):
                    if cover == 'external':
                        watch.occluded('covered')
                    else:
                        watch.observe(FlowerReading(cover == 'partial', frame_complete=False), now)
                    snap = watch.snapshot(now)
                    self.assertIn(snap['state'], ('active', 'soon'))
                    self.assertIsNone(snap['seconds'])
                    self.assertIsNone(snap['minutes'])
                    self.assertIsNone(watch.last_ended_at)
                    self.assertFalse(watch.check_due(now))
                self.assertEqual(watch.snapshot(123)['state'], 'waiting')

    def test_recent_confirmed_minute_outlives_old_shading_deadline(self):
        watch = FlowerWatch()
        for now in (1, 2, 4):
            watch.observe(FlowerReading(True, minutes=1, fill_fraction=.5), now)
        # The old midpoint is 62, but the last minute label proves at least 64.
        watch.occluded('covered')
        self.assertEqual(watch.snapshot(63)['state'], 'active')
        watch.observe(FlowerReading(False, absence_confirmed=True), 64)
        watch.observe(FlowerReading(False, absence_confirmed=True), 64.5)
        self.assertEqual(watch.snapshot(64.5)['state'], 'waiting')
        self.assertEqual(watch.last_ended_at, 64)

    def test_clear_absence_clears_even_unexpired_clock_after_confirmation(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 22), 1)
        watch.observe(FlowerReading(True, 21), 2)
        watch.observe(FlowerReading(False, absence_confirmed=True), 3)
        self.assertEqual(watch.snapshot(3)['state'], 'soon')
        self.assertFalse(watch.check_due(10))
        watch.observe(FlowerReading(False, absence_confirmed=True), 3.5)
        self.assertEqual(watch.snapshot(3.5)['state'], 'waiting')
        self.assertEqual(watch.snapshot(3.5)['confidence']['source'], 'confirmed_absence')
        self.assertIsNone(watch.deadline)

    def test_occlusion_interrupts_clear_absence_confirmation(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 22), 1)
        watch.observe(FlowerReading(True, 21), 2)
        watch.observe(FlowerReading(False, absence_confirmed=True), 3)
        watch.occluded('external cover')
        watch.observe(FlowerReading(False, absence_confirmed=True), 3.6)
        self.assertEqual(watch.snapshot(3.6)['state'], 'soon')
        watch.observe(FlowerReading(False, absence_confirmed=True), 4.1)
        self.assertEqual(watch.snapshot(4.1)['state'], 'waiting')

    def test_suspected_recast_does_not_grant_another_120_seconds(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 3, fill_fraction=.05), 1)
        watch.observe(FlowerReading(True, 2, fill_fraction=.04), 2)
        watch.observe(FlowerReading(True, score=.9, fill_fraction=.95, frame_complete=True), 3)
        watch.occluded('covered')
        self.assertEqual(watch.snapshot(4)['state'], 'active')
        self.assertEqual(watch.snapshot(7)['state'], 'waiting')

    def test_clipped_last_second_cannot_extend_expired_buff(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 3, frame_complete=True), 1)
        watch.observe(FlowerReading(True, 2, frame_complete=True), 2)
        for now in (3, 4, 5, 20, 60):
            watch.observe(FlowerReading(True, 1, score=.88, frame_complete=False), now)
        watch.observe(FlowerReading(False), 61)
        self.assertEqual(watch.snapshot(61)['state'], 'waiting')
        self.assertEqual(watch.snapshot(61)['confidence']['presence'], 'none')

    def test_unreadable_old_icon_does_not_extend_known_expiry(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 3, fill_fraction=.05), 1)
        watch.observe(FlowerReading(True, 2, fill_fraction=.04), 2)
        watch.observe(FlowerReading(True, score=.9, frame_complete=True), 3)
        watch.observe(FlowerReading(False), 4)
        self.assertEqual(watch.snapshot(4)['state'], 'waiting')
        self.assertFalse(watch.check_due(4))

    def test_partial_icon_without_prior_evidence_stays_hidden(self):
        watch = FlowerWatch()
        for now in (1, 2, 10):
            watch.observe(FlowerReading(True, score=.9, frame_complete=False), now)
        self.assertEqual(watch.snapshot(10)['state'], 'waiting')
        self.assertIsNone(watch.presence_until)

    def test_partial_occlusion_before_expiry_keeps_original_clock(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 22), 1)
        watch.observe(FlowerReading(True, 21), 2)
        watch.observe(FlowerReading(True, 1, frame_complete=False), 3)
        self.assertEqual(watch.snapshot(3)['seconds'], 20)
        self.assertEqual(watch.deadline, 23)

    def test_five_second_warning_is_independently_latched(self):
        watch = FlowerWatch()
        fired = []
        for now, seconds in enumerate(range(25, 0, -1), 1):
            if watch.observe(FlowerReading(True, seconds), now):
                fired.append(watch.last_alert_threshold)
            self.assertFalse(watch.check_due(now))
        self.assertEqual(fired, [20, 10, 5])

    def test_first_seen_below_five_does_not_queue_missed_warnings(self):
        watch = FlowerWatch()
        self.assertFalse(watch.observe(FlowerReading(True, 4), 1))
        self.assertTrue(watch.observe(FlowerReading(True, 3), 2))
        self.assertEqual(watch.last_alert_threshold, 5)
        self.assertEqual(watch.alerted_thresholds, {20, 10, 5})
        self.assertFalse(watch.check_due(2.1))

    def test_minute_only_estimate_never_becomes_audio_evidence(self):
        watch = FlowerWatch()
        for now in (1, 2):
            watch.observe(FlowerReading(True, minutes=1, fill_fraction=.5), now)
        for now in range(3, 125):
            self.assertFalse(watch.observe(FlowerReading(False), now), now)
            self.assertFalse(watch.check_due(now), now)
        self.assertEqual(watch.alerted_thresholds, set())

    def test_repeated_low_seconds_cannot_override_recent_minute_interval(self):
        watch = FlowerWatch()
        for now in (1, 2):
            watch.observe(FlowerReading(True, minutes=1, fill_fraction=.75), now)
        for now, seconds in ((3, 15), (4, 14), (5, 10), (6, 9), (7, 5), (8, 4)):
            self.assertFalse(watch.observe(FlowerReading(True, seconds), now))
            self.assertFalse(watch.check_due(now))
        self.assertTrue(watch.deadline_estimated)
        self.assertEqual(watch.alerted_thresholds, set())
        # A real minute-to-second boundary remains valid and rearms all three.
        self.assertFalse(watch.observe(FlowerReading(True, 59), 9))
        self.assertFalse(watch.observe(FlowerReading(True, 58), 10))
        self.assertFalse(watch.deadline_estimated)
        fired = []
        for now, seconds in enumerate(range(57, 0, -1), 11):
            if watch.observe(FlowerReading(True, seconds), now):
                fired.append(watch.last_alert_threshold)
        self.assertEqual(fired, [20, 10, 5])

    def test_all_three_thresholds_each_fire_once_including_repeat_polls(self):
        watch = FlowerWatch()
        fired = []
        for now, seconds in enumerate(range(25, 0, -1), 1):
            if watch.observe(FlowerReading(True, seconds), now):
                fired.append(seconds)
            self.assertFalse(watch.check_due(now))
        self.assertEqual(fired, [20, 10, 5])
        self.assertEqual(watch.snapshot(25)['alerted_thresholds'], [20, 10, 5])

    def test_late_first_read_consumes_both_thresholds_without_burst(self):
        watch = FlowerWatch()
        self.assertFalse(watch.observe(FlowerReading(True, 9), 1))
        self.assertTrue(watch.observe(FlowerReading(True, 8), 2))
        self.assertEqual(watch.last_alert_threshold, 10)
        for now in (2, 2.1, 2.5, 3):
            self.assertFalse(watch.check_due(now))
        self.assertEqual(watch.alerted_thresholds, {20, 10})

    def test_confirmed_refresh_rearms_both_thresholds(self):
        watch = FlowerWatch()
        for now, seconds in enumerate(range(25, 0, -1), 1):
            watch.observe(FlowerReading(True, seconds), now)
        watch.observe(FlowerReading(True, 50), 30)
        watch.observe(FlowerReading(True, 49), 31)
        self.assertEqual(watch.alerted_thresholds, set())
        fired = [t for t in range(32, 80) if watch.observe(FlowerReading(False), t)]
        self.assertEqual(fired, [60, 70, 75])

    def test_pause_does_not_repeat_twenty_but_ten_is_still_available(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 16), 1)
        self.assertTrue(watch.observe(FlowerReading(True, 15), 2))
        watch.unavailable('paused')
        watch.observe(FlowerReading(True, 12), 5)
        self.assertFalse(watch.observe(FlowerReading(True, 11), 6))
        self.assertTrue(watch.observe(FlowerReading(True, 10), 7))
        self.assertFalse(watch.check_due(7))

    def test_one_new_minute_before_occlusion_cannot_reveal_old_one_second(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 4), 1)
        watch.observe(FlowerReading(True, 3), 2)
        watch.observe(FlowerReading(True, minutes=1, timer_confidence=.97, frame_complete=True), 3)
        watch.occluded('covered before second minute read')
        snap = watch.snapshot(4)
        self.assertEqual(snap['state'], 'active')
        self.assertIsNone(snap['seconds'])
        self.assertEqual(snap['confidence']['timer'], 'low')

    def test_one_bright_recast_before_occlusion_suspends_old_counter(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 4, fill_fraction=.12), 1)
        watch.observe(FlowerReading(True, 3, fill_fraction=.1), 2)
        watch.observe(FlowerReading(True, score=.9, fill_fraction=.95, frame_complete=True), 3)
        watch.occluded('covered')
        self.assertIsNone(watch.snapshot(4)['seconds'])
        self.assertTrue(watch.timer_disputed)

    def test_two_repeated_clipped_ones_cannot_replace_reliable_seconds(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 47), 1)
        watch.observe(FlowerReading(True, 46), 2)
        deadline = watch.deadline
        for now in (3,4,5):
            self.assertFalse(watch.observe(FlowerReading(True, 1, score=.95,
                timer_confidence=.99, frame_complete=True), now))
        self.assertEqual(watch.deadline, deadline)
        snap = watch.snapshot(5)
        self.assertEqual(snap['seconds'], 43)
        self.assertEqual(snap['confidence']['timer'], 'medium')
        self.assertEqual(snap['confidence']['rejected_reads'], 3)
        self.assertIn('提前跳降', snap['confidence']['last_rejection']['reason'])

    def test_shading_near_zero_never_becomes_displayed_one_second(self):
        watch = FlowerWatch()
        for now in (1,2):
            watch.observe(FlowerReading(True, fill_fraction=.01), now)
        watch.occluded('covered')
        snap = watch.snapshot(2.3)
        self.assertEqual(snap['state'], 'soon')
        self.assertIsNone(snap['seconds'])
        self.assertIsNone(snap['minutes'])
        self.assertEqual(snap['confidence']['timer'], 'low')
        self.assertEqual(snap['confidence']['source'], 'icon_shading')

    def test_bright_recast_invalidates_old_counter_before_cover(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 22, fill_fraction=.2), 1)
        watch.observe(FlowerReading(True, 21, fill_fraction=.18), 2)
        for now in (3,4):
            watch.observe(FlowerReading(True, score=.95, fill_fraction=.95, frame_complete=True), now)
        self.assertTrue(watch.timer_disputed)
        self.assertFalse(watch.check_due(10))
        watch.occluded('covered')
        snap = watch.snapshot(22)
        self.assertIsNone(snap['seconds'])
        self.assertIn(snap['state'], ('active','present','soon'))
        self.assertEqual(snap['confidence']['timer'], 'low')
        watch.observe(FlowerReading(True, 45), 23)
        watch.observe(FlowerReading(True, 44), 24)
        self.assertEqual(watch.snapshot(24)['seconds'], 44)
        self.assertEqual(watch.snapshot(24)['confidence']['timer'], 'high')

    def test_incomplete_frame_cannot_confirm_low_timer(self):
        watch = FlowerWatch()
        for now in (1,2):
            watch.observe(FlowerReading(True, 1, score=.95, frame_complete=False), now)
        self.assertIsNone(watch.deadline)
        self.assertTrue(watch.timer_rejected)
        self.assertIsNone(watch.snapshot(2)['seconds'])

    def test_bright_icon_cannot_confirm_one_second_even_without_prior_clock(self):
        watch = FlowerWatch()
        for now in (1,2):
            watch.observe(FlowerReading(True, 1, score=.95, fill_fraction=.9,
                                       timer_confidence=.99, frame_complete=True), now)
        self.assertIsNone(watch.deadline)
        self.assertEqual(watch.snapshot(2)['confidence']['timer'], 'low')

    def test_real_one_second_is_allowed_when_timeline_agrees(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 3), 1)
        watch.observe(FlowerReading(True, 2), 2)
        watch.occluded('covered')
        self.assertEqual(watch.snapshot(3)['seconds'], 1)
        self.assertEqual(watch.snapshot(3)['confidence']['timer'], 'medium')

    def test_minute_estimate_does_not_turn_into_precise_seconds_on_cover(self):
        watch = FlowerWatch()
        for now in (1,2):
            watch.observe(FlowerReading(True, minutes=1, fill_fraction=.6), now)
        watch.occluded('covered')
        snap = watch.snapshot(20)
        self.assertIsNone(snap['seconds'])
        self.assertIsNone(snap['minutes'])
        self.assertEqual(snap['confidence']['source'], 'minute_interval')

    def test_new_visible_icon_survives_expired_old_deadline_until_new_timer_confirmed(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, seconds=2), 10)
        watch.observe(FlowerReading(True, seconds=1), 11)
        for now in (13, 14, 15, 16):
            watch.observe(FlowerReading(True, score=.9, frame_complete=True), now)
            snap = watch.snapshot(now)
            self.assertIn(snap['state'], ('present', 'active'))
            self.assertIsNone(snap['remaining_seconds'])
        self.assertEqual(watch.snapshot(18)['state'], 'active')
        self.assertEqual(watch.snapshot(20)['state'], 'waiting')
        watch.observe(FlowerReading(False), 21)
        self.assertEqual(watch.snapshot(21)['state'], 'waiting')
        self.assertEqual(watch.snapshot(137)['state'], 'waiting')

    def test_unreadable_icon_has_bounded_inferred_presence_after_frames_stop(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True), 10)
        self.assertEqual(watch.snapshot(11)['state'], 'present')
        self.assertEqual(watch.snapshot(14)['state'], 'active')
        self.assertTrue(watch.snapshot(14)['estimated'])
        self.assertIsNone(watch.snapshot(14)['remaining_seconds'])
        self.assertEqual(watch.snapshot(131)['state'], 'waiting')

    def test_external_occlusion_uses_confirmed_clock_without_renewing_it(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 30), 1)
        watch.observe(FlowerReading(True, 29), 2)
        for now in (5, 10, 20, 30):
            watch.occluded('covered')
            snap = watch.snapshot(now)
            self.assertEqual(snap['seconds'], 31-now)
            self.assertTrue(snap['estimated'])
            self.assertEqual(watch.check_due(now), now in (20, 30))
        self.assertEqual(watch.snapshot(32)['state'], 'waiting')

    def test_unreadable_timer_uses_observed_shading_during_occlusion(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, fill_fraction=.75), 1)
        watch.observe(FlowerReading(True, fill_fraction=.75), 2)
        watch.occluded('covered')
        self.assertEqual(watch.snapshot(12)['remaining_seconds'], 80)
        self.assertTrue(watch.snapshot(12)['estimated'])
        self.assertFalse(watch.check_due(80))
        self.assertEqual(watch.snapshot(93)['state'], 'waiting')

    def test_occlusion_without_prior_icon_never_invents_presence(self):
        watch = FlowerWatch()
        for now in (1, 30, 150):
            watch.occluded('covered')
            self.assertEqual(watch.snapshot(now)['state'], 'waiting')

    def test_pause_clears_inferred_presence(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True), 1)
        watch.occluded('covered')
        self.assertEqual(watch.snapshot(5)['state'], 'active')
        watch.unavailable('paused')
        self.assertEqual(watch.snapshot(6)['state'], 'waiting')

    def test_recovered_pixels_calibrate_occlusion_estimate(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 40), 1)
        watch.observe(FlowerReading(True, 39), 2)
        watch.occluded('covered')
        self.assertEqual(watch.snapshot(10)['seconds'], 31)
        watch.observe(FlowerReading(True, 55), 12)
        watch.observe(FlowerReading(True, 54), 13)
        self.assertEqual(watch.snapshot(13)['seconds'], 54)
        self.assertFalse(watch.snapshot(13)['estimated'])

    def test_one_alert_per_cycle_and_confirmed_refresh_rearms(self):
        watch = FlowerWatch()
        alerts = []
        for now, seconds in ((1,22),(2,21),(7,16),(8,15),(9,14),(10,13),(11,12),
                             (12,45),(13,44),(41,16),(42,15),(43,14)):
            # Countdown jumps must include their real elapsed time. Repeated
            # low OCR values alone no longer override a reliable deadline.
            alerts.append(watch.observe(FlowerReading(True, seconds), now))
        # Large decreases are intentionally rejected until confirmed.
        self.assertEqual(sum(alerts), 2)

    def test_first_seen_near_expiry_requires_two_reads(self):
        watch = FlowerWatch()
        self.assertFalse(watch.observe(FlowerReading(True, 12), 1))
        self.assertTrue(watch.observe(FlowerReading(True, 11), 2))

    def test_one_bad_low_read_does_not_alert(self):
        watch = FlowerWatch()
        for t, n in enumerate((45, 44, 14, 42, 41), 1):
            self.assertFalse(watch.observe(FlowerReading(True, n), t))

    def test_visibility_loss_does_not_reset_alert_latch(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 15), 1)
        self.assertTrue(watch.observe(FlowerReading(True, 14), 2))
        watch.unavailable()
        self.assertFalse(watch.observe(FlowerReading(True, 12), 4))
        self.assertFalse(watch.observe(FlowerReading(True, 11), 5))

    def test_absence_does_not_alert_or_rearm(self):
        watch = FlowerWatch()
        watch.alerted = True
        self.assertFalse(watch.observe(FlowerReading(False), 1))
        self.assertTrue(watch.alerted)
        self.assertIsNone(watch.snapshot(2)['seconds'])

    def test_expired_and_missing_timer_do_not_alert(self):
        watch = FlowerWatch()
        for t, r in enumerate((FlowerReading(True), FlowerReading(True),
                               FlowerReading(True, 0), FlowerReading(True, 0)), 1):
            self.assertFalse(watch.observe(r, t))

    def test_minute_read_cannot_rearm_false_timer(self):
        watch = FlowerWatch()
        watch.alerted = True
        watch.observe(FlowerReading(True, minutes=1), 1)
        watch.observe(FlowerReading(True, minutes=1), 2)
        self.assertTrue(watch.alerted)
        self.assertEqual(watch.snapshot(2)['minutes'], 1)

    def test_old_evidence_is_labelled_estimate_and_cannot_alert_without_visible_game(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 20), 1)
        watch.observe(FlowerReading(True, 19), 2)
        self.assertEqual(watch.snapshot(2)['seconds'], 19)
        self.assertEqual(watch.snapshot(10)['seconds'], 11)
        self.assertTrue(watch.snapshot(10)['estimated'])
        self.assertFalse(watch.check_due(10))

    def test_megaphone_occlusion_keeps_known_deadline_and_warns_three_times(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 30), 1)
        watch.observe(FlowerReading(True, 29), 2)
        alerts = [watch.observe(FlowerReading(False), t) for t in range(3, 30)]
        self.assertEqual(sum(alerts), 3)
        self.assertTrue(watch.snapshot(29)['estimated'])
        self.assertIn('预计', watch.snapshot(29)['text'])

    def test_hidden_from_start_never_invents_120_seconds(self):
        watch = FlowerWatch()
        for t in range(1, 150):
            self.assertFalse(watch.observe(FlowerReading(False), t))
        self.assertIsNone(watch.deadline)

    def test_confirmed_minute_refresh_cancels_old_estimate(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 17), 1)
        watch.observe(FlowerReading(True, 16), 2)
        self.assertFalse(watch.observe(FlowerReading(True, minutes=1), 3))
        self.assertFalse(watch.check_due(3))
        self.assertFalse(watch.observe(FlowerReading(True, minutes=1), 4))
        self.assertGreater(watch.deadline, 60)
        self.assertTrue(watch.snapshot(4)['estimated'])
        self.assertFalse(watch.alerted)

    def test_minute_observation_survives_megaphone_and_continues_countdown(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, minutes=1, fill_fraction=.75), 1)
        watch.observe(FlowerReading(True, minutes=1, fill_fraction=.75), 2)
        watch.observe(FlowerReading(False), 12)
        snap = watch.snapshot(12)
        self.assertTrue(snap['estimated'])
        self.assertEqual(snap['remaining_seconds'], 80)
        self.assertEqual(snap['state'], 'active')
        self.assertNotIn('未见', snap['text'])

    def test_real_seconds_replace_estimate_from_minute_icon(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, minutes=1, fill_fraction=.75), 1)
        watch.observe(FlowerReading(True, minutes=1, fill_fraction=.75), 2)
        watch.observe(FlowerReading(True, 55), 40)
        watch.observe(FlowerReading(True, 54), 41)
        self.assertEqual(watch.snapshot(41)['seconds'], 54)
        self.assertFalse(watch.snapshot(41)['estimated'])

    def test_minute_estimate_stays_silent_until_real_seconds_confirmed(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, minutes=1, fill_fraction=.5), 1)
        watch.observe(FlowerReading(True, minutes=1, fill_fraction=.5), 2)
        for t in range(3, 47):
            watch.observe(FlowerReading(False), t)
        self.assertFalse(watch.observe(FlowerReading(False), 47))
        # Actual seconds replace the estimate; only then may audio fire.
        watch.observe(FlowerReading(True, 40), 48)
        self.assertFalse(watch.observe(FlowerReading(True, 39), 49))
        self.assertFalse(watch.alerted)
        for t, seconds in enumerate(range(38, 0, -1), 50):
            self.assertEqual(watch.observe(FlowerReading(True, seconds), t), seconds in (20, 10, 5))

    def test_new_seconds_after_estimated_expiration_rearms(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 15), 1)
        self.assertTrue(watch.observe(FlowerReading(True, 14), 2))
        watch.observe(FlowerReading(False), 25)
        self.assertFalse(watch.observe(FlowerReading(True, 14), 26))
        self.assertTrue(watch.observe(FlowerReading(True, 13), 27))

    def test_refresh_discovered_late_rearms_even_below_hysteresis(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 15), 1)
        self.assertTrue(watch.observe(FlowerReading(True, 14), 2))
        watch.observe(FlowerReading(False), 10)
        self.assertFalse(watch.observe(FlowerReading(True, 19), 11))
        self.assertTrue(watch.observe(FlowerReading(True, 18), 12))
        self.assertEqual(watch.last_alert_threshold, 20)
        for t, n in ((13, 17), (14, 16)):
            self.assertFalse(watch.observe(FlowerReading(True, n), t))
        self.assertFalse(watch.observe(FlowerReading(True, 15), 15))

    def test_frozen_pixels_do_not_extend_deadline(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 30), 1)
        watch.observe(FlowerReading(True, 30), 2)
        before = watch.deadline
        for t in range(3, 10):
            watch.observe(FlowerReading(True, 30), t)
        self.assertEqual(watch.deadline, before)
        self.assertTrue(watch.snapshot(9)['estimated'])

    def test_frozen_low_timer_does_not_rearm_periodically(self):
        watch = FlowerWatch()
        alerts = [watch.observe(FlowerReading(True, 12), t) for t in range(1, 90)]
        self.assertEqual(sum(alerts), 2)
        self.assertEqual(watch.alerted_thresholds, {20, 10})

    def test_frozen_low_timer_with_brief_occlusion_does_not_rearm(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 12), 1)
        self.assertTrue(watch.observe(FlowerReading(True, 12), 2))
        watch.observe(FlowerReading(False), 20)
        self.assertFalse(watch.observe(FlowerReading(True, 12), 21))
        self.assertFalse(watch.observe(FlowerReading(True, 12), 22))

    def test_gap_needs_new_consensus(self):
        watch = FlowerWatch()
        watch.observe(FlowerReading(True, 15), 1)
        self.assertFalse(watch.observe(FlowerReading(True, 14), 10))
        self.assertTrue(watch.observe(FlowerReading(True, 13), 11))


class FlowerVisionTests(unittest.TestCase):
    def test_real_minute_variants_remove_pale_bridges_without_lowering_ocr_confidence(self):
        vision = FlowerVision()
        fixtures = Path(__file__).parent/'tests/fixtures/flower'
        for name in ('minute-clear-variant.png', 'minute-dark-variant.png'):
            with self.subTest(name=name):
                reading = vision.read(read_image(fixtures/name))
                self.assertTrue(reading.present)
                self.assertTrue(reading.frame_complete)
                self.assertEqual(reading.minutes, 1)
                self.assertIsNone(reading.seconds)
                self.assertGreaterEqual(reading.timer_confidence, .94)
        expired = vision.read(read_image(fixtures/'expired-shading.png'))
        self.assertTrue(expired.present)
        self.assertIsNone(expired.minutes)

    def test_clear_row_requires_intact_right_edge_and_old_slot_neighborhood(self):
        frame = np.full((160, 400, 3), 160, dtype=np.uint8)
        for x in (340,278,216):
            cv2.rectangle(frame, (x,0), (x+59,59), (0,0,0), 1)
        previous = (154,0,60,60)
        self.assertIsNotNone(FlowerVision.clear_buff_bar(frame, previous))
        covered = frame.copy()
        covered[:100,350:] = (20,20,230)
        self.assertIsNone(FlowerVision.clear_buff_bar(covered, previous))
        covered = frame.copy()
        covered[:100,220:250] = (20,20,230)
        self.assertIsNone(FlowerVision.clear_buff_bar(covered, previous))
        self.assertIsNone(FlowerVision.clear_buff_bar(frame, (0,0,60,60)))

    def test_hud_crop_keeps_observed_frame_border_at_multiple_sizes(self):
        for inner in (28, 52, 64):
            border = max(1, round(inner/26))
            side = inner+border*4
            frame = np.full((side+20, side+20, 3), 130, dtype=np.uint8)
            frame[10:10+side, 10:10+side] = 0
            frame[10+border:10+side-border, 10+border:10+side-border] = 240
            found = FlowerReading(True, box=(10+border, 10+border, inner, inner))
            self.assertEqual(FlowerVision._hud_box(frame, found), (10, 10, side, side))

    def test_clear_bar_bounds_prevent_dark_scenery_extending_slot_edges(self):
        frame = np.full((160,400,3),160,dtype=np.uint8)
        for x in (340,278,216):
            cv2.rectangle(frame,(x,0),(x+59,59),(0,0,0),2)
        frame[60:78] = 0
        # The previous crop also caught a few black pixels beside the frame.
        boxes = FlowerVision.clear_buff_bar(frame,(154,0,64,60))
        self.assertIsNotNone(boxes)
        self.assertTrue(all(box[3] == 60 for box in boxes))
        self.assertEqual(boxes[-1],(154,0,64,60))
        covered=frame.copy()
        covered[:100,350:] = (20,20,230)
        self.assertIsNone(FlowerVision.clear_buff_bar(covered,(154,0,64,60)))

    def test_black_overlay_is_not_a_row_of_complete_slots(self):
        self.assertIsNone(FlowerVision.clear_buff_bar(np.zeros((160,400,3),np.uint8),(154,0,60,60)))

    def test_hud_crop_does_not_invent_border_without_four_edges(self):
        frame = np.full((100, 100, 3), 130, dtype=np.uint8)
        found = FlowerReading(True, box=(20, 20, 52, 52))
        self.assertEqual(FlowerVision._hud_box(frame, found), (20, 20, 52, 55))

    def test_icon_moves_and_timer_overlay_does_not_break_identity(self):
        vision = FlowerVision(recognizer=Mock())
        icon = read_image(Path(__file__).parent/'assets/holy-symbol-anchor.png')
        for size, x, y in ((32, 50, 5), (56, 300, 0), (60, 520, 50)):
            frame = np.full((160, 800, 3), 100, np.uint8)
            frame[y:y+size, x:x+size] = cv2.resize(icon, (size, size), interpolation=cv2.INTER_AREA)
            frame[y+round(size*.70):y+size, x:x+size//2] = (0, 255, 255)
            reading = vision.locate(frame)
            self.assertTrue(reading.present)
            self.assertEqual(reading.box[:2], (x, y))

    def test_no_icon_and_partial_icon_rejected(self):
        vision = FlowerVision()
        frame = np.random.default_rng(7).integers(0, 255, (160, 800, 3), dtype=np.uint8)
        self.assertFalse(vision.locate(frame).present)
        self.assertFalse(vision.locate(np.zeros_like(frame)).present)

    def test_countdown_shading_keeps_icon_identity(self):
        vision = FlowerVision()
        icon = read_image(Path(__file__).parent/'assets/holy-symbol-anchor.png')
        icon = cv2.resize(icon, (52, 52), interpolation=cv2.INTER_AREA)
        for fraction in (.1, .3, .5):
            shaded = icon.copy()
            shaded[round(52*fraction):] = np.uint8(shaded[round(52*fraction):]*.4)
            frame = np.full((160, 800, 3), 100, np.uint8)
            frame[3:55,400:452] = shaded
            reading = vision.locate(frame)
            self.assertTrue(reading.present, (fraction, reading.score))
            self.assertEqual(reading.box[:2], (400, 3))

    def test_low_confidence_ocr_rejected(self):
        engine = Mock()
        engine.recognize_exp.return_value = ('15', .4)
        vision = FlowerVision(engine)
        mask = np.zeros((22, 50), dtype=np.uint8)
        cv2.putText(mask, '15', (0, 19), cv2.FONT_HERSHEY_SIMPLEX, .6, 255, 2)
        self.assertIsNone(vision._number(mask, 59))


class FlowerServiceTests(unittest.TestCase):
    def test_absence_evidence_requires_clear_pixels_across_entire_buff_row(self):
        self.service.vision = Mock()
        self.service.vision.read.return_value = FlowerReading(False)
        self.service.vision.clear_buff_bar.return_value = [(1340,0,60,60),(1278,0,60,60)]
        self.service.last_icon = ((7,2560,1440,144),(1093,0,60,60))
        geometry = dict(hwnd=7,dpi=144,client=dict(left=0,top=0,width=2560,height=1440))
        frame = np.zeros((160,1400,4), dtype=np.uint8)
        for covered, expected in ((False,True),(True,False)):
            with self.subTest(external_cover=covered), patch('game_capture.game_geometry',return_value=geometry), \
                    patch('mss.mss') as capture, patch('flower_service.flower_pixels_visible') as visible:
                capture.return_value.__enter__.return_value.grab.return_value = frame
                visible.side_effect = lambda hwnd, roi, check: not (covered and roi['left']==2500)
                self.service._capture(3)
                _,_,reading,error = self.service.results.get_nowait()
                self.assertIsNone(error)
                self.assertEqual(reading.absence_confirmed, expected)

    def test_rejected_clipped_timer_pixels_are_not_mirrored(self):
        self.service.active = True
        self.service.watch.observe(FlowerReading(True, 30), 1)
        self.service.watch.observe(FlowerReading(True, 29), 2)
        for now in (3,4):
            self.service.watch.observe(FlowerReading(True, 1, hud_png='clipped-one',
                timer_confidence=.99, frame_complete=True), now)
        with patch('flower_service.time.monotonic', return_value=4):
            snap = self.service.snapshot()
        self.assertIsNone(snap['hud_png'])
        self.assertEqual(snap['seconds'], 27)
        self.assertEqual(snap['confidence']['rejected_reads'], 2)

    @patch('flower_service.threading.Thread')
    def test_capture_error_keeps_visible_inference_until_deadline(self, thread):
        self.service.active = True
        self.service.watch.observe(FlowerReading(True, 30), 1)
        self.service.watch.observe(FlowerReading(True, 29), 2)
        for now in (5, 10, 20):
            self.service.results.put((self.service.epoch, now, None, '花 Buff 被其他窗口遮挡'))
            with patch('flower_service.time.monotonic', return_value=now):
                self.service.poll(True)
                snap = self.service.snapshot()
            self.assertIn(snap['state'], ('active', 'soon'))
            self.assertEqual(snap['seconds'], 31-now)
            self.assertIsNone(snap['hud_png'])
        self.service.sound.play.assert_called_once()
        self.assertEqual(self.service.watch.last_alert_threshold, 20)

    @patch('flower_service.threading.Thread')
    def test_window_identity_change_still_resets_inference(self, thread):
        self.service.active = True
        self.service.watch.observe(FlowerReading(True, 30), 1)
        self.service.watch.observe(FlowerReading(True, 29), 2)
        self.service.results.put((self.service.epoch, 5, None, '游戏窗口已变化，重新识别花'))
        with patch('flower_service.time.monotonic', return_value=5):
            self.service.poll(True)
            self.assertEqual(self.service.snapshot()['state'], 'waiting')

    def test_hud_pixels_expire_and_clear_on_absence(self):
        self.service.active = True
        self.service.watch.observe(FlowerReading(True, 44, hud_png='pixels'), 10)
        with patch('flower_service.time.monotonic', return_value=11):
            self.assertEqual(self.service.snapshot()['hud_png'], 'pixels')
        with patch('flower_service.time.monotonic', return_value=14):
            self.assertIsNone(self.service.snapshot()['hud_png'])
        self.service.watch.observe(FlowerReading(False), 11)
        with patch('flower_service.time.monotonic', return_value=11):
            self.assertIsNone(self.service.snapshot()['hud_png'])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.service = FlowerService(Path(self.temp.name)/'flower.json')
        self.service.music = True  # Audio behavior tests explicitly opt in.
        self.service.sound = Mock()

    def tearDown(self):
        self.service.close()
        self.temp.cleanup()

    def test_settings_persist_and_bounds_rejected(self):
        self.service.configure(False, False, 10)
        again = FlowerService(self.service.path)
        self.assertEqual((again.enabled, again.music, again.ahead), (False, False, 20))
        with self.assertRaises(ValueError):
            self.service.configure(True, True, 99)
        again.close()

    def test_corrupt_config_uses_defaults(self):
        self.service.path.write_text('[]', encoding='utf-8')
        again = FlowerService(self.service.path)
        self.assertEqual(again.ahead, 20)
        again.close()

    def test_timer_only_occlusion_rejected(self):
        roi = dict(left=100, top=200, width=56, height=56)
        # The old midpoint check at y=228 passes; timer at y>=236 is covered.
        self.assertFalse(flower_pixels_visible(7, roi, lambda hwnd, r: r['top'] < 236))
        self.assertTrue(flower_pixels_visible(7, roi, lambda hwnd, r: True))

    def test_occluded_left_digit_edge_rejected(self):
        roi = dict(left=100, top=200, width=56, height=56)
        self.assertFalse(flower_pixels_visible(7, roi,
                         lambda hwnd, r: not (r['top'] >= 236 and r['left'] == 100 and r['width'] == 1)))

    @patch('flower_service.threading.Thread')
    def test_old_generation_cannot_alert_after_resume(self, thread):
        self.service.poll(True)
        old_epoch = self.service.epoch
        self.service.poll(False)
        self.service.results.put((old_epoch, 10, FlowerReading(True, 10), None))
        with patch('flower_service.time.monotonic', return_value=11):
            self.service.poll(True)
        self.service.sound.play.assert_not_called()
        self.assertIsNone(self.service.watch.last)

    @patch('flower_service.threading.Thread')
    def test_stale_ocr_result_cannot_alert(self, thread):
        self.service.poll(True)
        self.service.results.put((self.service.epoch, 0, FlowerReading(True, 10), None))
        with patch('flower_service.time.monotonic', return_value=20):
            self.service.poll(True)
        self.service.sound.play.assert_not_called()

    @patch('flower_service.threading.Thread')
    def test_service_plays_exactly_three_times_at_twenty_ten_and_five(self, thread):
        with patch('flower_service.time.monotonic', return_value=0):
            self.service.poll(True)
        played = []
        for now, seconds in enumerate(range(25, 0, -1), 1):
            before = self.service.sound.play.call_count
            self.service.results.put((self.service.epoch, now, FlowerReading(True, seconds), None))
            with patch('flower_service.time.monotonic', return_value=now):
                self.service.poll(True)
                self.service.poll(True)
            if self.service.sound.play.call_count > before:
                played.append(seconds)
        self.assertEqual(played, [20, 10, 5])
        self.assertEqual(self.service.sound.play.call_count, 3)

    @patch('flower_service.threading.Thread')
    def test_music_off_keeps_visual_warning(self, thread):
        self.service.music = False
        self.service.poll(True)
        for now, n in ((1, 15), (2, 14)):
            self.service.results.put((self.service.epoch, now, FlowerReading(True, n), None))
            with patch('flower_service.time.monotonic', return_value=now):
                self.service.poll(True)
        self.assertEqual(self.service.watch.state, 'soon')
        self.service.sound.play.assert_not_called()

    @patch('winsound.PlaySound')
    def test_music_is_async_and_tests_do_not_queue(self, play):
        import winsound
        sound = FlowerSound()
        self.assertTrue(sound.play())
        self.assertFalse(sound.play(test=True))
        self.assertEqual(play.call_count, 1)
        self.assertTrue(play.call_args.args[1] & winsound.SND_ASYNC)
        sound.close()
        self.assertEqual(play.call_args.args, (None, 0))

    @patch('winsound.PlaySound')
    def test_longer_music_can_be_stopped_after_old_timeout(self, play):
        sound = FlowerSound()
        with patch('flower_service.time.monotonic', return_value=100):
            self.assertTrue(sound.play())
        self.assertAlmostEqual(sound.playing_until, 104)
        with patch('flower_service.time.monotonic', return_value=102):
            self.assertFalse(sound.play(test=True))
            sound.close()
        self.assertEqual(play.call_args.args, (None, 0))

    @patch('winsound.PlaySound')
    def test_real_reminder_preempts_test_audio(self, play):
        sound = FlowerSound()
        self.assertTrue(sound.play(test=True))
        self.assertTrue(sound.play())
        self.assertEqual(play.call_count, 2)
        sound.close()

    @patch('winsound.PlaySound', side_effect=RuntimeError('no device'))
    def test_audio_failure_is_reported_without_throwing(self, play):
        sound = FlowerSound()
        self.assertFalse(sound.play())
        self.assertIn('音乐播放失败', sound.error)


class FlowerPanelTests(unittest.TestCase):
    def test_absent_expired_disabled_and_paused_leave_no_placeholder(self):
        from ui_midnight import MidnightPanel
        for state, enabled, running in (('waiting', True, True), ('active', False, True),
                                        ('active', True, False)):
            view = MidnightPanel.__new__(MidnightPanel)
            view.canvas = Mock(); view.flower_ended = Mock()
            view.paint_flower(dict(state=state, enabled=enabled), running)
            view.canvas.itemconfigure.assert_any_call('flower', state='hidden')
            view.canvas.itemconfigure.assert_any_call('flower-ended', state='hidden')

    def test_real_hud_replaces_synthetic_timer_and_caption(self):
        import base64
        from PIL import Image
        from ui_midnight import MidnightPanel
        view = MidnightPanel.__new__(MidnightPanel)
        view.canvas = Mock(); view.flower_ended = Mock()
        view.scale = 1
        view.flower_base = Image.new('RGB', (36, 36))
        view.flower_hud_key = None
        view.flower_icon, view.flower_timer, view.flower_caption = 'icon', 'timer', 'caption'
        view.flower_outline = ['outline']
        raw = base64.b64encode((Path(__file__).parent/'assets/holy-symbol-anchor.png').read_bytes()).decode('ascii')
        actual_hud = Mock()
        actual_hud.width.return_value = 36
        with patch('ui_midnight.ImageTk.PhotoImage', return_value=actual_hud) as photo:
            # This is the real failure: OCR's old deadline said waiting while
            # fresh pixels already showed the newly applied Holy Symbol.
            buff = dict(state='waiting', enabled=True, hud_png=raw)
            view.paint_flower(buff, True)
            view.paint_flower(buff, True)
        self.assertEqual(photo.call_count, 1, 'unchanged pixels should reuse the cached image')
        view.canvas.itemconfigure.assert_any_call('icon', image=actual_hud)
        for name in ('timer', 'outline'):
            view.canvas.itemconfigure.assert_any_call(name, state='hidden')

    def test_minute_estimate_only_draws_timer(self):
        from ui_midnight import MidnightPanel
        view = MidnightPanel.__new__(MidnightPanel)
        view.canvas = Mock(); view.flower_ended = Mock()
        view.scale = 1
        view.flower_images = {True: 'active-image', False: 'inactive-image'}
        view.flower_icon, view.flower_timer, view.flower_caption = 'icon', 'timer', 'caption'
        view.flower_outline = ['outline']
        view.paint_flower(dict(enabled=True, music=True, state='active', seconds=None,
                               minutes=1, estimated=True, audio_error=None, text=''), True)
        calls = [call for call in view.canvas.itemconfigure.call_args_list if call.args == ('caption',)]
        self.assertEqual(calls, [])
        view.canvas.itemconfigure.assert_any_call('timer', text='1')

    def test_shadow_moves_up_and_refresh_clears_it(self):
        from PIL import Image
        from ui_midnight import flower_shadow
        base = Image.new('RGB', (36, 36), 'white')
        half = flower_shadow(base, .5)
        near = flower_shadow(base, .125)
        self.assertEqual(half.getpixel((18, 5)), (255, 255, 255))
        self.assertLess(sum(half.getpixel((18, 30))), 400)
        self.assertLess(sum(near.getpixel((18, 10))), sum(half.getpixel((18, 10))))
        self.assertEqual(flower_shadow(base, 1).tobytes(), base.tobytes())

    def test_audio_error_does_not_add_caption(self):
        from ui_midnight import MidnightPanel
        view = MidnightPanel.__new__(MidnightPanel)
        view.canvas = Mock(); view.flower_ended = Mock()
        view.scale = 1
        view.flower_images = {True: 'active-image', False: 'inactive-image'}
        view.flower_icon, view.flower_timer, view.flower_caption = 'icon', 'timer', 'caption'
        view.flower_outline = ['outline']
        view.paint_flower(dict(enabled=True, music=True, state='soon', seconds=14,
                               minutes=None, estimated=True, audio_error='failed', text=''), True)
        calls = [call for call in view.canvas.itemconfigure.call_args_list if call.args == ('caption',)]
        self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
