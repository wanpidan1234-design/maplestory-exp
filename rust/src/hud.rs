//! Recognition of a cropped, fixed-font HUD integer (hud_digits.py).
use std::collections::BTreeMap;

use image::RgbImage;
use serde::Deserialize;

type Packed = [u64; 64];

fn pack(width: usize, height: usize, pixel: impl Fn(usize, usize) -> bool) -> Packed {
    std::array::from_fn(|y| {
        (0..64).fold(0, |row, x| {
            row | (u64::from(pixel(x * width / 64, y * height / 64)) << x)
        })
    })
}

#[derive(Deserialize)]
struct Templates {
    templates: BTreeMap<char, Vec<Vec<Vec<u8>>>>,
}

struct Glyph {
    left: usize,
    top: usize,
    right: usize,
    bottom: usize,
    points: Vec<usize>,
}

pub struct Hud(BTreeMap<char, Vec<(f64, Packed)>>);

impl Hud {
    pub fn bundled() -> serde_json::Result<Self> {
        let data: Templates =
            serde_json::from_slice(include_bytes!("../../assets/hud-digits.json"))?;
        let mut result = BTreeMap::new();
        for (c, images) in data.templates {
            let variants = images
                .into_iter()
                .map(|rows| {
                    let (w, h) = (rows[0].len(), rows.len());
                    (w as f64 / h as f64, pack(w, h, |x, y| rows[y][x] != 0))
                })
                .collect();
            result.insert(c, variants);
        }
        Ok(Self(result))
    }

    pub fn read(&self, image: &RgbImage) -> Option<u32> {
        let (w, h) = (image.width() as usize, image.height() as usize);
        let mut white: Vec<_> = image
            .pixels()
            .map(|p| {
                let max = *p.0.iter().max().unwrap() as u32;
                let min = *p.0.iter().min().unwrap() as u32;
                max >= 180 && ((max - min) * 255 + max / 2) / max <= 90
            })
            .collect();
        let mut glyphs = Vec::new();
        for pos in 0..white.len() {
            if !std::mem::take(&mut white[pos]) {
                continue;
            }
            let mut glyph = Glyph {
                left: pos % w,
                top: pos / w,
                right: pos % w,
                bottom: pos / w,
                points: vec![pos],
            };
            let mut current = 0;
            while current < glyph.points.len() {
                let point = glyph.points[current];
                let (x, y) = (point % w, point / w);
                current += 1;
                glyph.left = glyph.left.min(x);
                glyph.right = glyph.right.max(x);
                glyph.top = glyph.top.min(y);
                glyph.bottom = glyph.bottom.max(y);
                for ny in y.saturating_sub(1)..=(y + 1).min(h - 1) {
                    for nx in x.saturating_sub(1)..=(x + 1).min(w - 1) {
                        let neighbor = ny * w + nx;
                        if std::mem::take(&mut white[neighbor]) {
                            glyph.points.push(neighbor);
                        }
                    }
                }
            }
            glyphs.push(glyph);
        }
        let tallest = glyphs.iter().map(|g| g.bottom + 1 - g.top).max()? as f64;
        let mut recognized = Vec::new();
        for glyph in glyphs {
            let (gw, gh) = (glyph.right + 1 - glyph.left, glyph.bottom + 1 - glyph.top);
            if (gh as f64) < tallest * 0.65
                || (glyph.points.len() as f64) < 5.0_f64.max(tallest * 0.6)
            {
                continue;
            }
            let mut component = vec![false; gw * gh];
            for p in glyph.points {
                component[(p / w - glyph.top) * gw + (p % w - glyph.left)] = true;
            }
            let mask = pack(gw, gh, |x, y| component[y * gw + x]);
            let aspect = gw as f64 / gh as f64;
            let mut scores: Vec<_> = self
                .0
                .iter()
                .map(|(&c, variants)| {
                    let best = variants
                        .iter()
                        .map(|(ratio, template)| {
                            let mut intersection = 0;
                            let mut union = 0;
                            for (a, b) in mask.iter().zip(template) {
                                intersection += (a & b).count_ones();
                                union += (a | b).count_ones();
                            }
                            f64::from(intersection) / f64::from(union.max(1)) * aspect.min(*ratio)
                                / aspect.max(*ratio)
                        })
                        .fold(0.0, f64::max);
                    (best, c)
                })
                .collect();
            scores.sort_by(|a, b| b.0.total_cmp(&a.0).then(b.1.cmp(&a.1)));
            if scores[0].0 < 0.78 || scores[0].0 - scores[1].0 < 0.055 {
                return None;
            }
            recognized.push((glyph.left, scores[0].1));
        }
        if !(1..=7).contains(&recognized.len()) {
            return None;
        }
        recognized.sort_unstable();
        recognized
            .into_iter()
            .map(|(_, c)| c)
            .collect::<String>()
            .parse()
            .ok()
    }
}
