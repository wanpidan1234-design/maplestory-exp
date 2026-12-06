use crate::ledger::{Ledger, Mode};

#[derive(Default)]
pub struct AutoLevel {
    level: Option<u16>,
    candidate: Option<u16>,
    votes: u32,
    since: f64,
    last_frame: Option<f64>,
    last_percent: Option<f64>,
    waiting: Option<f64>,
}

impl AutoLevel {
    pub fn feed(
        &mut self,
        ledger: &mut Ledger,
        at: f64,
        value: u64,
        cap: Option<u64>,
        level: Option<u16>,
        percent: Option<f64>,
    ) -> (&'static str, u64) {
        if !at.is_finite()
            || self.last_frame.is_some_and(|last| at <= last)
            || ledger.last.is_some_and(|last| at <= last)
        {
            return ("stale", 0);
        }
        if matches!(ledger.mode, Mode::Paused | Mode::BlockedPaused) {
            return ("paused", 0);
        }
        if ledger.mode == Mode::Blocked {
            return ("blocked", 0);
        }
        if level.is_none() {
            self.candidate = None;
            self.votes = 0;
        } else if level != self.candidate || self.last_frame.is_none_or(|t| at - t > 2.0) {
            self.candidate = level;
            self.votes = 1;
            self.since = at;
        } else {
            self.votes = self.votes.saturating_add(1);
        }
        self.last_frame = Some(at);
        let stable = self.votes >= 3 && at - self.since >= 0.5;
        if self.level.is_none() && stable {
            self.level = level;
        }
        let drop = ledger.mode == Mode::Tracking && value < ledger.previous;
        let changed = self.level.zip(level).is_some_and(|(a, b)| a != b);
        if drop || changed || self.waiting.is_some() {
            let waited = at - *self.waiting.get_or_insert(at);
            let next = self
                .level
                .zip(level)
                .is_some_and(|(a, b)| a.checked_add(1) == Some(b));
            let reset = self
                .last_percent
                .zip(percent)
                .is_none_or(|(old, new)| new < old);
            if stable && next && drop && reset {
                let tail = ledger.cap.and_then(|cap| cap.checked_sub(ledger.previous));
                let Some(delta) = tail.unwrap_or(0).checked_add(value) else {
                    return ("overflow", 0);
                };
                let Some(total) = ledger.total.checked_add(delta) else {
                    return ("overflow", 0);
                };
                ledger.total = total;
                ledger.confirmed_levels += 1;
                if tail.is_none() {
                    ledger.level_gaps += 1;
                }
                ledger.rates.advance(at, delta, tail.is_none());
                ledger.last = Some(at);
                ledger.cap = cap;
                ledger.previous = value;
                self.level = level;
                self.waiting = None;
                self.last_percent = percent;
                return (
                    if tail.is_none() {
                        "auto_level_gap"
                    } else {
                        "auto_level"
                    },
                    delta,
                );
            }
            if !drop && !changed && level == self.level && stable {
                self.waiting = None;
            } else if next && !stable || !next && waited < if level.is_none() { 8.0 } else { 3.0 } {
                return ("level_pending", 0);
            } else {
                ledger.mode = Mode::Blocked;
                return (
                    if changed {
                        "level_mismatch"
                    } else {
                        "decrease"
                    },
                    0,
                );
            }
        }
        let result = ledger.sample(at, value, cap, false);
        if matches!(result.0, "baseline" | "ok" | "gap") {
            self.last_percent = percent;
        }
        result
    }
}
