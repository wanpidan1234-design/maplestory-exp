use std::collections::VecDeque;

use serde::Serialize;

pub const WINDOWS: [u32; 5] = [60, 120, 300, 600, 1800];

#[derive(Default, Debug)]
pub struct Rates {
    last_wall: Option<f64>,
    observed: f64,
    events: VecDeque<(f64, u64)>,
    gaps: VecDeque<f64>,
    trend_has_gaps: bool,
    segment: u64,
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
            gaps: saved.gap_ages.iter().map(|age| observed - age).collect(),
            trend_has_gaps: saved.trend_has_gaps,
            segment: saved.segment + 1,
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
            self.segment = self.segment.saturating_add(1);
            return true;
        }
        self.observed += dt;
        let weight = -(-std::f64::consts::LN_2 * dt / 30.0).exp_m1();
        self.weighted = self.weighted * (1.0 - weight) + weight * 60.0 * gain as f64 / dt;
        self.weight = self.weight * (1.0 - weight) + weight;
        if missing {
            self.gaps.push_back(self.observed);
            self.trend_has_gaps = true;
        }
        while self
            .gaps
            .front()
            .is_some_and(|at| *at <= self.observed - 1800.0)
        {
            self.gaps.pop_front();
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
                has_gaps: self.gaps.back().is_some_and(|at| *at > start),
            }
        })
    }
    pub(crate) fn snapshot(&self) -> serde_json::Value {
        serde_json::json!({"window_algorithm":"observed_window_v1","trend_algorithm":"time_ewma_v1",
            "half_life_seconds":30.0,"max_gap_seconds":5.0,"segment":self.segment,
            "observed_seconds":self.observed,"numerator":self.weighted,"weight":self.weight,
            "events":self.events.iter().map(|(t,v)|(self.observed-t,*v)).collect::<Vec<_>>(),
            "gap_ages":self.gaps.iter().map(|t|self.observed-t).collect::<Vec<_>>(),"trend_has_gaps":self.trend_has_gaps})
    }
}
