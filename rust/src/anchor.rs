//! Binary template correlation over the in-game HUD band.
use image::{GrayImage, RgbImage};
use std::error::Error;

#[derive(Clone, Copy, Debug)]
pub struct Located {
    pub x: usize,
    pub y: usize,
    pub w: usize,
    pub h: usize,
    pub scale: f64,
}

struct BitRows {
    rows: Vec<Vec<u64>>,
    sums: Vec<i32>,
    width: usize,
    height: usize,
}
impl BitRows {
    fn new(w: usize, h: usize, mut pixel: impl FnMut(usize, usize) -> bool) -> Self {
        let mut rows = vec![vec![0; w.div_ceil(64) + 2]; h];
        let mut sums = vec![0; (w + 1) * (h + 1)];
        for (y, row) in rows.iter_mut().enumerate() {
            let mut count = 0;
            for x in 0..w {
                if pixel(x, y) {
                    row[x / 64] |= 1 << (x % 64);
                    count += 1;
                }
                sums[(y + 1) * (w + 1) + x + 1] = sums[y * (w + 1) + x + 1] + count;
            }
        }
        Self {
            rows,
            sums,
            width: w,
            height: h,
        }
    }
    fn count(&self, x: usize, y: usize, w: usize, h: usize) -> i32 {
        let top = y * (self.width + 1) + x;
        let bottom = (y + h) * (self.width + 1) + x;
        self.sums[bottom + w] - self.sums[bottom] - self.sums[top + w] + self.sums[top]
    }
    fn word(&self, x: usize, y: usize) -> u64 {
        let bit = x % 64;
        let row = &self.rows[y];
        let a = row[x / 64] >> bit;
        if bit == 0 {
            a
        } else {
            a | (row[x / 64 + 1] << (64 - bit))
        }
    }
    fn correlate(&self, t: &BitRows, x: usize, y: usize, best: f64) -> f64 {
        let n = (t.width * t.height) as f64;
        let b = f64::from(self.count(x, y, t.width, t.height));
        let a = f64::from(*t.sums.last().unwrap());
        let denom = (a * (1.0 - a / n) * b * (1.0 - b / n)).sqrt();
        if denom == 0.0 || a.min(b) - a * b / n <= best * denom {
            return best;
        }
        let mut overlap = 0_u32;
        for (dy, row) in t.rows.iter().enumerate() {
            for (i, &mask) in row[..t.width.div_ceil(64)].iter().enumerate() {
                overlap += (self.word(x + i * 64, y + dy) & mask).count_ones();
            }
        }
        (f64::from(overlap) - a * b / n) / denom
    }
}

pub struct Locator {
    original: GrayImage,
    cached: Option<Located>,
}
impl Locator {
    pub fn level() -> Result<Self, Box<dyn Error>> {
        Ok(Self {
            original: image::load_from_memory(include_bytes!("../../assets/level-anchor.png"))?
                .into_luma8(),
            cached: None,
        })
    }
    pub fn scale(&self) -> Option<f64> {
        self.cached.map(|c| c.scale)
    }

    pub fn level_field(&self, image: &RgbImage, scale: f64) -> Option<(u32, u32, u32, u32)> {
        let width = image.width().min((320.0 * scale).round_ties_even() as u32);
        let band = BitRows::new(width as usize, image.height() as usize, |x, y| {
            let [r, g, b] = image.get_pixel(x as u32, y as u32).0;
            (9798 * u32::from(r) + 19235 * u32::from(g) + 3735 * u32::from(b) + 16384) >> 15 > 180
        });
        let mut best = self.search(&band, scale, 0, 0)?;
        if best.0 < 0.98 {
            for dy in 0..3 {
                for dx in 0..3 {
                    if let Some(found) = self.search(&band, scale, dx, dy)
                        && found.0 > best.0
                    {
                        best = found;
                    }
                }
            }
        }
        let c = best.1;
        let x = c.x + c.w + (8.0 * scale).round_ties_even() as usize;
        if best.0 < 0.83 || x >= image.width() as usize || c.y >= image.height() as usize {
            return None;
        }
        Some((
            x as u32,
            c.y as u32,
            ((84.0 * scale).round_ties_even() as u32).min(image.width() - x as u32),
            (c.h as u32).min(image.height() - c.y as u32),
        ))
    }
    pub fn experience() -> Result<Self, Box<dyn Error>> {
        Ok(Self {
            original: image::load_from_memory(include_bytes!("../../assets/exp-anchor.png"))?
                .into_luma8(),
            cached: None,
        })
    }

    fn template(&self, scale: f64, dx: usize, dy: usize) -> BitRows {
        let (ow, oh) = (
            self.original.width() as usize,
            self.original.height() as usize,
        );
        let w = (ow as f64 * scale).round_ties_even() as usize;
        let h = (oh as f64 * scale).round_ties_even() as usize;
        BitRows::new(w, h, |x, y| {
            let sx = (((x as f64 / scale) as usize).min(ow - 1) + ow - dx) % ow;
            let sy = (((y as f64 / scale) as usize).min(oh - 1) + oh - dy) % oh;
            self.original.get_pixel(sx as u32, sy as u32)[0] > 175
        })
    }

    fn search(&self, band: &BitRows, scale: f64, dx: usize, dy: usize) -> Option<(f64, Located)> {
        let t = self.template(scale, dx, dy);
        if t.width > band.width || t.height > band.height {
            return None;
        }
        let mut best = 0.0;
        let (mut bx, mut by) = (0, 0);
        for y in 0..=band.height - t.height {
            for x in 0..=band.width - t.width {
                let score = band.correlate(&t, x, y, best);
                if score > best {
                    best = score;
                    bx = x;
                    by = y;
                }
            }
        }
        Some((
            best,
            Located {
                x: (bx as f64 + dx as f64 * scale).round_ties_even() as usize,
                y: (by as f64 + dy as f64 * scale).round_ties_even() as usize,
                w: t.width,
                h: t.height,
                scale,
            },
        ))
    }

    pub fn locate(&mut self, image: &RgbImage) -> Option<Located> {
        let band = BitRows::new(image.width() as usize, image.height() as usize, |x, y| {
            let [r, g, b] = image.get_pixel(x as u32, y as u32).0;
            (9798 * u32::from(r) + 19235 * u32::from(g) + 3735 * u32::from(b) + 16384) >> 15 > 175
        });
        if let Some(c) = self.cached
            && c.x + c.w <= band.width
            && c.y + c.h <= band.height
            && band.correlate(&self.template(c.scale, 0, 0), c.x, c.y, 0.0) > 0.98
        {
            return Some(c);
        }
        let mut scales = vec![
            1.0,
            0.75,
            1.25,
            1.5,
            0.5,
            0.625,
            2.0 / 3.0,
            0.8,
            4.0 / 3.0,
            1.6,
            2.0,
        ];
        if let Some(c) = self.cached {
            scales.retain(|&s| s != c.scale);
            scales.insert(0, c.scale);
        }
        let mut candidates = vec![];
        for s in scales {
            if let Some(candidate) = self.search(&band, s, 0, 0) {
                candidates.push(candidate);
                if candidate.0 > 0.98 {
                    break;
                }
            }
        }
        candidates.sort_by(|a, b| b.0.total_cmp(&a.0));
        let mut best = *candidates.first()?;
        if best.0 < 0.80 {
            for &(_, candidate) in candidates.iter().take(3) {
                for dy in 0..3 {
                    for dx in 0..3 {
                        if let Some(found) = self.search(&band, candidate.scale, dx, dy)
                            && found.0 > best.0
                        {
                            best = found;
                        }
                    }
                }
            }
        }
        if best.0 < 0.80 {
            return None;
        }
        self.cached = Some(best.1);
        Some(best.1)
    }
    pub fn field(&mut self, image: &RgbImage) -> Option<(u32, u32, u32, u32)> {
        let c = self.locate(image)?;
        let x = c.x + c.w + (6.0 * c.scale).round_ties_even() as usize;
        if x >= image.width() as usize || c.y >= image.height() as usize {
            return None;
        }
        let w = ((290.0 * c.scale).round_ties_even() as usize).min(image.width() as usize - x);
        let h = c.h.min(image.height() as usize - c.y);
        Some((x as u32, c.y as u32, w as u32, h as u32))
    }
}
