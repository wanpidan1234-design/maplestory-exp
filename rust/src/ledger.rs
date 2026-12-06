use crate::rates::Rates;

#[derive(Debug, Default, PartialEq, Eq, Clone, Copy)]
pub enum Mode {
    #[default]
    Baseline,
    Tracking,
    Paused,
    Frozen,
    Blocked,
    BlockedPaused,
}

#[derive(Default, Debug)]
pub struct Ledger {
    pub mode: Mode,
    pub total: u64,
    pub confirmed_levels: u64,
    pub level_gaps: u64,
    pub estimated: bool,
    pub rates: Rates,
    pub(crate) previous: u64,
    pub(crate) cap: Option<u64>,
    pub(crate) last: Option<f64>,
}

impl Ledger {
    pub fn mode_name(&self) -> &'static str {
        match self.mode {
            Mode::Baseline => "baseline",
            Mode::Tracking => "tracking",
            Mode::Frozen => "frozen",
            Mode::Paused => "paused",
            Mode::Blocked => "blocked",
            Mode::BlockedPaused => "blockedPaused",
        }
    }
    pub fn pause(&mut self) {
        self.mode = if matches!(self.mode, Mode::Blocked | Mode::BlockedPaused) {
            Mode::BlockedPaused
        } else {
            Mode::Paused
        };
        self.rates = Rates::default();
    }

    pub fn start(&mut self) {
        if self.mode == Mode::Paused {
            self.mode = Mode::Baseline;
        }
    }

    pub fn freeze(&mut self) {
        if matches!(self.mode, Mode::Tracking | Mode::Baseline) {
            self.mode = Mode::Frozen;
        }
    }

    pub fn sample(
        &mut self,
        at: f64,
        value: u64,
        cap: Option<u64>,
        rebase: bool,
    ) -> (&'static str, u64) {
        if !at.is_finite() || self.last.is_some_and(|last| at <= last) {
            return ("stale", 0);
        }
        if self.mode == Mode::Paused && !rebase {
            return ("paused", 0);
        }
        if matches!(self.mode, Mode::Blocked | Mode::BlockedPaused) && !rebase {
            return ("blocked", 0);
        }
        if self.mode != Mode::Tracking || rebase {
            if self.mode != Mode::Frozen || rebase {
                self.rates = Rates::default();
            }
            if matches!(self.mode, Mode::Paused | Mode::BlockedPaused) {
                self.mode = Mode::Paused;
            } else {
                self.rates.anchor(at);
                self.mode = Mode::Tracking;
            }
            self.previous = value;
            self.cap = cap;
            self.last = Some(at);
            return ("baseline", 0);
        }
        let Some(gain) = value.checked_sub(self.previous) else {
            self.last = Some(at);
            self.mode = Mode::Blocked;
            return ("decrease", 0);
        };
        let Some(total) = self.total.checked_add(gain) else {
            return ("overflow", 0);
        };
        let gap = self.rates.advance(at, gain, false);
        self.total = total;
        self.previous = value;
        self.cap = cap;
        self.last = Some(at);
        (if gap { "gap" } else { "ok" }, gain)
    }

    pub fn confirm(&mut self, at: f64, value: u64, cap: Option<u64>) -> Option<u64> {
        if !matches!(self.mode, Mode::Blocked | Mode::BlockedPaused)
            || !at.is_finite()
            || self.last.is_some_and(|last| at <= last)
        {
            return None;
        }
        let gain = self.cap?.checked_sub(self.previous)?.checked_add(value)?;
        self.total = self.total.checked_add(gain)?;
        self.confirmed_levels += 1;
        if self.mode == Mode::BlockedPaused {
            self.mode = Mode::Paused;
        } else {
            self.rates.advance(at, gain, false);
            self.mode = Mode::Tracking;
        }
        self.previous = value;
        self.cap = cap;
        self.last = Some(at);
        Some(gain)
    }
    pub(crate) fn checkpoint(&self, elapsed: f64) -> serde_json::Value {
        serde_json::json!({"schema":"maple_exp_tracker_resume","version":1,"total":self.total,
            "elapsed":elapsed,"estimated":self.estimated,"confirmed_levels":self.confirmed_levels,"level_gaps":self.level_gaps,
            "rates":if matches!(self.mode,Mode::Tracking | Mode::Frozen){Some(self.rates.snapshot())}else{None}})
    }
}
