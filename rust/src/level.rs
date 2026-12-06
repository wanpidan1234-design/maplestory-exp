//! Three-vote OCR for a cropped level badge.
use crate::recognition::Recognizer;
use image::{Rgb, RgbImage, imageops};
use std::error::Error;

pub(crate) fn hsv([r, g, b]: [u8; 3]) -> (i32, i32, i32) {
    let [r, g, b] = [r, g, b].map(i32::from);
    let max = r.max(g).max(b);
    let min = r.min(g).min(b);
    let diff = max - min;
    if diff == 0 {
        return (0, 0, max);
    }
    let s = (diff * (1044480.0 / max as f64).round_ties_even() as i32 + 2048) >> 12;
    let sector = if max == r {
        g - b
    } else if max == g {
        b - r + 2 * diff
    } else {
        r - g + 4 * diff
    };
    let h = (sector * (122880.0 / diff as f64).round_ties_even() as i32 + 2048) >> 12;
    (h.rem_euclid(180), s, max)
}

fn bounds(
    image: &RgbImage,
    mut accept: impl FnMut([u8; 3]) -> bool,
) -> Option<(u32, u32, u32, u32)> {
    let (mut left, mut top) = image.dimensions();
    let (mut right, mut bottom) = (0, 0);
    for (x, y, p) in image.enumerate_pixels() {
        if accept(p.0) {
            left = left.min(x);
            right = right.max(x + 1);
            top = top.min(y);
            bottom = bottom.max(y + 1);
        }
    }
    (right > left && bottom > top).then(|| (left, top, right - left, bottom - top))
}

fn white(p: [u8; 3]) -> bool {
    let (_, s, v) = hsv(p);
    s <= 85 && v >= 195
}

fn read_badge(image: &RgbImage, reader: &mut Recognizer) -> Result<Option<u16>, Box<dyn Error>> {
    let Some((x, y, w, h)) = bounds(image, |p| {
        let (h, s, v) = hsv(p);
        (4..=30).contains(&h) && s >= 120 && v >= 140
    }) else {
        return Ok(None);
    };
    let badge = imageops::crop_imm(image, x, y, w, h).to_image();
    let Some((x, y, w, h)) = bounds(&badge, white) else {
        return Ok(None);
    };
    let padded = RgbImage::from_fn(w + 16, h + 16, |i, j| {
        let on = (8..8 + w).contains(&i)
            && (8..8 + h).contains(&j)
            && white(badge.get_pixel(x + i - 8, y + j - 8).0);
        Rgb([if on { 255 } else { 0 }; 3])
    });
    let mut agreed = None;
    for (scale, inverted) in [(3, true), (4, false), (5, true)] {
        let variant = RgbImage::from_fn(padded.width() * scale, padded.height() * scale, |i, j| {
            let p = padded.get_pixel(i / scale, j / scale)[0];
            Rgb([if inverted { 255 - p } else { p }; 3])
        });
        let pred = reader.predict(&variant)?;
        let raw = pred.text.trim();
        let chars = pred.text.chars().count();
        let confidence = pred.score * (chars + 1) as f64 / chars.max(1) as f64;
        if pred.score < 0.5
            || confidence < 0.82
            || !(1..=3).contains(&raw.len())
            || !raw.bytes().all(|b| b.is_ascii_digit())
        {
            return Ok(None);
        }
        let value: u16 = raw.parse()?;
        if !(1..=300).contains(&value) || agreed.is_some_and(|v| v != value) {
            return Ok(None);
        }
        agreed = Some(value);
    }
    Ok(agreed)
}

pub fn read(image: &RgbImage, reader: &mut Recognizer) -> Result<Option<u16>, Box<dyn Error>> {
    let level = read_badge(image, reader)?;
    if level.is_some()
        || image.dimensions() == (84, 39)
        || image.width() == 0
        || image.height() == 0
    {
        return Ok(level);
    }
    read_badge(&crate::recognition::resize(image, 84, 39), reader)
}
