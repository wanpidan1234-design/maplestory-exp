//! Pixel structure and same-frame voting for the experience field.
use crate::{
    level::hsv,
    recognition::{Prediction, Recognizer},
};
use image::{Rgb, RgbImage, imageops};
use regex::Regex;
use serde::Serialize;
use std::{collections::BTreeSet, error::Error, sync::LazyLock};

type Result<T> = std::result::Result<T, Box<dyn Error>>;
#[derive(Serialize, Debug, PartialEq, Clone, Copy)]
pub struct Reading {
    pub current: Option<u64>,
    pub cap: Option<u64>,
    pub percent: Option<f64>,
}

#[derive(Clone, Copy)]
struct Rect {
    x: u32,
    y: u32,
    w: u32,
    h: u32,
}
fn crop(i: &RgbImage, r: Rect) -> RgbImage {
    imageops::crop_imm(i, r.x, r.y, r.w, r.h).to_image()
}
fn mask(i: &RgbImage, predicate: impl Fn([u8; 3]) -> bool) -> RgbImage {
    RgbImage::from_fn(i.width(), i.height(), |x, y| {
        Rgb([if predicate(i.get_pixel(x, y).0) {
            255
        } else {
            0
        }; 3])
    })
}
fn binary(i: &RgbImage) -> RgbImage {
    mask(i, |[r, g, b]| {
        (9798 * u32::from(r) + 19235 * u32::from(g) + 3735 * u32::from(b) + 16384) >> 15 > 170
    })
}
fn neutral(i: &RgbImage) -> RgbImage {
    mask(i, |p| {
        let (_, s, v) = hsv(p);
        s <= 110 && v >= 170
    })
}
fn inverse(i: &RgbImage) -> RgbImage {
    RgbImage::from_fn(i.width(), i.height(), |x, y| {
        Rgb(i.get_pixel(x, y).0.map(|v| 255 - v))
    })
}
fn on(i: &RgbImage, x: u32, y: u32) -> bool {
    i.get_pixel(x, y)[0] != 0
}
fn bounds(m: &RgbImage) -> Option<Rect> {
    let (mut l, mut t) = m.dimensions();
    let (mut r, mut b) = (0, 0);
    for (x, y, p) in m.enumerate_pixels() {
        if p[0] != 0 {
            l = l.min(x);
            r = r.max(x + 1);
            t = t.min(y);
            b = b.max(y + 1);
        }
    }
    (l < r && t < b).then(|| Rect {
        x: l,
        y: t,
        w: r - l,
        h: b - t,
    })
}
fn border(i: &RgbImage, p: u32, bg: Rgb<u8>) -> RgbImage {
    let mut out = RgbImage::from_pixel(i.width() + 2 * p, i.height() + 2 * p, bg);
    imageops::replace(&mut out, i, p.into(), p.into());
    out
}
fn zoom(i: &RgbImage, f: u32) -> RgbImage {
    RgbImage::from_fn(i.width() * f, i.height() * f, |x, y| {
        *i.get_pixel(x / f, y / f)
    })
}
fn scale(n: u32, r: f64) -> u32 {
    (f64::from(n) * r).round_ties_even() as u32
}
fn variants(i: &RgbImage) -> Vec<RgbImage> {
    let m = binary(i);
    vec![i.clone(), zoom(&inverse(&m), 3), zoom(&m, 3)]
}
fn geometry(i: &RgbImage, spacing: bool, allow_right: bool) -> bool {
    let m = neutral(i);
    let Some(r) = bounds(&m) else {
        return false;
    };
    if r.x == 0
        || !allow_right && r.x + r.w == i.width()
        || r.y == 0
        || r.y + r.h == i.height()
        || f64::from(r.h) < 3.0_f64.max(f64::from(i.height()) * 0.25)
    {
        return false;
    }
    let mut last = None;
    for x in r.x..r.x + r.w {
        if (r.y..r.y + r.h).any(|y| on(&m, x, y)) {
            if spacing
                && last.is_some_and(|l| f64::from(x - l - 1) > 3.0_f64.max(f64::from(r.h) * 0.75))
            {
                return false;
            }
            last = Some(x);
        }
    }
    true
}

#[derive(Clone, Copy)]
struct Bracket {
    r: Rect,
    edge: u32,
}
enum Brackets {
    None,
    Invalid,
    Pair(Bracket, Option<Bracket>),
}
fn brackets(i: &RgbImage) -> Brackets {
    let (mut left, mut right) = (vec![], vec![]);
    let mut remaining = mask(i, |p| {
        let (h, s, v) = hsv(p);
        (25..=90).contains(&h) && s >= 85 && v >= 120
    });
    let (w, h) = i.dimensions();
    for y in 0..h {
        for x in 0..w {
            if !on(&remaining, x, y) {
                continue;
            }
            let mut points = vec![(x, y)];
            let mut pos = 0;
            remaining.put_pixel(x, y, Rgb([0; 3]));
            let (mut l, mut t, mut r, mut b) = (x, y, x + 1, y + 1);
            while pos < points.len() {
                let (px, py) = points[pos];
                pos += 1;
                l = l.min(px);
                r = r.max(px + 1);
                t = t.min(py);
                b = b.max(py + 1);
                for ny in py.saturating_sub(1)..=(py + 1).min(h - 1) {
                    for nx in px.saturating_sub(1)..=(px + 1).min(w - 1) {
                        if on(&remaining, nx, ny) {
                            remaining.put_pixel(nx, ny, Rgb([0; 3]));
                            points.push((nx, ny));
                        }
                    }
                }
            }
            let rect = Rect {
                x: l,
                y: t,
                w: r - l,
                h: b - t,
            };
            let height = f64::from(rect.h);
            if rect.w < 2
                || f64::from(rect.w) > 3.0_f64.max(height * 0.45)
                || height < 5.0_f64.max(f64::from(h) * 0.4)
            {
                continue;
            }
            let mut counts = vec![0_u32; rect.w as usize];
            for &(px, _) in &points {
                counts[(px - l) as usize] += 1;
            }
            let edge = scale(rect.h, 0.25).max(1);
            let arms = |col: u32| {
                points.iter().any(|&(px, py)| px == col && py < t + edge)
                    && points.iter().any(|&(px, py)| px == col && py >= b - edge)
            };
            let dense = |v: &u32| f64::from(*v) >= height * 0.7;
            let last = counts.len() - 1;
            if dense(&counts[0]) && f64::from(counts[last]) <= height * 0.5 && arms(r - 1) {
                left.push(Bracket {
                    r: rect,
                    edge: l + counts.iter().rposition(dense).unwrap() as u32 + 1,
                });
            }
            if dense(&counts[last]) && f64::from(counts[0]) <= height * 0.5 && arms(l) {
                right.push(Bracket {
                    r: rect,
                    edge: l + counts.iter().position(dense).unwrap() as u32,
                });
            }
        }
    }
    match (left.as_slice(), right.as_slice()) {
        ([], []) => Brackets::None,
        ([a], []) => Brackets::Pair(*a, None),
        ([a], [b]) => {
            let dx = f64::from(b.r.x) - f64::from(a.r.x);
            let height = f64::from(h);
            if dx > height * 0.8
                && dx < height * 8.0
                && f64::from(a.r.y.abs_diff(b.r.y)) <= 2.0_f64.max(height * 0.2)
                && f64::from(a.r.h.abs_diff(b.r.h)) <= 2.0_f64.max(height * 0.25)
            {
                Brackets::Pair(*a, Some(*b))
            } else {
                Brackets::Invalid
            }
        }
        _ => Brackets::Invalid,
    }
}

static PLAIN: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^[0-9]+(?: +[0-9]+)*$").unwrap());
static GROUPED: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^[0-9]{1,3}(?:,[0-9]{3})+$").unwrap());
fn normalize(raw: &str) -> Option<String> {
    let text = raw.trim_matches(' ');
    let (pattern, sep) = if text.contains(',') {
        (&*GROUPED, ',')
    } else {
        (&*PLAIN, ' ')
    };
    if !pattern.is_match(text) {
        return None;
    }
    let v = text.replace(sep, "");
    (1..=14).contains(&v.len()).then_some(v)
}
fn raw_digits(text: &str) -> bool {
    (1..=14).contains(&text.len()) && text.bytes().all(|b| b.is_ascii_digit())
}
fn qualifies(p: &Prediction, short: bool, threshold: f64) -> bool {
    if short {
        let n = p.text.len();
        (1..=3).contains(&n) && raw_digits(&p.text) && p.score * (n + 1) as f64 / n as f64 >= 0.90
    } else {
        p.score >= threshold
    }
}
fn absolute(i: &RgbImage, reader: &mut Recognizer, allow_short: bool) -> Result<Option<u64>> {
    let m = neutral(i);
    let Some(rect) = bounds(&m) else {
        return Ok(None);
    };
    let glyph = crop(&m, rect);
    let inputs = if rect.w >= rect.h * 4 {
        let p = border(&glyph, scale(rect.h, 0.4).max(2), Rgb([0; 3]));
        let q = border(&glyph, scale(rect.h, 0.25).max(2), Rgb([0; 3]));
        vec![i.clone(), zoom(&inverse(&p), 3), zoom(&q, 4)]
    } else {
        variants(i)
    };
    let mut raw = vec![];
    let mut normalized = vec![];
    let mut votes = vec![];
    for image in inputs {
        let p = reader.predict(&image)?;
        let token = normalize(&p.text);
        if let Some(t) = &token {
            let short = t.len() <= 3;
            if qualifies(&p, short, 0.75) {
                votes.push((t.parse::<u64>()?, short));
            }
        }
        raw.push(p.text);
        normalized.push(token);
    }
    if votes.windows(2).any(|p| p[0].0 != p[1].0) {
        return Ok(None);
    }
    let long = votes.iter().filter(|v| !v.1).count();
    if long >= 2 || allow_short && votes.len() == 3 && long == 0 {
        return Ok(Some(votes[0].0));
    }
    let token = if raw.iter().all(|s| s == &raw[0]) && raw_digits(&raw[0]) {
        &raw[0]
    } else if long > 0
        && normalized.iter().all(|n| n == &normalized[0])
        && normalized[0].as_ref().is_some_and(|s| s.len() >= 4)
    {
        normalized[0].as_ref().unwrap()
    } else {
        return Ok(None);
    };
    let short = token.len() <= 3;
    if short && !allow_short {
        return Ok(None);
    }
    let pad = border(&glyph, scale(rect.h, 0.4).max(2), Rgb([0; 3]));
    let inverted = inverse(&pad);
    let mut valid = 0;
    for (factor, inv) in [(3, true), (4, false), (5, true)] {
        let p = reader.predict(&zoom(if inv { &inverted } else { &pad }, factor))?;
        if p.text != *token {
            return Ok(None);
        }
        valid += usize::from(qualifies(&p, short, 0.75));
    }
    Ok((valid >= if short { 3 } else { 2 }).then(|| token.parse().unwrap()))
}

static FULL: LazyLock<Regex> = LazyLock::new(|| {
    let n = r"(?:[0-9]{1,14}|[0-9]{1,3}(?:,[0-9]{3}){1,4})";
    Regex::new(&format!(r"^\s*(?:(?<current>{n})(?:\s*/\s*(?<cap>{n}))?)?\s*(?:(?:\[\s*(?<br>[0-9]{{1,3}}(?:\.[0-9]{{1,2}})?)\s*%\s*\])|(?<pc>[0-9]{{1,3}}(?:\.[0-9]{{1,2}})?)\s*%)?\s*$")).unwrap()
});
fn parse(raw: &str) -> Option<Reading> {
    let text = raw.replace('，', ",").replace('％', "%").replace('／', "/");
    let groups = FULL.captures(&text)?;
    let num = |name: &str| {
        groups
            .name(name)
            .and_then(|v| v.as_str().replace(',', "").parse::<u64>().ok())
    };
    let current = num("current");
    let cap = num("cap");
    let percent = groups
        .name("pc")
        .or(groups.name("br"))
        .and_then(|v| v.as_str().parse::<f64>().ok());
    if current.is_none() && percent.is_none()
        || percent.is_some_and(|p| p > 100.0)
        || cap.zip(current).is_some_and(|(c, v)| v >= c)
        || [current, cap]
            .into_iter()
            .flatten()
            .any(|v| v >= 100_000_000_000_000)
    {
        return None;
    }
    Some(Reading {
        current,
        cap,
        percent,
    })
}

fn full(i: &RgbImage, reader: &mut Recognizer) -> Result<Option<Reading>> {
    if !geometry(i, false, false) {
        return Ok(None);
    }
    let mut values = vec![];
    for v in variants(i) {
        let p = reader.predict(&v)?;
        let Some(r) = parse(&p.text) else {
            continue;
        };
        let bare = r.current.is_some() && r.cap.is_none() && r.percent.is_none();
        let short = bare && p.text.trim().replace(',', "").len() <= 3;
        if qualifies(&p, short, 0.8) && (!bare || geometry(i, true, false)) {
            values.push((r, short));
        }
    }
    let absolutes: Vec<_> = values.iter().filter(|(r, _)| r.current.is_some()).collect();
    if let Some((first, _)) = absolutes.first() {
        let long = absolutes.iter().filter(|(_, s)| !*s).count();
        if absolutes.iter().any(|(r, _)| r.current != first.current)
            || long < 2 && !(long == 0 && absolutes.len() == 3)
        {
            return Ok(None);
        }
        let cap = values
            .iter()
            .all(|(r, _)| r.cap == first.cap)
            .then_some(first.cap)
            .flatten();
        let percent = values
            .iter()
            .all(|(r, _)| r.percent == first.percent)
            .then_some(first.percent)
            .flatten();
        return Ok(Some(Reading {
            current: first.current,
            cap,
            percent,
        }));
    }
    Ok(
        (values.len() >= 2 && values.iter().all(|(r, _)| r.percent == values[0].0.percent))
            .then(|| values[0].0),
    )
}

fn separate(i: &RgbImage) -> Option<RgbImage> {
    let mask = neutral(i);
    let r = bounds(&mask)?;
    if r.x == 0 || r.y == 0 || r.x + r.w == i.width() || r.y + r.h == i.height() || r.h < 5 {
        return None;
    }
    let m = crop(&mask, r);
    let h = f64::from(r.h);
    let mut groups: Vec<Vec<u32>> = vec![];
    for x in 0..r.w {
        if (0..r.h).all(|y| !on(&m, x, y)) {
            continue;
        }
        if groups
            .last()
            .and_then(|g| g.last())
            .is_none_or(|v| x > *v + 1)
        {
            groups.push(vec![]);
        }
        groups.last_mut()?.push(x);
    }
    if !(3..=5).contains(&groups.len()) {
        return None;
    }
    for g in &groups {
        let rows: Vec<_> = (0..r.h)
            .filter(|&y| g.iter().any(|&x| on(&m, x, y)))
            .collect();
        let gw = g.len() as f64;
        if f64::from(rows.last()? - rows[0] + 1) < h * 0.85
            || f64::from(rows[0]) > h * 0.15
            || gw < 2.0_f64.max(h * 0.15)
            || gw > h * 1.2
        {
            return None;
        }
        let stem = g
            .iter()
            .map(|&x| (0..r.h).filter(|&y| on(&m, x, y)).count())
            .max()? as f64;
        if gw < h * 0.55 && !(gw <= h * 0.4 && stem >= h * 0.85) {
            return None;
        }
    }
    for p in groups[..groups.len() - 2].windows(2) {
        if f64::from(p[1][0] - p[0].last()? - 1) > h * 0.7 {
            return None;
        }
    }
    let end = &groups[groups.len() - 3..];
    let first = &end[0];
    let split = *first
        .iter()
        .rfind(|&&x| (0..scale(r.h, 0.7)).any(|y| on(&m, x, y)))?
        + 1;
    let width = first.last()? + 1 - split;
    if width < 1 || width > 2.max(scale(r.h, 0.25)) {
        return None;
    }
    let rows: Vec<_> = (0..r.h)
        .filter(|&y| (split..split + width).any(|x| on(&m, x, y)))
        .collect();
    if rows.len() < 2
        || rows.len() > scale(r.h, 0.3).max(3) as usize
        || f64::from(rows[0]) < h * 0.7
        || *rows.last()? < r.h - 2
    {
        return None;
    }
    if f64::from(end[1][0] - first.last()? - 1) < h * 0.3
        || f64::from(end[2][0] - end[1].last()? - 1) > h * 0.7
    {
        return None;
    }
    let gap = scale(r.h, 0.3).max(2);
    Some(RgbImage::from_fn(r.w + gap, r.h, |x, y| {
        if x < split {
            *m.get_pixel(x, y)
        } else if x < split + gap {
            Rgb([0; 3])
        } else {
            *m.get_pixel(x - gap, y)
        }
    }))
}

static PERCENT: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^\s*([0-9]{1,3})[. ,]+([0-9]{2})\s*$").unwrap());
static POINT: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^\s*([0-9]{1,3})\.\s*([0-9]{2})\s*$").unwrap());
fn consensus(
    reader: &mut Recognizer,
    views: &[RgbImage],
    pattern: &Regex,
    all: &mut BTreeSet<u16>,
) -> Result<Option<f64>> {
    let mut votes = 0;
    for view in views {
        let p = reader.predict(view)?;
        if p.score >= 0.75
            && let Some(c) = pattern.captures(&p.text)
        {
            let value = c[1].parse::<u32>()? * 100 + c[2].parse::<u32>()?;
            if value <= 10000 {
                votes += 1;
                all.insert(value as u16);
            }
        }
    }
    Ok((votes >= 2 && all.len() == 1).then(|| f64::from(*all.first().unwrap()) / 100.0))
}
fn read_percent(i: &RgbImage, point: &RgbImage, reader: &mut Recognizer) -> Result<Option<f64>> {
    let mut all = BTreeSet::new();
    let mut result = consensus(reader, &variants(i), &PERCENT, &mut all)?;
    if result.is_some() || all.len() > 1 {
        return Ok(result);
    }
    if let Some(m) = separate(point) {
        let padded: Vec<_> = [(0.23, true), (0.31, false), (0.46, true)]
            .into_iter()
            .map(|(ratio, inv)| {
                let p = border(&m, scale(m.height(), ratio).max(2), Rgb([0; 3]));
                zoom(&if inv { inverse(&p) } else { p }, 4)
            })
            .collect();
        result = consensus(reader, &padded, &POINT, &mut all)?;
        if result.is_some() || all.len() > 1 {
            return Ok(result);
        }
    }
    let background = Rgb([65, 65, 55]);
    let tight = |i: &RgbImage, ratios: &[f64]| {
        let m = binary(i);
        let mut out = vec![];
        if let Some(r) = bounds(&m) {
            let color = crop(i, r);
            let mono = inverse(&crop(&m, r));
            for &ratio in ratios {
                let p = scale(i.height(), ratio).max(2);
                out.push(zoom(&border(&color, p, background), 4));
                out.push(zoom(&border(&mono, p, Rgb([255; 3])), 4));
            }
        }
        out
    };
    result = consensus(reader, &tight(i, &[0.16]), &PERCENT, &mut all)?;
    if result.is_some() || all.len() > 1 {
        return Ok(result);
    }
    let cleaned = RgbImage::from_fn(i.width(), i.height(), |x, y| {
        let p = i.get_pixel(x, y);
        if hsv(p.0).1 > 80 { background } else { *p }
    });
    consensus(reader, &tight(&cleaned, &[0.16, 0.24]), &PERCENT, &mut all)
}

pub fn read(i: &RgbImage, reader: &mut Recognizer) -> Result<Option<Reading>> {
    if i.width() == 0 || i.height() == 0 {
        return Ok(None);
    }
    match brackets(i) {
        Brackets::Invalid => Ok(None),
        Brackets::None => full(i, reader),
        Brackets::Pair(l, r) => {
            let field = crop(
                i,
                Rect {
                    x: 0,
                    y: 0,
                    w: l.r.x,
                    h: i.height(),
                },
            );
            if !geometry(&field, true, true) {
                return Ok(None);
            }
            let Some(current) = absolute(&field, reader, r.is_some())? else {
                return Ok(None);
            };
            let mut percent = None;
            if let Some(b) = r {
                let end = b.edge.saturating_sub(scale(i.height(), 0.72));
                if end > l.edge {
                    let cut = |right| {
                        crop(
                            i,
                            Rect {
                                x: l.edge,
                                y: 0,
                                w: right - l.edge,
                                h: i.height(),
                            },
                        )
                    };
                    percent = read_percent(&cut(end), &cut((end + 1).min(b.edge)), reader)?;
                }
            }
            Ok(Some(Reading {
                current: Some(current),
                cap: None,
                percent,
            }))
        }
    }
}
