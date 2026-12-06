use std::collections::{BTreeSet, HashMap};
use std::sync::LazyLock;

use regex::Regex;
use serde::{Deserialize, Serialize};
use unicode_normalization::UnicodeNormalization;

#[derive(Deserialize, Serialize)]
pub struct Entry {
    pub id: String,
    pub question: String,
    pub answer: String,
    #[serde(default)]
    aliases: Vec<String>,
    #[serde(default)]
    requires_answer_visible: bool,
    source: String,
}

#[derive(Deserialize)]
pub struct Bank {
    entries: Vec<Entry>,
}

#[derive(Serialize)]
pub struct Match<'a> {
    pub status: &'static str,
    pub entry: Option<&'a Entry>,
    pub score: f64,
    pub alternatives: Vec<&'a Entry>,
}

fn normalize(text: &str) -> String {
    text.nfkc()
        .flat_map(char::to_lowercase)
        .filter(|c| {
            c.is_ascii_lowercase() || c.is_ascii_digit() || ('\u{4e00}'..='\u{9fff}').contains(c)
        })
        .collect()
}

fn visible(answer: &str, raw: &str) -> bool {
    let clean = |v: &str| {
        normalize(v)
            .replace("hp", "血量")
            .replace("mp", "魔量")
            .replace("降低", "减少")
            .replace("回复", "恢复")
            .replace("飘飘猪", "漂漂猪")
    };
    clean(raw).contains(&clean(answer))
}

static FILLER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
    "第[一二三四五六七八九十0-9]+[个道]?(?:问题|题)|下面中|下列|以下|下面|哪一个|哪个|什么|是谁|是多少|请问").unwrap()
});
static OPTION: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^\s*[1-9a-eA-E][.、．:：)）]\s*").unwrap());

fn fuzzy_text(text: &str) -> Vec<char> {
    let mut value = normalize(text);
    for (from, to) in [
        ("阿尔法部队的队员", "阿尔法队员"),
        ("阿尔法部队", "阿尔法"),
        ("不属于", "不是"),
        ("不能看到", "看不到"),
        ("不能见到", "看不到"),
        ("看不见", "看不到"),
        ("见不到", "看不到"),
        ("没有出现", "看不到"),
        ("掉落", "爆出"),
        ("战利品", "物品"),
        ("级别", "等级"),
        ("回复", "恢复"),
    ] {
        value = value.replace(from, to);
    }
    FILLER.replace_all(&value, "").chars().collect()
}

// Same longest contiguous block and earliest-index tie breaking as
// SequenceMatcher(autojunk=False), recursively applied to the two remainders.
fn blocks(a: &[char], b: &[char]) -> Vec<(usize, usize, usize)> {
    let mut pending = vec![(0, a.len(), 0, b.len())];
    let mut matched = Vec::new();
    while let Some((al, ah, bl, bh)) = pending.pop() {
        let mut lengths = vec![0; bh - bl + 1];
        let mut best = (al, bl, 0);
        for (i, &c) in a.iter().enumerate().take(ah).skip(al) {
            let mut diagonal = 0;
            for j in bl..bh {
                let slot = &mut lengths[j - bl + 1];
                let old = *slot;
                *slot = if c == b[j] { diagonal + 1 } else { 0 };
                diagonal = old;
                if *slot > best.2 {
                    best = (i + 1 - *slot, j + 1 - *slot, *slot);
                }
            }
        }
        let (i, j, n) = best;
        if n == 0 {
            continue;
        }
        matched.push(best);
        if al < i && bl < j {
            pending.push((al, i, bl, j));
        }
        if i + n < ah && j + n < bh {
            pending.push((i + n, ah, j + n, bh));
        }
    }
    matched.sort_unstable();
    let mut merged: Vec<(usize, usize, usize)> = Vec::new();
    for (i, j, n) in matched {
        if let Some(last) = merged.last_mut()
            && last.0 + last.2 == i
            && last.1 + last.2 == j
        {
            last.2 += n;
        } else {
            merged.push((i, j, n));
        }
    }
    merged
}

fn ratio(a: &[char], b: &[char]) -> f64 {
    let matches: usize = blocks(a, b).iter().map(|block| block.2).sum();
    2.0 * matches as f64 / (a.len() + b.len()) as f64
}

fn compatible(q: &str, s: &str) -> bool {
    ["不", "没", "无", "最", "高", "低", "正确", "错误"]
        .iter()
        .all(|w| q.matches(w).count() == s.matches(w).count())
        && q.split(|c: char| !c.is_ascii_digit())
            .filter(|w| !w.is_empty())
            .eq(s
                .split(|c: char| !c.is_ascii_digit())
                .filter(|w| !w.is_empty()))
}

fn best_span(question: &str, text: &[char]) -> f64 {
    let normalized = normalize(question);
    let q: Vec<_> = normalized.chars().collect();
    if q.len() < 8 || (text.len() as f64) < q.len() as f64 * 0.85 {
        return 0.0;
    }
    let mut best: f64 = 0.0;
    for n in (q.len() - 2).max(8)..=q.len() + 2 {
        for span in text.windows(n) {
            if compatible(&normalized, &span.iter().collect::<String>()) {
                best = best.max(ratio(&q, span));
            }
        }
    }
    best
}

fn fuzzy_score(stem: &str, observed: &[char]) -> f64 {
    let q = fuzzy_text(stem);
    if q.len() < 4 || observed.len() < 4 {
        return 0.0;
    }
    let mut starts = BTreeSet::from([0]);
    for (a, b, _) in blocks(&q, observed) {
        starts.insert(b.saturating_sub(a));
        starts.insert(b);
    }
    let mut counts = HashMap::new();
    for &c in &q {
        *counts.entry(c).or_insert(0_usize) += 1;
    }
    let mut best: f64 = 0.0;
    for start in starts {
        for factor in [1.0, 0.7, 1.3] {
            let len = (q.len() as f64 * factor).round_ties_even() as usize;
            let span = &observed[start..(start + len).min(observed.len())];
            let mut left = counts.clone();
            let mut common = 0;
            for c in span {
                if let Some(count) = left.get_mut(c)
                    && *count > 0
                {
                    *count -= 1;
                    common += 1;
                }
            }
            if common >= 4 && common as f64 / q.len() as f64 >= 0.45 {
                best = best.max(
                    0.75 * ratio(&q, span) + 0.5 * common as f64 / (q.len() + span.len()) as f64,
                );
            }
        }
    }
    best
}

impl Bank {
    pub fn bundled() -> serde_json::Result<Self> {
        let raw = include_str!("../../assets/third-job-quiz-cn.json");
        serde_json::from_str(raw.trim_start_matches('\u{feff}'))
    }

    pub fn lookup(&self, text: &str, confidence: f64) -> Match<'_> {
        self.evaluate(text, Some(confidence))
    }

    pub fn suggest(&self, text: &str) -> Match<'_> {
        self.evaluate(text, None)
    }

    fn evaluate(&self, text: &str, confidence: Option<f64>) -> Match<'_> {
        let empty = |status| Match {
            status,
            entry: None,
            score: 0.0,
            alternatives: vec![],
        };
        if confidence.is_some_and(|c| !c.is_finite() || c <= 0.0) || text.chars().count() > 1800 {
            return empty("uncertain");
        }
        let normalized: Vec<_> = normalize(text).chars().collect();
        if normalized.len() < 8 {
            return empty("no_match");
        }
        if confidence.is_some_and(|c| c >= 0.80) {
            let mut scored: Vec<_> = self
                .entries
                .iter()
                .map(|e| {
                    let best = std::iter::once(&e.question)
                        .chain(&e.aliases)
                        .map(|q| best_span(q, &normalized))
                        .fold(0.0, f64::max);
                    (best, e)
                })
                .collect();
            scored.sort_by(|a, b| b.0.total_cmp(&a.0));
            if let Some(&(score, e)) = scored.first()
                && score >= 0.92
                && scored
                    .iter()
                    .all(|(s, other)| e.answer == other.answer || score - s >= 0.055)
                && (!e.requires_answer_visible || visible(&e.answer, text))
            {
                return Match {
                    status: "matched",
                    entry: Some(e),
                    score,
                    alternatives: vec![],
                };
            }
        }
        let stem = text
            .split(['?', '？'])
            .next()
            .unwrap_or("")
            .lines()
            .filter(|l| !OPTION.is_match(l))
            .collect::<Vec<_>>()
            .join("\n");
        let observed = fuzzy_text(&stem);
        let mut candidates: Vec<_> = self
            .entries
            .iter()
            .filter_map(|e| {
                let best = std::iter::once(&e.question)
                    .chain(&e.aliases)
                    .map(|q| fuzzy_score(q, &observed))
                    .fold(0.0, f64::max);
                (best >= 0.52).then(|| {
                    (
                        (best + if visible(&e.answer, text) { 0.04 } else { 0.0 }).min(1.0),
                        e,
                    )
                })
            })
            .collect();
        candidates.sort_by(|a, b| b.0.total_cmp(&a.0));
        let Some(&(score, e)) = candidates.first() else {
            return empty("no_match");
        };
        let alternatives = candidates
            .iter()
            .skip(1)
            .filter(|(s, row)| score - s <= 0.10 && row.answer != e.answer)
            .map(|(_, row)| *row)
            .take(2)
            .collect();
        Match {
            status: "uncertain",
            entry: Some(e),
            score,
            alternatives,
        }
    }
}
