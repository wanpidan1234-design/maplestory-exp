"""Forecast one application 120 seconds after the current buff ends."""
import math


class FlowerCadence:
    thresholds = (20, 10, 5)
    period_seconds = 120

    def __init__(self):
        self.ended_at = self.target = None
        self.period_at_end = None
        self.end_source = None
        self.alerted = set()
        self.last_threshold = None

    def normal_period(self):
        return self.period_seconds

    def cancel(self):
        self.ended_at = self.target = self.period_at_end = None
        self.end_source = None
        self.alerted.clear()
        self.last_threshold = None

    def reset_phase(self):
        self.cancel()

    def end(self, ended_at, *, estimated=False):
        if not estimated and self.end_source == 'expired_clock':
            # Later absence evidence confirms this phase; do not move an
            # already displayed forecast or replay consumed reminder tiers.
            self.end_source = 'confirmed_absence'
            return
        if self.ended_at == ended_at:
            return
        self.cancel()
        self.ended_at = ended_at
        self.end_source = 'expired_clock' if estimated else 'confirmed_absence'
        self.period_at_end = self.normal_period()
        self.target = ended_at+self.period_at_end

    def check_due(self, now, allowed):
        if not allowed or self.target is None:
            return False
        remaining = self.target-now
        due = [v for v in self.thresholds if 0 < remaining <= v]
        if not due or min(due) in self.alerted:
            return False
        self.alerted.update(due)
        self.last_threshold = min(due)
        return True

    def snapshot(self, now):
        if self.ended_at is None:
            return None
        remaining = self.target-now
        elapsed = max(0, int(-remaining))
        seconds = max(0, math.ceil(remaining))
        value = elapsed if remaining <= 0 else seconds
        return dict(state='overdue' if remaining <= 0 else 'countdown',
                    label='预计已过' if remaining <= 0 else '预计下次',
                    text=f'{value//60:02}:{value%60:02}', seconds=seconds,
                    remaining_seconds=remaining, period_seconds=round(self.period_at_end, 2),
                    samples=0, source='fixed_120_seconds',
                    trigger=self.end_source,
                    alerted_thresholds=sorted(self.alerted, reverse=True),
                    last_alert_threshold=self.last_threshold)
