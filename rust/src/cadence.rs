//! One prediction per observed ending. Times are monotonic seconds.
#[derive(Debug, Default, Clone)]
pub struct Forecast {
    ended_at: Option<f64>,
    estimated: bool,
    pub last_threshold: Option<u8>,
}

impl Forecast {
    pub fn end(&mut self, now: f64, estimated: bool) {
        if !now.is_finite() {
            return;
        }
        if self.estimated && !estimated {
            self.estimated = false;
        } else if self.ended_at != Some(now) {
            self.ended_at = Some(now);
            self.estimated = estimated;
            self.last_threshold = None;
        }
    }

    pub fn clear(&mut self) {
        *self = Self::default();
    }

    pub fn remaining(&self, now: f64) -> Option<f64> {
        self.ended_at.map(|end| end + 120.0 - now)
    }

    pub fn due(&mut self, now: f64, allowed: bool) -> Option<u8> {
        let remaining = self.remaining(now)?;
        if !allowed || remaining <= 0.0 {
            return None;
        }
        let tier = [5, 10, 20]
            .into_iter()
            .find(|&tier| remaining <= f64::from(tier))?;
        if self.last_threshold.is_some_and(|previous| previous <= tier) {
            return None;
        }
        self.last_threshold = Some(tier);
        Some(tier)
    }
}
