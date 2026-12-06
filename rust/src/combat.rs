//! Track observations in client pixels. A frame boundary owns its own matches.
use serde::{Deserialize, Serialize};

#[derive(Deserialize)]
pub struct Damage {
    pub kind: String,
    pub value: u64,
    pub score: f64,
    #[serde(rename = "box")]
    pub bounds: [f64; 4],
    pub source: Option<String>,
}
#[derive(Deserialize)]
pub struct Bar {
    pub name: Option<String>,
    pub empty: bool,
    #[serde(rename = "box")]
    pub bounds: [f64; 4],
}
#[derive(Deserialize)]
pub struct Vitals {
    pub hp: Option<[u64; 2]>,
    pub mp: Option<[u64; 2]>,
}
#[derive(Serialize)]
pub struct Effect {
    pub kind: String,
    pub amount: u64,
    pub track: Option<u64>,
    pub name: Option<String>,
}

#[derive(Default)]
struct Vital {
    last: Option<(f64, [u64; 2])>,
    candidate: Option<[u64; 2]>,
    committed: Option<[u64; 2]>,
}
impl Vital {
    fn feed(&mut self, at: f64, reading: Option<[u64; 2]>, name: &str, output: &mut Vec<Effect>) {
        if self.last.is_some_and(|(t, _)| at - t > 2.0) {
            self.committed = None;
            self.candidate = None;
        }
        let Some(value) = reading else {
            self.candidate = None;
            return;
        };
        self.last = Some((at, value));
        if self.candidate.replace(value) != Some(value) {
            return;
        }
        if let Some([old, cap]) = self.committed.replace(value)
            && cap == value[1]
            && old != value[0]
        {
            let sign = if value[0] > old { "restored" } else { "spent" };
            output.push(Effect {
                kind: format!("{name}_{sign}"),
                amount: value[0].abs_diff(old),
                track: None,
                name: None,
            });
        }
    }
}

// Counter.most_common in the reference preserves insertion order on ties.
fn vote<T: PartialEq>(votes: &mut Vec<(T, usize)>, value: T) {
    if let Some((_, n)) = votes.iter_mut().find(|(key, _)| *key == value) {
        *n += 1;
    } else {
        votes.push((value, 1));
    }
}
fn leader<T>(votes: &[(T, usize)]) -> Option<(&T, usize)> {
    votes
        .iter()
        .rev()
        .max_by_key(|(_, n)| *n)
        .map(|(v, n)| (v, *n))
}

struct Float {
    id: u64,
    kind: String,
    first: f64,
    last: f64,
    bounds: [f64; 4],
    votes: Vec<(u64, usize)>,
    counted: Option<u64>,
}
#[derive(Default)]
pub struct Combat {
    last: Option<f64>,
    next_id: u64,
    hp: Vital,
    mp: Vital,
    floats: Vec<Float>,
}

fn distance(a: [f64; 4], b: [f64; 4]) -> f64 {
    (a[0] + a[2] / 2.0 - b[0] - b[2] / 2.0).hypot(a[1] + a[3] / 2.0 - b[1] - b[3] / 2.0)
}

impl Combat {
    pub fn feed(
        &mut self,
        at: f64,
        vitals: Option<Vitals>,
        mut damage: Vec<Damage>,
    ) -> Vec<Effect> {
        let mut events = vec![];
        if self.last.is_some_and(|t| at - t > 1.0) {
            self.hp = Vital::default();
            self.mp = Vital::default();
            self.floats.clear();
        }
        self.last = Some(at);
        if let Some(v) = vitals {
            self.hp.feed(at, v.hp, "hp", &mut events);
            self.mp.feed(at, v.mp, "mp", &mut events);
        }
        damage.sort_by(|a, b| b.score.total_cmp(&a.score));
        let mut matched = std::collections::HashSet::new();
        for d in damage {
            let candidate = self
                .floats
                .iter()
                .enumerate()
                .filter(|(_, t)| {
                    !matched.contains(&t.id)
                        && t.kind == d.kind
                        && t.counted.is_none_or(|v| v == d.value)
                        && at - t.last < 0.5
                        && distance(t.bounds, d.bounds) < 40.0_f64.max(d.bounds[3] * 1.2)
                })
                .min_by(|(_, a), (_, b)| {
                    distance(a.bounds, d.bounds).total_cmp(&distance(b.bounds, d.bounds))
                })
                .map(|(i, _)| i);
            let idx = candidate.unwrap_or_else(|| {
                self.next_id += 1;
                self.floats.push(Float {
                    id: self.next_id,
                    kind: d.kind,
                    first: at,
                    last: at,
                    bounds: d.bounds,
                    votes: vec![],
                    counted: None,
                });
                self.floats.len() - 1
            });
            let track = &mut self.floats[idx];
            matched.insert(track.id);
            track.bounds = d.bounds;
            track.last = at;
            vote(&mut track.votes, d.value);
            let (&best, count) = leader(&track.votes).unwrap();
            let decisive =
                d.source.as_deref() == Some("classic-glyphs") && d.score >= 0.92 && d.value >= 10;
            if track.counted.is_none() && (decisive || count >= 2 && at - track.first >= 0.06) {
                let value = if decisive { d.value } else { best };
                track.counted = Some(value);
                events.push(Effect {
                    kind: track.kind.clone(),
                    amount: value,
                    name: None,
                    track: Some(track.id),
                });
            }
        }
        self.floats.retain(|t| at - t.last < 0.65);
        events
    }
}

struct Monster {
    id: u64,
    last: f64,
    bounds: [f64; 4],
    alive: u8,
    zeros: u8,
    since: Option<f64>,
    counted: Option<String>,
    names: Vec<(String, usize)>,
}
#[derive(Default)]
pub struct Monsters {
    last: Option<f64>,
    next_id: u64,
    tracks: Vec<Monster>,
}
pub const UNKNOWN: &str = "未识别怪物";

impl Monsters {
    pub fn feed(&mut self, at: f64, bars: Vec<Bar>, moving: bool, scale: f64) -> Vec<Effect> {
        if moving || self.last.is_some_and(|t| at - t > 0.6) {
            self.tracks.clear();
        }
        self.last = Some(at);
        let mut events = vec![];
        let mut matched = std::collections::HashSet::new();
        for bar in bars {
            let mut choices: Vec<_> = self
                .tracks
                .iter()
                .enumerate()
                .filter_map(|(i, t)| {
                    let age = at - t.last;
                    let distance = (bar.bounds[0] - t.bounds[0]).hypot(bar.bounds[1] - t.bounds[1]);
                    (!matched.contains(&t.id)
                        && age <= 0.75
                        && distance < 65.0_f64.max(200.0 * age) * scale)
                        .then_some((distance, i))
                })
                .collect();
            choices.sort_by(|a, b| a.0.total_cmp(&b.0));
            let index = if !choices.is_empty()
                && (choices.len() == 1 || choices[1].0 - choices[0].0 > 12.0 * scale)
            {
                choices[0].1
            } else {
                self.next_id += 1;
                self.tracks.push(Monster {
                    id: self.next_id,
                    last: at,
                    bounds: bar.bounds,
                    alive: 0,
                    zeros: 0,
                    since: None,
                    counted: None,
                    names: vec![],
                });
                self.tracks.len() - 1
            };
            let t = &mut self.tracks[index];
            matched.insert(t.id);
            t.last = at;
            t.bounds = bar.bounds;
            if let Some(name) = bar.name.filter(|n| !n.is_empty()) {
                vote(&mut t.names, name);
            }
            if bar.empty {
                t.zeros = t.zeros.saturating_add(1);
                t.since.get_or_insert(at);
            } else {
                t.alive = t.alive.saturating_add(1);
                t.zeros = 0;
                t.since = None;
            }
            let name = leader(&t.names)
                .filter(|(_, n)| *n >= 2)
                .map(|(n, _)| n.as_str());
            let kill = !moving
                && t.counted.is_none()
                && t.alive >= 2
                && t.zeros >= 2
                && t.since.is_some_and(|s| at - s >= 0.08);
            let rename =
                t.counted.as_deref() == Some(UNKNOWN) && name.is_some_and(|v| v != UNKNOWN);
            if kill || rename {
                let value = name.unwrap_or(UNKNOWN).to_owned();
                t.counted = Some(value.clone());
                events.push(Effect {
                    kind: if kill { "kill" } else { "rename" }.into(),
                    amount: u64::from(kill),
                    track: Some(t.id),
                    name: Some(value),
                });
            }
        }
        self.tracks.retain(|t| at - t.last < 0.9);
        events
    }
}
