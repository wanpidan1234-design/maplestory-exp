"""Bounded local screen worker and a short musical Holy Symbol reminder."""
import json
import math
import os
from dataclasses import replace
from pathlib import Path
import queue
import threading
import time
import wave

from flower_buff import FlowerVision, FlowerWatch
from flower_cadence import FlowerCadence
from app_time import format_time


def flower_pixels_visible(hwnd, icon_roi, visible):
    """Check icon and timer edges, not only the icon's unoccluded centerline."""
    x, y, width, height = (icon_roi[k] for k in ('left', 'top', 'width', 'height'))
    timer_top = y+round(height*.65)
    for line in (y+2, y+height//2, timer_top, y+height-1, y+height+2):
        # roi_visible checks three horizontal points. Narrow probes at both
        # edges also protect a partially covered tens digit.
        if not visible(hwnd, dict(left=x, top=line, width=width, height=1)):
            return False
        for edge in (x, x+width-1):
            if not visible(hwnd, dict(left=edge, top=line, width=1, height=1)):
                return False
    return True


class FlowerSound:
    def __init__(self):
        self.playing_until = 0
        self.error = None

    def play(self, test=False):
        if test and time.monotonic() < self.playing_until:
            return False
        try:
            import winsound
            path = Path(__file__).parent/'assets'/'flower-reminder.wav'
            if not path.is_file():
                raise OSError('missing reminder audio')
            with wave.open(str(path), 'rb') as audio:
                duration = audio.getnframes() / audio.getframerate()
            # ASYNC replaces the one current sound. A real reminder has
            # priority over a test; no subprocess, speech engine or queue.
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            self.playing_until, self.error = time.monotonic()+duration, None
            return True
        except (OSError, RuntimeError, ImportError, wave.Error, EOFError):
            self.error = '音乐播放失败，请检查声音输出'
            return False

    def close(self):
        if time.monotonic() < self.playing_until:
            try:
                import winsound
                winsound.PlaySound(None, 0)
            except (OSError, RuntimeError, ImportError):
                pass
        self.playing_until = 0


class FlowerService:
    capture_interval = .02
    poll_interval_ms = 10

    def __init__(self, config_path):
        self.path = Path(config_path)
        self.enabled, self.music, self.ahead = True, False, FlowerWatch.alert_thresholds[0]
        try:
            saved = json.loads(self.path.read_text(encoding='utf-8'))
            self.enabled = saved.get('enabled', True) is True
            self.music = saved.get('music', False) is True
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        self.watch = FlowerWatch(self.ahead)
        self.sound = FlowerSound()
        self.active = None
        self.epoch = 0
        self.busy = False
        self.closed = False
        self.next_capture = 0
        self.results = queue.Queue(maxsize=1)
        self.vision = None
        self.last_icon = None
        self.last_match_size = None
        self.next_full_scan = 0
        self.capture_started = None
        self.capture_spacing_ms = None
        self.capture_duration_ms = None
        self.last_alert = None
        self.last_alert_kind = None
        self.clear_absence_at = None
        self.last_score = None
        self.hud_reference = None
        self.ended_path = self.path.with_name('flower-last-ended.json')
        self.last_ended_at = None
        self.last_ended_source = None
        self.ended_seen = None
        self.ended_save_error = None
        self.cadence = FlowerCadence()
        self.pending_forecast_restore = os.environ.pop('MAPLE_EXP_FLOWER_FORECAST', None)
        self.cadence_save_error = None
        try:
            saved = json.loads(self.ended_path.read_text(encoding='utf-8'))
            stamp = saved.get('timestamp')
            source = saved.get('source')
            if (type(stamp) in (int, float) and math.isfinite(stamp) and 0 < stamp <= time.time()
                    and source in ('confirmed_seconds', 'confirmed_absence')):
                self.last_ended_at, self.last_ended_source = stamp, source
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def _remember_ending(self, now):
        ended = self.watch.last_ended_at
        if ended is None or ended == self.ended_seen:
            return
        self.ended_seen = ended
        self.last_ended_at = time.time() - max(0, now-ended)
        self.last_ended_source = self.watch.last_ended_source
        self.cadence.end(ended)
        self._save_ending()

    def _expired_clock_ready(self, now, snapshot=None):
        watch = self.watch
        if (not self.active or watch.deadline is None or now < watch.deadline
                or watch.visual_source == 'confirmed_icon_refresh'
                or (watch.deadline_estimated and watch.minute_clock_at is None)):
            return False
        snapshot = watch.snapshot(now) if snapshot is None else snapshot
        return snapshot['state'] not in ('active', 'soon', 'present')

    def _clock_forecast_visible(self, now, snapshot=None):
        return (self.cadence.end_source == 'expired_clock'
                and self._expired_clock_ready(now, snapshot))

    def _forecast_visible(self, now, snapshot):
        if (not self.active or self.cadence.ended_at is None
                or snapshot['state'] in ('active', 'soon', 'present')):
            return False
        # A transient icon suspends the display, but is not a confirmed recast.
        # When its bounded evidence expires, resume the same fixed forecast.
        return (self.cadence.end_source == 'confirmed_absence'
                or self._clock_forecast_visible(now, snapshot))

    def _restore_maintenance_forecast(self, now):
        payload, self.pending_forecast_restore = self.pending_forecast_restore, None
        if not payload:
            return
        try:
            saved = json.loads(payload)
            wall = time.time()
            created, ended, target, period = (saved[k] for k in ('created_at', 'ended_at', 'target_at', 'period'))
            if (not all(type(v) in (int, float) and math.isfinite(v) for v in (created,ended,target,period))
                    or not 0 <= wall-created <= 90 or not 0 <= wall-ended <= 3600
                    or not 30 <= period <= 180 or abs(target-ended-period) > .05):
                return
            from game_capture import game_geometry
            geo = game_geometry(include_monitor=False)
            if saved['game_hwnd'] != geo['hwnd']:
                return
            self.cadence.end(now-(wall-ended), estimated=True)
            # Retain the original ending, but migrate old learned forecasts
            # to the fixed period. Consumed reminder tiers stay consumed.
            self.cadence.alerted.update(t for t in saved.get('alerted', [])
                                       if type(t) is int and t in FlowerCadence.thresholds)
            # Carry only the forecast anchor, never invent fresh Buff pixels
            # or a persisted actual ending. Cold launches have no payload.
            self.watch.deadline = self.cadence.ended_at
            self.watch.ending_armed = False
        except (ValueError, TypeError, KeyError, AttributeError, RuntimeError):
            return

    def _save_ending(self):
        try:
            self.ended_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.ended_path.with_suffix('.tmp')
            temporary.write_text(json.dumps(dict(timestamp=self.last_ended_at,
                                 source=self.last_ended_source)), encoding='utf-8')
            temporary.replace(self.ended_path)
            self.ended_save_error = None
        except OSError:
            self.ended_save_error = '上次 Buff 结束时间未能保存'

    def configure(self, enabled, music, ahead):
        ahead = int(ahead)
        if not 5 <= ahead <= 30:
            raise ValueError('提醒时间应为 5～30 秒')
        # Keep accepting the legacy argument, but use the fixed alert times.
        enabled, music = bool(enabled), bool(music)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(dict(enabled=enabled, music=music, ahead=self.ahead)), encoding='utf-8')
        temporary.replace(self.path)
        # Audio-only changes preserve the clock, forecast and consumed alerts.
        if enabled != self.enabled:
            self.epoch += 1
            self.hud_reference = None
            self.watch.unavailable('等待花 Buff' if enabled else '花提醒已关闭')
            self.cadence.reset_phase()
            self.clear_absence_at = None
        self.enabled, self.music = enabled, music
        if not enabled or not music:
            self.sound.close()

    def _capture(self, epoch):
        started = time.monotonic()
        if self.capture_started is not None:
            self.capture_spacing_ms = (started-self.capture_started)*1000
        self.capture_started = started
        try:
            import mss
            import numpy as np
            from game_capture import game_geometry, GameCapture
            geo = game_geometry(include_monitor=False)
            client = geo['client']
            identity = (geo['hwnd'], client['width'], client['height'], geo.get('dpi'))
            if self.last_icon and self.last_icon[0] != identity:
                self.last_icon = None
                self.last_match_size = None
                self.next_full_scan = 0
                raise RuntimeError('游戏窗口已变化，重新识别花')
            width = min(client['width'], 1400)
            roi = dict(left=client['left']+client['width']-width, top=client['top'],
                       width=width, height=min(160, client['height']))
            with mss.mss() as capture:
                frame = np.asarray(capture.grab(roi))[:, :, :3].copy()
            captured = time.monotonic()
            if self.vision is None:
                self.vision = FlowerVision()
            # Scan the entire strip at the known scale, so slot movement is
            # still found. Recheck all scales periodically and after geometry
            # changes; the expensive search cannot block every brief gap.
            full_scan = self.last_match_size is None or captured >= self.next_full_scan
            reading = (self.vision.read(frame) if full_scan else
                       self.vision.read(frame, preferred_size=self.last_match_size))
            if full_scan:
                self.next_full_scan = captured+.5
            identity = (geo['hwnd'], client['width'], client['height'], geo.get('dpi'))
            if reading.present:
                x, y, w, h = reading.hud_box or reading.box
                icon_roi = dict(left=roi['left']+x, top=roi['top']+y, width=w, height=h)
                if not flower_pixels_visible(geo['hwnd'], icon_roi, GameCapture.roi_visible):
                    raise RuntimeError('花 Buff 被遮挡')
                if reading.frame_complete is not False:
                    self.last_icon = (identity, reading.hud_box or reading.box)
                    self.last_match_size = reading.box[2]
            elif self.last_icon:
                old_identity, box = self.last_icon
                if old_identity != identity:
                    self.last_icon = None
                    raise RuntimeError('游戏窗口已变化，重新识别花')
                x, y, w, h = box
                icon_roi = dict(left=roi['left']+x, top=roi['top']+y, width=w, height=h)
                if not flower_pixels_visible(geo['hwnd'], icon_roi, GameCapture.roi_visible):
                    raise RuntimeError('花 Buff 被其他窗口遮挡')
                clear_slots = self.vision.clear_buff_bar(frame, box)
                if clear_slots and all(flower_pixels_visible(geo['hwnd'],
                        dict(left=roi['left']+sx, top=roi['top']+sy, width=sw, height=sh),
                        GameCapture.roi_visible) for sx, sy, sw, sh in clear_slots):
                    reading = replace(reading, absence_confirmed=True)
            result = (epoch, captured, reading, None)
        except Exception as error:
            result = (epoch, time.monotonic(), None, str(error)[:100])
        self.capture_duration_ms = (time.monotonic()-started)*1000
        if not self.closed:
            try:
                self.results.put_nowait(result)
            except queue.Full:
                pass

    def poll(self, recording):
        if self.closed:
            return
        now = time.monotonic()
        active = bool(recording and self.enabled)
        if active != self.active:
            initial = self.active is None
            self.active = active
            self.epoch += 1
            self.hud_reference = None
            self.watch.unavailable('等待花 Buff' if active else '花提醒已暂停' if self.enabled else '花提醒已关闭')
            self.cadence.reset_phase()
            self.clear_absence_at = None
            if initial and active:
                self._restore_maintenance_forecast(now)
            else:
                self.pending_forecast_restore = None
            if not active:
                self.sound.close()
        try:
            epoch, captured, reading, error = self.results.get_nowait()
            self.busy = False
            if epoch == self.epoch and active and now-captured <= 3:
                if error:
                    self.clear_absence_at = None
                    if error in ('游戏窗口已变化，重新识别花', '未找到冒险岛怀旧服窗口',
                                 '游戏已最小化，请恢复窗口', '游戏窗口尺寸无效'):
                        self.hud_reference = None
                        self.watch.unavailable(error)
                        self.cadence.reset_phase()
                    else:
                        self.watch.occluded(error)
                else:
                    self.last_score = round(reading.score, 3)
                    if self.watch.observe(reading, captured):
                        self.last_alert = time.time()
                        self.last_alert_kind = 'buff_expiry'
                        if self.music:
                            self.sound.play()
                    if (reading.present and reading.frame_complete is not False
                            and self.watch.ending_armed):
                        # An unconfirmed expiry flash suspends the visible
                        # forecast through absence_confirmed=False, but must
                        # not erase its target or reset reminder latches.
                        new_clock = (self.watch.deadline is not None and self.cadence.ended_at is not None
                                     and self.watch.deadline > self.cadence.ended_at+5
                                     and self.watch.confirmed_at == captured and not self.watch.timer_rejected
                                     and (reading.seconds is None or reading.seconds > 2))
                        new_visual = self.watch.visual_source == 'confirmed_icon_refresh'
                        if self.cadence.end_source != 'expired_clock' or new_clock or new_visual:
                            self.cadence.cancel()
                    self.clear_absence_at = (captured if reading.absence_confirmed and
                                             self.watch.absence_confirmed_at is not None else None)
                    if (reading.present and reading.hud_png and reading.frame_complete is True
                            and not self.watch.timer_rejected):
                        self.hud_reference = reading
        except queue.Empty:
            pass
        self._remember_ending(now)
        if self.cadence.ended_at is None and self._expired_clock_ready(now):
            # This starts only a prediction, never a persisted actual ending.
            self.cadence.end(self.watch.deadline, estimated=True)
        if active and self.watch.check_due(now):
            self.last_alert = time.time()
            self.last_alert_kind = 'buff_expiry'
            if self.music:
                self.sound.play()
        if active and self.cadence.ended_at is not None:
            fresh = (self.watch.absence_confirmed_at is not None and self.watch.last_ended_at is not None
                     and self.clear_absence_at is not None and now-self.clear_absence_at <= 3)
            # A disputed old clock can still label a visual forecast; it must
            # not emit audio until new evidence resolves the possible refresh.
            clock_audio = self._clock_forecast_visible(now) and not self.watch.timer_disputed
            if self.cadence.check_due(now, fresh or clock_audio):
                self.last_alert = time.time()
                self.last_alert_kind = 'next_application'
                if self.music:
                    self.sound.play()
        if active and not self.busy and now >= self.next_capture:
            self.busy = True
            self.next_capture = now+self.capture_interval
            threading.Thread(target=self._capture, args=(self.epoch,), daemon=True,
                             name='flower-buff').start()

    def snapshot(self):
        now = time.monotonic()
        result = self.watch.snapshot(now)
        reading = self.watch.last
        # Drop pixels on absence, capture errors, pause and stale frames. The
        # existing explicitly estimated countdown can still cover HUD occlusion.
        result['hud_png'] = (reading.hud_png if self.active and reading is not None and
                             self.watch.last_at is not None and now-self.watch.last_at <= 3 and
                             not self.watch.timer_rejected and reading.frame_complete is not False else None)
        if (result['hud_png'] and reading.seconds is None and reading.minutes is None
                and (result.get('seconds') is not None or result.get('minutes') is not None
                     or result.get('timer_label'))):
            # A fresh icon without readable digits must not hide the running
            # timer. Use its retained artwork with the clock overlay instead.
            result['hud_png'] = None
        reference = self.hud_reference
        if not self.active or result['state'] not in ('active', 'soon', 'present'):
            self.hud_reference = reference = None
        result['hud_reference'] = (dict(png=reference.hud_png, box=reference.box,
                                       hud_box=reference.hud_box, seconds=reference.seconds,
                                       minutes=reference.minutes)
                                   if reference is not None and not result['hud_png'] else None)
        result.update(enabled=self.enabled, music=self.music, last_alert=self.last_alert,
                      last_alert_kind=self.last_alert_kind,
                      icon_score=self.last_score, audio_error=self.sound.error)
        result['sampling'] = dict(target_interval_ms=round(self.capture_interval*1000),
                                  poll_interval_ms=self.poll_interval_ms,
                                  last_interval_ms=self.capture_spacing_ms,
                                  last_analysis_ms=self.capture_duration_ms)
        result['next_application'] = (self.cadence.snapshot(now)
                                      if self._forecast_visible(now, result) else None)
        result['normal_cycle_seconds'] = self.cadence.normal_period()
        result['normal_cycle_samples'] = 0
        result['cadence_save_error'] = self.cadence_save_error
        elapsed = (max(0, int(time.time()-self.last_ended_at))
                   if self.last_ended_at is not None else None)
        elapsed_text = ('—' if elapsed is None else
                        f'{elapsed//3600:02}:{elapsed//60%60:02}:{elapsed%60:02}' if elapsed >= 3600 else
                        f'{elapsed//60:02}:{elapsed%60:02}')
        result.update(last_ended_at=self.last_ended_at, last_ended_source=self.last_ended_source,
                      last_ended_text=(format_time(self.last_ended_at, '%m-%d %H:%M:%S')
                                       if self.last_ended_at is not None else '暂无记录'),
                      last_ended_elapsed_seconds=elapsed, last_ended_elapsed_text=elapsed_text,
                      ended_save_error=self.ended_save_error)
        prediction = result['next_application']
        if prediction:
            phase = f'断花 {elapsed_text}' if result['absence_confirmed'] else '此前计时已到'
            result['text'] += f' · {phase} · {prediction["label"]} {prediction["text"]}'
        return result

    def close(self):
        if self.ended_save_error and self.last_ended_at is not None:
            self._save_ending()
        self.closed = True
        self.epoch += 1
        self.sound.close()
