"""Holy Symbol pixels and reminder state; no game input or EXP accounting."""
from dataclasses import dataclass
import base64
import math
import re
from pathlib import Path

import cv2
import numpy as np

from image_assets import read_image


@dataclass(frozen=True)
class FlowerReading:
    present: bool
    seconds: int | None = None
    minutes: int | None = None
    score: float = 0.0
    box: tuple | None = None
    fill_fraction: float | None = None
    hud_png: str | None = None
    hud_box: tuple | None = None
    timer_confidence: float | None = None
    frame_complete: bool | None = None
    absence_confirmed: bool = False


class FlowerWatch:
    """Confirm visual reads, then maintain a labelled deadline across HUD cover."""
    alert_thresholds = (20, 10, 5)

    def __init__(self, ahead=20):
        self.ahead = self.alert_thresholds[0]
        self.alerted = False
        self.alerted_thresholds = set()
        self.last_alert_threshold = None
        self.last = None
        self.last_at = None
        self.confirmed = None
        self.confirmed_at = None
        self.seconds_candidate = None
        self.message = '等待花 Buff'
        self.state = 'waiting'
        self.deadline = None
        self.last_screen_at = None
        self.obscured = False
        self.anchor_value = None
        self.anchor_at = None
        self.deadline_estimated = False
        self.minute_clock_at = None
        self.deadline_upper = None
        self.minute_deadline_min = None
        self.presence_until = None
        self.presence_at = None
        self.presence_timed = False
        self.visual_until = None
        self.visual_source = None
        self.visual_candidate = None
        self.timer_disputed = False
        self.timer_rejected = False
        self.rejected_reads = 0
        self.last_rejection = None
        self.absence_since = None
        self.absence_confirmed_at = None
        self.last_ended_at = None
        self.last_ended_source = None
        self.ending_armed = True

    def unavailable(self, message='等待游戏画面'):
        self.last = self.confirmed = None
        self.last_at = self.confirmed_at = None
        self.seconds_candidate = None
        self.message, self.state = message, 'waiting'
        self.deadline = self.last_screen_at = None
        self.anchor_value = self.anchor_at = None
        self.obscured = False
        self.deadline_estimated = False
        self.minute_clock_at = None
        self.deadline_upper = None
        self.minute_deadline_min = None
        self.presence_until = self.presence_at = None
        self.presence_timed = False
        self.visual_until = self.visual_source = self.visual_candidate = None
        self.timer_disputed = self.timer_rejected = False
        self.rejected_reads = 0
        self.last_rejection = None
        self.absence_since = None
        self.absence_confirmed_at = None
        # Losing pixels is not proof of a new application. Keep the alert latch.

    def occluded(self, message='花 Buff 被遮挡'):
        """Lose screen access without discarding previously observed evidence."""
        # Preserve a possible recast before discarding its covered pixels.
        if (self.last is not None and self.last_at is not None and self.deadline is not None
                and self.last.seconds is not None
                and self.last.seconds > self.deadline-self.last_at+5):
            self.timer_disputed = True
        self.last = self.last_at = self.last_screen_at = None
        self.obscured = True
        self.message, self.state = message, 'waiting'
        self.absence_since = None
        self.visual_candidate = None

    def _estimated_presence(self, now):
        until = self.presence_until
        if self.timer_disputed and until is not None and self.presence_at is not None:
            # Suspected refresh is not confirmation of another full duration.
            # Keep a short handoff for OCR, then rely on the old clock only.
            until = min(until, self.presence_at+3)
        supported = self.visual_until is not None and now < self.visual_until
        if supported:
            # Confirmed visual presence has its own fixed lifetime. It is not
            # a seconds clock, and cover never renews this evidence.
            until = max(until or 0, self.visual_until)
        if until is None or now >= until:
            return None
        remaining = until-now if self.presence_timed and not supported else None
        seconds = math.ceil(remaining) if remaining is not None else None
        minutes = seconds//60 if seconds is not None and seconds >= 60 else None
        label = (f'{minutes} 分钟' if minutes else f'{seconds} 秒') if seconds is not None else '存在'
        return dict(state='soon' if seconds is not None and seconds <= self.ahead else 'active',
                    text=f'花 · 预计 {label}', seconds=seconds if minutes is None else None,
                    minutes=minutes, alerted=self.alerted, ahead=self.ahead, estimated=True,
                    remaining_seconds=remaining)

    def _observe_visual_support(self, reading, now, valid):
        """Confirm presence separately from the stricter audible seconds clock."""
        strong = (reading.frame_complete is True and math.isfinite(reading.score)
                  and reading.score >= .86)
        if (strong and reading.minutes in (1, 2) and reading.timer_confidence is not None
                and math.isfinite(reading.timer_confidence) and reading.timer_confidence >= .94
                and reading.fill_fraction is not None and math.isfinite(reading.fill_fraction)
                and .45 <= reading.fill_fraction <= 1):
            # Even one complete minute glyph supplies a bounded presence
            # interval. A second read is still required to replace the clock.
            if self.visual_until is None or now+reading.minutes*60 > self.visual_until+3:
                self.visual_until = now+min(120, (reading.minutes+1)*60)
            self.minute_deadline_min = max(self.minute_deadline_min or 0, now+reading.minutes*60)
            self.visual_source = 'minute_observation'
            self.visual_candidate = None
            self.ending_armed = True
            # A clearly read minute plus the observed shadow can anchor an
            # explicitly approximate clock. Cover must not erase this clock
            # or restart its duration. Pure artwork still cannot create one.
            contradiction = self.deadline is not None and self.deadline-now < reading.minutes*60-3
            if self.deadline is None or (contradiction and not self.deadline_estimated):
                estimate = min(120, max(reading.minutes*60,
                               min((reading.minutes+1)*60-1, reading.fill_fraction*120)))
                self.deadline = now+estimate
                self.deadline_upper = now+min(120, (reading.minutes+1)*60)
                self.deadline_estimated = True
                self.anchor_value = self.anchor_at = None
                self.minute_clock_at = now
                self.confirmed, self.confirmed_at = reading, now
                self.timer_disputed = False
                self._rearm_alerts()
            elif self.deadline_estimated:
                # New clear minute evidence can correct a too-short estimate,
                # but an unreadable/covered frame never moves this bound.
                if self.deadline_upper is not None and now+reading.minutes*60 > self.deadline_upper+3:
                    self.deadline = now+min(120, max(reading.minutes*60,
                                         min((reading.minutes+1)*60-1, reading.fill_fraction*120)))
                    self.deadline_upper = now+min(120, (reading.minutes+1)*60)
                    self._rearm_alerts()
                else:
                    self.deadline = max(self.deadline, now+reading.minutes*60)
                if self.minute_clock_at is None:
                    self.minute_clock_at = now
                self.timer_disputed = False
            return
        if self.visual_until is not None:
            # Untimed frozen pixels cannot renew a visual round. A later clear
            # minute interval may prove a new round beyond this old bound.
            self.visual_candidate = None
            return
        fraction = reading.fill_fraction
        baseline = self.confirmed.fill_fraction if self.confirmed is not None else None
        old_clock = (self.deadline is not None and not self.deadline_estimated
                     and self.deadline-now <= 45
                     and (baseline is None or (math.isfinite(baseline) and fraction is not None
                                               and math.isfinite(fraction) and fraction-baseline >= .2)))
        after_ending = self.deadline is None and not self.ending_armed and self.last_ended_at is not None
        bright_refresh = (strong and reading.seconds is None and reading.minutes is None
            and fraction is not None and math.isfinite(fraction) and .65 <= fraction <= 1
            and (old_clock or after_ending))
        if not bright_refresh:
            self.visual_candidate = None
            return
        self.timer_disputed = True
        self.seconds_candidate = None
        prior = self.visual_candidate
        if (not valid or prior is None or now-prior[1] > 3 or
                abs(fraction-prior[3]) > .12):
            self.visual_candidate = (now, now, 1, fraction)
            return
        start, _, count, _ = prior
        self.visual_candidate = (start, now, count+1, fraction)
        if count+1 >= 3 and now-start >= .4-1e-6:
            self.visual_until = start+120
            self.visual_source = 'confirmed_icon_refresh'
            self.visual_candidate = None
            self.ending_armed = True

    def _reject_timer(self, reason, reading, now, expected=None):
        self.timer_rejected = True
        self.rejected_reads += 1
        self.last_rejection = dict(reason=reason, seconds=reading.seconds, minutes=reading.minutes,
                                   expected_seconds=None if expected is None else round(expected, 2),
                                   ocr_score=reading.timer_confidence, icon_score=reading.score,
                                   observed_at=now)
        return False

    def _rearm_alerts(self):
        self.alerted = False
        self.alerted_thresholds.clear()
        self.last_alert_threshold = None

    def observe(self, reading, now):
        self.last_screen_at = now
        if not reading.present:
            self.visual_candidate = None
            if reading.absence_confirmed:
                if self.absence_since is None or now-self.absence_since > 3:
                    self.absence_since = now
                elif now-self.absence_since >= .4:
                    if self.ending_armed and (self.confirmed is not None or self.presence_until is not None):
                        # Only a visible, continuously clear bar ends a known
                        # buff. Pause, occlusion and recasts are not endings.
                        reliable = (self.deadline is not None and
                                    not self.deadline_estimated and not self.timer_disputed and
                                    self.deadline <= now)
                        self.last_ended_at = self.deadline if reliable else self.absence_since
                        self.last_ended_source = 'confirmed_seconds' if reliable else 'confirmed_absence'
                        self.ending_armed = False
                    self.unavailable('清晰 Buff 栏已确认无花')
                    self.absence_confirmed_at = now
                    self._rearm_alerts()
                    return False
            else:
                self.absence_since = None
            self.last = self.last_at = None
            self.obscured = True
            self.message, self.state = '未见花 Buff', 'waiting'
            return self.check_due(now)
        self.absence_since = self.absence_confirmed_at = None
        previous, stamp = self.last, self.last_at
        self.last, self.last_at = reading, now
        self.timer_rejected = False
        self.message, self.state = '花已识别 · 等待读秒', 'present'
        self.obscured = True
        if reading.frame_complete is False:
            self.visual_candidate = None
            # A partial match is occlusion evidence, not a fresh application.
            # In particular, never renew the 120-second presence fallback from
            # a clipped last-second icon as the old buff expires.
            self.last = self.last_at = None
            self.message, self.state = '花图标不完整，沿用已有证据', 'waiting'
            return self._reject_timer('图标边框不完整，可能被遮挡', reading, now)
        if self.presence_until is None:
            self.presence_at, self.presence_until = now, now+120
            self.presence_timed = False
        valid = (previous is not None and stamp is not None and 0 < now-stamp <= 3 and
                 previous.frame_complete is not False and reading.frame_complete is not False)
        self._observe_visual_support(reading, now, valid)
        # The visible icon itself is evidence of presence. If its timer is
        # unreadable, keep a bounded visual estimate for a later occlusion.
        # A single observation never manufactures a displayed 120-second timer.
        if reading.seconds is None and reading.minutes is None:
            self.presence_at = now
            fraction = reading.fill_fraction
            previous_fraction = previous.fill_fraction if valid else None
            self.presence_timed = (valid and fraction is not None and previous_fraction is not None and
                                   math.isfinite(fraction) and math.isfinite(previous_fraction) and
                                   0 < fraction <= 1 and abs(fraction-previous_fraction) <= .12)
            self.presence_until = now+(max(1, fraction*120) if self.presence_timed else 120)
            expected = self.deadline-now if self.deadline is not None else None
            baseline_fraction = self.confirmed.fill_fraction if self.confirmed is not None else None
            if (reading.frame_complete is True and fraction is not None and math.isfinite(fraction) and
                    fraction >= .6 and reading.score >= .86 and expected is not None and
                    baseline_fraction is not None and math.isfinite(baseline_fraction) and
                    fraction-baseline_fraction >= .2):
                # A newly bright icon can contradict an old almost-expired
                # timer even when the white minute glyph is unreadable.
                self.timer_disputed = True
                self.seconds_candidate = None
            if (self.deadline is not None and now > self.deadline+1 and valid and
                    reading.frame_complete is True and previous.frame_complete is True and
                    min(reading.score, previous.score) >= .86):
                # Two complete, strong icons after expiry can establish a new
                # visible buff even before its timer is readable.
                self.timer_disputed = True
        if self.deadline is not None and not self.timer_disputed:
            limit = self.deadline_upper if self.deadline_estimated else self.deadline
            if limit is not None:
                self.presence_until = min(self.presence_until, limit)
        if reading.timer_confidence is not None and (not math.isfinite(reading.timer_confidence) or reading.timer_confidence < .94):
            return self._reject_timer('读秒 OCR 未通过置信阈值', reading, now)
        if reading.minutes is not None:
            self.seconds_candidate = None
            if self.deadline is not None and self.deadline-now < reading.minutes*60-3:
                # One strong contradiction is enough to stop displaying the
                # old seconds; two reads are still required for a new clock.
                self.timer_disputed = True
                self.presence_at, self.presence_until = now, now+min(120, (reading.minutes+1)*60)
                self.presence_timed = False
            if valid and previous.minutes == reading.minutes:
                # A visible minute label supplies a lower bound, even though
                # its shading cannot determine an exact expiry for audio.
                self.minute_deadline_min = max(self.minute_deadline_min or 0, now+reading.minutes*60)
                # Minute counts are rounded: never invent a precise deadline.
                # A confirmed minute count that contradicts the old seconds
                # proves a refresh, cancelling the old predicted expiration.
                contradiction = self.deadline is not None and self.deadline-now < reading.minutes*60-3
                refresh = contradiction and (not self.deadline_estimated or self.deadline_upper is None or
                                             now+reading.minutes*60 > self.deadline_upper+3)
                if self.deadline is None or contradiction:
                    # The minute label is coarse, but the icon's dark boundary
                    # carries a visual progress estimate. Keep this explicitly
                    # estimated until actual yellow seconds become available.
                    fraction = reading.fill_fraction
                    estimate = fraction*120 if fraction is not None else (reading.minutes+.5)*60
                    estimate = min(120, max(reading.minutes*60, min((reading.minutes+1)*60-1, estimate)))
                    self.deadline = now+estimate
                    self.deadline_estimated = True
                    upper = now+min(120, (reading.minutes+1)*60)
                    self.deadline_upper = upper if self.deadline_upper is None or refresh else min(self.deadline_upper, upper)
                    self.anchor_value = self.anchor_at = None
                    if refresh:
                        self._rearm_alerts()
                self.confirmed, self.confirmed_at = reading, now
                self.ending_armed = True
                self.timer_disputed = False
                self.presence_until = self.presence_at = None
                self.visual_until = self.visual_source = self.visual_candidate = None
                self.message, self.state = f'花 · {reading.minutes} 分钟', 'active'
                self.obscured = False
            return False
        seconds = reading.seconds
        if seconds is None or not 0 <= seconds <= 59:
            return self.check_due(now)
        expected = self.deadline-now if self.deadline is not None else None
        if self.minute_deadline_min is not None and now+seconds < self.minute_deadline_min-3:
            return self._reject_timer('秒数与刚确认的分钟区间冲突', reading, now,
                                      self.minute_deadline_min-now)
        if (expected is not None and not self.deadline_estimated and not self.timer_disputed and
                expected-seconds > 3):
            return self._reject_timer('秒数提前跳降，与可靠计时冲突', reading, now, expected)
        if (seconds <= 2 and reading.fill_fraction is not None and reading.fill_fraction > .45 and
                reading.score >= .86 and reading.frame_complete is True):
            return self._reject_timer('低秒数与图标亮区冲突', reading, now, expected)
        # A brief gap between megaphones may expose only one frame. Retain a
        # complete high-confidence candidate across cover; a second glimpse
        # must agree with elapsed time, not merely repeat the same number.
        strong_seconds = (reading.frame_complete is True and math.isfinite(reading.score)
                          and reading.score >= .86 and reading.timer_confidence is not None
                          and math.isfinite(reading.timer_confidence) and reading.timer_confidence >= .99)
        candidate = self.seconds_candidate
        if not valid and strong_seconds and candidate is not None:
            earlier, at = candidate
            gap = now-at
            if 0 < gap <= 6 and abs((earlier.seconds-seconds)-gap) <= 2:
                previous, stamp, valid = earlier, at, True
        if strong_seconds:
            self.seconds_candidate = (reading, now)
        # Reject single-frame misreads and upward jumps until a second read
        # confirms the new countdown. Equal values are valid within one second.
        consistent = (valid and previous.seconds is not None and
                      -1 <= previous.seconds-seconds <= math.ceil(now-stamp)+1)
        if not consistent:
            # Do not fire the old estimate while a possible refresh is being
            # confirmed. The next frame either confirms it or resumes prediction.
            return False
        self.confirmed, self.confirmed_at = reading, now
        self.timer_disputed = False
        self.presence_until = self.presence_at = None
        self.visual_until = self.visual_source = self.visual_candidate = None
        self.obscured = False
        was_estimated = self.deadline_estimated
        old_deadline = self.deadline
        self.deadline_estimated = False
        self.minute_clock_at = None
        candidate_at = stamp if previous.seconds == seconds else now
        refreshed = (self.deadline is not None and seconds > 0 and
                     seconds != self.anchor_value and candidate_at+seconds > self.deadline+5 and
                     (not was_estimated or self.deadline_upper is None or candidate_at+seconds > self.deadline_upper+3))
        if refreshed:
            self._rearm_alerts()
        if seconds != self.anchor_value or was_estimated:
            self.anchor_value = seconds
            self.anchor_at = candidate_at
        self.deadline = self.anchor_at + seconds
        if (self.last_ended_at is None or
                ((seconds > 2 or now-self.last_ended_at > 120) and self.deadline > self.last_ended_at+5)):
            self.ending_armed = True
        self.deadline_upper = None
        self.minute_deadline_min = None
        self.message = f'花 · {seconds} 秒'
        self.state = 'soon' if seconds <= self.ahead else 'active'
        if old_deadline is None and seconds > self.ahead + 5:
            self._rearm_alerts()
        return self.check_due(now)

    def check_due(self, now):
        if (not self.ending_armed or self.timer_disputed
                or (self.deadline_estimated and self.minute_clock_at is None)
                or self.absence_since is not None):
            # An unanchored shadow estimate cannot justify audio. A clear
            # minute clock is explicitly approximate and shares the latches.
            return False
        # A pending higher read may be a recast. Wait for confirmation, never
        # speak an old deadline over a possible new application.
        pending_refresh = (self.last is not None and self.last_at is not None and self.deadline is not None and
                           ((self.last.seconds is not None and self.last.seconds > self.deadline-self.last_at+5) or
                            (self.last.minutes is not None and self.deadline-self.last_at < self.last.minutes*60-3)))
        # A confirmed seconds deadline remains usable through cover or missed
        # captures. It is never extended here and expires with this one round.
        if not pending_refresh and self.deadline is not None:
            remaining = self.deadline-now
            due = [threshold for threshold in self.alert_thresholds if 0 < remaining <= threshold]
            if due:
                # A late first read can cross multiple thresholds. Emit only the
                # nearest warning and consume older ones, never queue a burst.
                threshold = min(due)
                if threshold not in self.alerted_thresholds:
                    self.alerted_thresholds.update(due)
                    self.last_alert_threshold = threshold
                    self.alerted = True
                    return True
        return False

    def _snapshot(self, now):
        fresh = self.confirmed_at is not None and now-self.confirmed_at <= 3
        visible = self.last is not None and self.last_at is not None and now-self.last_at <= 3
        estimated = bool(self.deadline is not None and (self.obscured or not fresh or self.deadline_estimated))
        if self.timer_disputed:
            inferred = self._estimated_presence(now)
            if inferred is not None:
                return inferred
        if self.deadline is not None:
            seconds = max(0, math.ceil(self.deadline-now))
            if self.confirmed is not None and self.confirmed.seconds is not None:
                estimated = estimated or abs(self.confirmed.seconds-seconds) > 2
            state = 'soon' if seconds <= self.ahead else 'active'
            if seconds == 0:
                # A minute label is an interval, not a seconds deadline. The
                # shading estimate may expire while that interval still allows
                # the buff to exist. Preserve the icon through its fixed upper
                # bound; neither cover nor repeated snapshots renew this bound.
                minute_until = max(self.deadline_upper or 0, self.minute_deadline_min or 0)
                if self.deadline_estimated and not self.timer_disputed and now < minute_until:
                    return dict(state='active', text='花 · 预计存在', seconds=None, minutes=None,
                                alerted=self.alerted, ahead=self.ahead, estimated=True,
                                remaining_seconds=None)
                if visible:
                    # A visible icon is current evidence of presence even if
                    # its new timer has not passed two-frame OCR confirmation.
                    return dict(state='present', text='花已识别 · 等待读秒', seconds=None, minutes=None,
                                alerted=self.alerted, ahead=self.ahead, estimated=False, remaining_seconds=None)
                if self.presence_at is not None and (self.confirmed_at is None or self.presence_at > self.confirmed_at):
                    inferred = self._estimated_presence(now)
                    if inferred is not None:
                        return inferred
                return dict(state='waiting', text='花 · 待确认', seconds=None, minutes=None,
                            alerted=self.alerted, ahead=self.ahead, estimated=True, remaining_seconds=0)
            minutes = seconds//60 if seconds >= 60 else None
            label = f'{minutes} 分钟' if minutes else f'{seconds} 秒'
            return dict(state=state, text=f'花 · {"预计 " if estimated else ""}{label}',
                        seconds=seconds if minutes is None else None, minutes=minutes, alerted=self.alerted,
                        ahead=self.ahead, estimated=estimated, remaining_seconds=max(0, self.deadline-now))
        if not visible:
            inferred = self._estimated_presence(now)
            if inferred is not None:
                return inferred
        return dict(state=self.state if fresh or self.state == 'waiting' or visible else 'waiting',
                    text=self.message if fresh or self.state in ('waiting', 'present') else '等待花读秒',
                    seconds=self.confirmed.seconds if fresh else None,
                    minutes=self.confirmed.minutes if fresh else None,
                    alerted=self.alerted, ahead=self.ahead, estimated=False, remaining_seconds=None)

    def snapshot(self, now):
        result = self._snapshot(now)
        result.update(alert_thresholds=list(self.alert_thresholds),
                      alerted_thresholds=sorted(self.alerted_thresholds, reverse=True),
                      last_alert_threshold=self.last_alert_threshold,
                      absence_confirmed=self.absence_confirmed_at is not None)
        approximate = (self.deadline_estimated and self.minute_clock_at is not None
                       and not self.timer_disputed and self.deadline is not None)
        result['timer_approximate'] = approximate
        visible = self.last is not None and self.last_at is not None and now-self.last_at <= 3
        timed = (self.deadline is not None and self.deadline > now and
                 not self.deadline_estimated and not self.timer_disputed)
        presence = 'high' if visible and self.last.frame_complete is not False else (
            'medium' if result['state'] in ('active', 'soon', 'present') else 'none')
        if timed:
            source = 'confirmed_seconds'
            level = 'high' if visible and not result['estimated'] and not self.timer_rejected else 'medium'
            reason = '连续秒数与时间推进一致' if level == 'high' else '沿用此前可靠秒数；当前画面不可用于校准'
        else:
            supported = self.visual_until is not None and now < self.visual_until
            source = self.visual_source if supported else 'minute_interval' if self.deadline_estimated and not self.timer_disputed else (
                'icon_shading' if self.presence_timed else 'presence_only')
            level = 'low' if presence != 'none' else 'none'
            reason = ('清晰分钟图像支持存在；等待连续计时' if source == 'minute_observation' else
                      '连续完整亮图确认新花；等待可靠秒数' if source == 'confirmed_icon_refresh' else
                      '亮区与旧计时冲突，疑似补花；等待新计时' if self.timer_disputed else
                      '只有分钟或图标证据，不能确定秒数')
            # Shading and minute intervals describe presence, not a precise
            # seconds counter. Never turn their lower bound into a fake "1".
            if result['estimated'] and not approximate:
                result['seconds'] = None
                if not (visible and not self.obscured and self.confirmed_at == self.last_at and
                        self.confirmed is not None and self.confirmed.minutes is not None):
                    result['minutes'] = None
                if presence != 'none':
                    result['text'] = '花 · 预计存在'
            if approximate:
                source = 'minute_clock'
                reason = '清晰分钟与图标进度锚定的约计时；遮挡不续期，读到秒数后校准'
                if self.deadline <= now and presence != 'none':
                    result['timer_label'] = '0'
                elif result.get('seconds') is not None:
                    result['timer_label'] = str(result['seconds'])
                elif result.get('minutes') is not None:
                    result['timer_label'] = str(result['minutes'])
        labels = dict(high='高', medium='中', low='低', none='无')
        if presence == 'none' and self.absence_confirmed_at is not None:
            source, reason = 'confirmed_absence', '清晰 Buff 栏连续确认无花'
        result['confidence'] = dict(presence=presence, timer=level, source=source, reason=reason,
                                    evidence_age_seconds=None if self.confirmed_at is None else round(max(0, now-self.confirmed_at), 2),
                                    ocr_score=self.last.timer_confidence if visible else None,
                                    rejected_reads=self.rejected_reads, last_rejection=self.last_rejection,
                                    scale='evidence_quality_not_probability')
        result['text'] += f' · 存在置信{labels[presence]} / 计时置信{labels[level]}'
        return result


class FlowerVision:
    """Locate the icon in the top HUD, then read only its colored timer pixels."""
    def __init__(self, recognizer=None):
        icon = read_image(Path(__file__).parent/'assets'/'holy-symbol-anchor.png')
        if icon is None:
            raise RuntimeError('缺少花 Buff 识别模板')
        self.templates = []
        self.full_icons = {}
        # Source crop is the 56-pixel icon from the official skill card. The
        # lower 35% is omitted because the countdown covers that part in-game.
        for size in (28, 30, 32, 36, 40, 44, 48, 52, 56, 60, 64, 72):
            scaled = cv2.resize(icon, (size, size), interpolation=cv2.INTER_AREA)
            self.full_icons[size] = cv2.cvtColor(scaled, cv2.COLOR_BGR2GRAY)
            patch = scaled[3:round(size*.65), 3:size-3]
            self.templates.append((size, cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)))
        self.recognizer = recognizer

    def locate(self, frame, preferred_size=None):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        best = None
        peak_score = 0
        candidates = []

        def consider(score, x, y, size):
            nonlocal best, peak_score
            peak_score = max(peak_score, score)
            if score < .82 or (best is not None and score <= best[0]):
                return
            if x < 0 or y < 0 or x+size > gray.shape[1] or y+size > gray.shape[0]:
                return
            # A mostly dark countdown variant can match a bright horizontal
            # edge in scenery. Require the flower's internal artwork too:
            # subtract each row's mean so the shadow boundary contributes no
            # evidence. Keep the lower timer area outside this identity check.
            actual = gray[y+3:y+round(size*.65), x+3:x+size-3].astype(np.float32)
            reference = self.full_icons[size][3:round(size*.65), 3:size-3].astype(np.float32)
            actual -= actual.mean(axis=1, keepdims=True)
            reference -= reference.mean(axis=1, keepdims=True)
            norm = float(np.linalg.norm(actual)*np.linalg.norm(reference))
            if norm < 1 or float(np.sum(actual*reference))/norm < .65:
                return
            best = score, x, y, size

        for size, template in self.templates:
            if preferred_size is not None and size != preferred_size:
                continue
            if template.shape[0] > gray.shape[0] or template.shape[1] > gray.shape[1]:
                continue
            result = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
            _, score, _, point = cv2.minMaxLoc(result)
            candidates.append((score, size, template, point))
            consider(score, point[0]-3, point[1]-3, size)
        # The game darkens the icon from bottom to top as time runs out. Fit
        # that visual mask at the best coarse positions instead of mistaking a
        # half-darkened Holy Symbol for a missing icon. Small local searches
        # keep this bounded rather than scanning every mask over the whole HUD.
        for _, size, template, point in sorted(candidates, key=lambda row: row[0], reverse=True)[:3]:
            px, py = point
            x0, y0 = max(0, px-3), max(0, py-3)
            region = gray[y0:py+template.shape[0]+4, x0:px+template.shape[1]+4]
            for fraction in (.1, .2, .3, .4, .5, .6):
                variant = template.copy()
                start = max(0, round(size*fraction)-3)
                variant[start:] = np.uint8(variant[start:]*.4)
                result = cv2.matchTemplate(region, variant, cv2.TM_CCOEFF_NORMED)
                _, score, _, offset = cv2.minMaxLoc(result)
                consider(score, x0+offset[0]-3, y0+offset[1]-3, size)
        if best is None:
            return FlowerReading(False, score=peak_score)
        score, x, y, size = best
        if x < 0 or y < 0 or x+size > frame.shape[1] or y+size > frame.shape[0]:
            return FlowerReading(False, score=score)
        return FlowerReading(True, score=score, box=(x, y, size, size))

    def read(self, frame, preferred_size=None):
        found = self.locate(frame, preferred_size)
        if not found.present:
            return found
        x, y, size, _ = found.box
        # Timer sits at the icon's lower-left corner, not under its neighbor.
        timer = frame[y+round(size*.65):y+size+3, x:x+size]
        hsv = cv2.cvtColor(timer, cv2.COLOR_BGR2HSV)
        yellow = cv2.inRange(hsv, (18, 130, 170), (40, 255, 255))
        # Seconds are yellow. Minute counts are white. White icon details can
        # look like numbers: they may be displayed but never trigger a warning.
        white = cv2.inRange(hsv, (0, 0, 210), (180, 65, 255))
        seconds, timer_confidence = self._number_evidence(yellow, 59)
        hud_box = self._hud_box(frame, found)
        hx, hy, hw, hh = hud_box
        minutes = None
        if seconds is None:
            # The white minute digit shares the icon's color. Isolate its
            # bottom-left baseline so white petals cannot become extra digits.
            minute_roi = frame[hy+round(hh*.65):hy+hh, hx:hx+round(hw*.32)]
            white = cv2.inRange(cv2.cvtColor(minute_roi, cv2.COLOR_BGR2HSV), (0, 0, 210), (180, 65, 255))
            minutes, timer_confidence = self._number_evidence(white, 2, minute=True)
            if minutes is None:
                # Pale icon/scenery pixels can join the white minute glyph.
                # One stricter white mask removes those bridges; OCR still
                # needs the same .94 confidence and complete glyph checks.
                white = cv2.inRange(cv2.cvtColor(minute_roi, cv2.COLOR_BGR2HSV), (0, 0, 225), (180, 65, 255))
                minutes, timer_confidence = self._number_evidence(white, 2, minute=True)
        if minutes == 0:
            minutes = None
        fraction = self._fill_fraction(frame, found)
        # Mirror only the matched icon and its timer, never the surrounding HUD.
        # The game owns the pixel font, border and countdown animation.
        crop = frame[hy:hy+hh, hx:hx+hw]
        ok, encoded = cv2.imencode('.png', crop)
        hud_png = base64.b64encode(encoded).decode('ascii') if ok else None
        complete = hud_box != (x, y, size, min(size+3, frame.shape[0]-y))
        return FlowerReading(True, seconds, minutes, found.score, found.box, fraction, hud_png, hud_box,
                             timer_confidence, complete)

    @staticmethod
    def clear_buff_bar(frame, previous_box):
        """Find an intact right-aligned slot row, including its right edge.

        A megaphone breaks the right-hand slot borders, so a no-match there is
        unknown. A complete contiguous row gives explicit negative evidence.
        Return all slots plus the previous position for native visibility checks.
        """
        old_x, y, width, height = previous_box
        rows, columns = frame.shape[:2]
        if not (20 <= width <= 100 and .9 <= width/height <= 1.1 and
                y >= 0 and y+height <= rows):
            return None
        # Dark scenery can join the HUD's black frame and make a recovered
        # border a few pixels too wide/tall. Verify each nominal square slot
        # within its own bounds so scenery cannot stretch the bottom edge.
        side = min(width, height)
        size = round(side*.87)
        inset = max(2, round(side*.05))
        gap = max(1, round(side*.033))
        tolerance = max(3, round(side*.08))
        x, boxes = columns-side, []
        for _ in range(32):
            if x < 0:
                break
            tile = frame[y:y+side, x:x+side]
            # A black overlay/background is not a framed, visible icon.
            interior = tile[inset:-inset, inset:-inset]
            if not interior.size or np.mean(np.max(interior, axis=2) > 40) < .1:
                break
            found = FlowerReading(True, box=(inset, inset, size, size))
            tx, ty, tw, th = FlowerVision._hud_box(tile, found)
            box = (x+tx, y+ty, tw, th)
            bx, by, bw, bh = box
            if (abs(bx-x)>tolerance or abs(by-y)>tolerance or
                    abs(bw-side)>tolerance or abs(bh-side)>tolerance):
                break
            if not boxes and abs(bx+bw-columns)>tolerance:
                return None
            boxes.append(box)
            x = bx-side-gap
        # The old flower may have been the leftmost slot and disappeared.
        if len(boxes)<2 or boxes[-1][0]>old_x+width+tolerance:
            return None
        return boxes+[previous_box]

    @staticmethod
    def _hud_box(frame, found):
        """Recover the game's black slot border around the inner icon match.

        Template matching deliberately ignores the timer and can select a
        smaller inner scale. Do not use that patch as the visible icon frame.
        Only accept four observed border edges, never crop into a neighbor.
        """
        x, y, size, _ = found.box
        height, width = frame.shape[:2]
        dark = np.max(frame[:, :, :3], axis=2) < 30
        pad = max(3, round(size*.22))
        top, bottom = y+round(size*.16), y+round(size*.70)
        left, right = x+round(size*.18), x+round(size*.82)

        def edge(indices, score, near, outward):
            candidates = [i for i in indices if score(i) >= .85]
            if not candidates:
                return None
            picked = min(candidates, key=lambda i: abs(i-near))
            while picked+outward in candidates:
                picked += outward
            return picked

        lx = edge(range(max(0, x-pad), min(width, x+4)),
                  lambda i: dark[top:bottom, i].mean(), x, -1)
        rx = edge(range(x+size-3, min(width, x+size+pad)),
                  lambda i: dark[top:bottom, i].mean(), x+size, 1)
        ty = edge(range(max(0, y-pad), min(height, y+4)),
                  lambda i: dark[i, left:right].mean(), y, -1)
        by = edge(range(y+size-3, min(height, y+size+pad)),
                  lambda i: dark[i, left:right].mean(), y+size, 1)
        if None not in (lx, rx, ty, by):
            w, h = rx-lx+1, by-ty+1
            if size*.9 <= min(w, h) and max(w, h) <= size*1.4 and .9 <= w/h <= 1.1:
                return lx, ty, w, h
        return x, y, size, min(size+3, height-y)

    def _fill_fraction(self, frame, found):
        x, y, size, _ = found.box
        actual = cv2.cvtColor(frame[y:y+size, x:x+size], cv2.COLOR_BGR2GRAY)
        reference = self.full_icons[size]
        dark_rows = []
        for row in range(3, size-3):
            bright = reference[row, size//2:-3] > 200
            if np.count_nonzero(bright) < 3:
                continue
            ratio = np.median(actual[row, size//2:-3][bright]/reference[row, size//2:-3][bright])
            dark_rows.append((row, ratio < .70))
        for i in range(len(dark_rows)-2):
            group = dark_rows[i:i+3]
            if all(dark for _, dark in group) and group[-1][0]-group[0][0] <= 4:
                return max(0, min(1, (group[0][0]+3)/(size+6)))
        return 1.0

    def _number(self, mask, maximum):
        return self._number_evidence(mask, maximum)[0]

    def _number_evidence(self, mask, maximum, minute=False):
        count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
        components = [(i, x, y, w, h) for i, (x, y, w, h, area) in enumerate(stats[1:], 1)
                      if h >= max(5, mask.shape[0]*.40) and area >= 5]
        if minute:
            components = [part for part in components if part[1] < mask.shape[1]*.6 and
                          part[2]+part[4] >= mask.shape[0]-3]
        if not 1 <= len(components) <= (1 if minute else 2):
            return None, None
        selected = np.zeros_like(mask)
        for i, *_ in components:
            selected[labels == i] = 255
        ys, xs = np.where(selected)
        if len(xs) < 5:
            return None, None
        selected = selected[ys.min():ys.max()+1, xs.min():xs.max()+1]
        if self.recognizer is None:
            from experience_ocr import ExperienceOCR
            self.recognizer = ExperienceOCR()
        prepared = cv2.copyMakeBorder(selected, 4, 4, 6, 6, cv2.BORDER_CONSTANT)
        prepared = cv2.resize(prepared, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
        raw, confidence = self.recognizer.recognize_exp(cv2.cvtColor(prepared, cv2.COLOR_GRAY2BGR))
        from experience_ocr import short_character_confidence
        confidence = short_character_confidence(raw, confidence) or 0
        if minute and (not re.fullmatch(r'[12]', raw) or confidence < .94):
            # Single "1" is lost by the recognizer in the wide padded crop.
            # Use one bounded, tight inverse-polarity candidate at the same
            # confidence threshold; no shared OCR threshold is relaxed.
            tight = cv2.resize(selected, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
            tight = cv2.copyMakeBorder(tight, 3, 3, 0, 0, cv2.BORDER_CONSTANT)
            raw, score = self.recognizer.recognize_exp(cv2.cvtColor(255-tight, cv2.COLOR_GRAY2BGR))
            confidence = short_character_confidence(raw, score) or 0
        if not re.fullmatch(r'[0-9]{1,2}', raw) or confidence < .94:
            return None, None
        value = int(raw)
        return (value, confidence) if 0 <= value <= maximum else (None, None)
