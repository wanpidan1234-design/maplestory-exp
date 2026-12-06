use std::collections::VecDeque;

use serde::Serialize;

pub const WINDOWS: [u32; 5] = [60, 120, 300, 600, 1800];

#[derive(Default, Debug)]
pub struct Rates {
    last_wall: Option<f64>,
    observed: f64,
    events: VecDeque<(f64, u64)>,
    last_missing: Option<f64>,
    weighted: f64,
    weight: f64,
}

#[derive(Serialize)]
pub struct Window {
    pub seconds: u32,
    pub observed_seconds: f64,
    pub per_minute: Option<f64>,
    pub has_gaps: bool,
}

impl Rates {
    pub(crate) fn from_frozen(saved: crate::resume::FrozenRates) -> Self {
        let observed = saved.observed_seconds;
        Self {
            observed,
            last_wall: None,
            weighted: saved.numerator,
            weight: saved.weight,
            last_missing: saved.gap_ages.last().map(|age| observed - age),
            events: saved
                .events
                .into_iter()
                .map(|(age, gain)| (observed - age, gain))
                .collect(),
        }
    }
    pub fn anchor(&mut self, at: f64) {
        self.last_wall = Some(at);
    }

    pub fn advance(&mut self, at: f64, gain: u64, missing: bool) -> bool {
        let Some(previous) = self.last_wall else {
            self.anchor(at);
            return true;
        };
        let dt = at - previous;
        if dt <= 0.0 || !dt.is_finite() {
            return false;
        }
        self.anchor(at);
        if dt > 5.0 {
            return true;
        }
        self.observed += dt;
        let weight = -(-std::f64::consts::LN_2 * dt / 30.0).exp_m1();
        self.weighted = self.weighted * (1.0 - weight) + weight * 60.0 * gain as f64 / dt;
        self.weight = self.weight * (1.0 - weight) + weight;
        if missing {
            self.last_missing = Some(self.observed);
        }
        if gain > 0 {
            self.events.push_back((self.observed, gain));
        }
        while self
            .events
            .front()
            .is_some_and(|(time, _)| *time <= self.observed - 1800.0)
        {
            self.events.pop_front();
        }
        false
    }

    pub fn trend(&self) -> Option<f64> {
        (self.weight > 0.0).then(|| self.weighted / self.weight)
    }

    pub fn windows(&self) -> [Window; 5] {
        WINDOWS.map(|seconds| {
            let start = self.observed - f64::from(seconds);
            let duration = self.observed.min(f64::from(seconds));
            let sum: u128 = self
                .events
                .iter()
                .rev()
                .take_while(|(time, _)| *time > start)
                .map(|(_, gain)| u128::from(*gain))
                .sum();
            Window {
                seconds,
                observed_seconds: duration,
                per_minute: (duration > 0.0).then(|| 60.0 * sum as f64 / duration),
                has_gaps: self.last_missing.is_some_and(|at| at > start),
            }
        })
    }
}
