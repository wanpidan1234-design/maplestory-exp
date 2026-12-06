//! Decode version 1 Python checkpoints into detached data before changing a ledger.
use crate::{
    ledger::{Ledger, Mode},
    rates::Rates,
};
use serde::Deserialize;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Checkpoint {
    schema: String,
    version: u32,
    total: u64,
    pub elapsed: f64,
    pub estimated: bool,
    pub confirmed_levels: u64,
    pub level_gaps: u64,
    rates: Option<FrozenRates>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct FrozenRates {
    window_algorithm: String,
    trend_algorithm: String,
    half_life_seconds: f64,
    max_gap_seconds: f64,
    pub(crate) observed_seconds: f64,
    pub(crate) numerator: f64,
    pub(crate) weight: f64,
    pub(crate) segment: u64,
    pub(crate) events: Vec<(f64, u64)>,
    #[serde(default)]
    pub(crate) gap_ages: Vec<f64>,
    #[serde(default)]
    pub(crate) trend_has_gaps: bool,
}

fn valid_ages(values: impl Iterator<Item = f64>, duration: f64) -> bool {
    let mut previous = f64::INFINITY;
    for age in values {
        if !age.is_finite()
            || !(0.0..1800.0).contains(&age)
            || age > duration
            || duration == 0.0
            || age >= previous
        {
            return false;
        }
        previous = age;
    }
    true
}

impl Checkpoint {
    pub fn parse(json: &str) -> Result<Self, Box<dyn std::error::Error>> {
        let saved: Self = serde_json::from_str(json)?;
        if saved.schema != "maple_exp_tracker_resume"
            || saved.version != 1
            || saved.elapsed < 0.0
            || saved.level_gaps > saved.confirmed_levels
        {
            return Err("invalid resume header".into());
        }
        if let Some(r) = &saved.rates {
            let expected = -(-std::f64::consts::LN_2 * r.observed_seconds / 30.0).exp_m1();
            let weight_matches = (expected - r.weight).abs()
                <= 1e-12_f64.max(1e-8 * r.weight.abs().max(expected.abs()));
            if r.window_algorithm != "observed_window_v1"
                || r.trend_algorithm != "time_ewma_v1"
                || r.half_life_seconds != 30.0
                || r.max_gap_seconds != 5.0
                || r.observed_seconds < 0.0
                || r.numerator < 0.0
                || !(0.0..=1.0).contains(&r.weight)
                || !weight_matches
                || (r.weight == 0.0 && (r.observed_seconds != 0.0 || r.numerator != 0.0))
                || (r.weight > 0.0 && !(r.numerator / r.weight).is_finite())
                || r.segment == u64::MAX
                || (!r.gap_ages.is_empty() && !r.trend_has_gaps)
                || !valid_ages(r.gap_ages.iter().copied(), r.observed_seconds)
                || !valid_ages(r.events.iter().map(|v| v.0), r.observed_seconds)
                || r.events.iter().any(|(_, gain)| *gain == 0)
                || r.events
                    .iter()
                    .map(|(_, gain)| u128::from(*gain))
                    .sum::<u128>()
                    > u128::from(saved.total)
            {
                return Err("invalid resume rate snapshot".into());
            }
        }
        Ok(saved)
    }

    pub fn total(&self) -> u64 {
        self.total
    }

    pub fn into_ledger(self) -> Ledger {
        Ledger {
            total: self.total,
            confirmed_levels: self.confirmed_levels,
            level_gaps: self.level_gaps,
            estimated: self.estimated,
            mode: Mode::Frozen,
            rates: self.rates.map(Rates::from_frozen).unwrap_or_default(),
            ..Ledger::default()
        }
    }
}
