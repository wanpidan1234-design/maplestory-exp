//! PP-OCRv3 line recognition, using the same CPU model and embedded dictionary
//! as the baseline. The model's raw legacy score includes a trailing zero.
use image::RgbImage;
use ort::{session::Session, value::Tensor};
use serde::Serialize;
use std::{error::Error, path::Path};

pub struct Recognizer {
    session: Session,
    alphabet: Vec<String>,
}

#[derive(Serialize)]
pub struct Prediction {
    pub text: String,
    pub score: f64,
}

fn axis(out: usize, src: usize, dst: usize) -> (usize, usize, i32, i32) {
    let pos = ((out as f64 + 0.5) * src as f64 / dst as f64 - 0.5) as f32;
    let low = pos.floor() as isize;
    let part = pos - low as f32;
    (
        low.clamp(0, src as isize - 1) as usize,
        (low + 1).clamp(0, src as isize - 1) as usize,
        ((1.0 - part) * 2048.0).round_ties_even() as i32,
        (part * 2048.0).round_ties_even() as i32,
    )
}

fn input(image: &RgbImage) -> Result<(usize, Vec<f32>), Box<dyn Error>> {
    let (w, h) = (image.width() as usize, image.height() as usize);
    if h == 0 || w == 0 {
        return Err("empty recognition crop".into());
    }
    let width = (48.0 * (w as f64 / h as f64)) as usize;
    if !(1..=8192).contains(&width) {
        return Err("invalid recognition crop aspect ratio".into());
    }
    let mut tensor = vec![0.0; 3 * 48 * width];
    for (pos, pixel) in resize(image, width, 48).pixels().enumerate() {
        for channel in 0..3 {
            tensor[(2 - channel) * 48 * width + pos] =
                (f32::from(pixel[channel]) / 255.0 - 0.5) / 0.5;
        }
    }
    Ok((width, tensor))
}

pub(crate) fn resize(image: &RgbImage, width: usize, height: usize) -> RgbImage {
    let (w, h) = (image.width() as usize, image.height() as usize);
    let mut result = RgbImage::new(width as u32, height as u32);
    for y in 0..height {
        let (y0, y1, wy0, wy1) = axis(y, h, height);
        for x in 0..width {
            let (x0, x1, wx0, wx1) = axis(x, w, width);
            let a = image.get_pixel(x0 as u32, y0 as u32);
            let b = image.get_pixel(x1 as u32, y0 as u32);
            let c = image.get_pixel(x0 as u32, y1 as u32);
            let d = image.get_pixel(x1 as u32, y1 as u32);
            for channel in 0..3 {
                let row0 = i32::from(a[channel]) * wx0 + i32::from(b[channel]) * wx1;
                let row1 = i32::from(c[channel]) * wx0 + i32::from(d[channel]) * wx1;
                // OpenCV INTER_LINEAR's unsigned-byte vertical pass.
                let top = ((row0 >> 4) * wy0) >> 16;
                let bottom = ((row1 >> 4) * wy1) >> 16;
                let pixel = (top + bottom + 2) >> 2;
                result.get_pixel_mut(x as u32, y as u32)[channel] = pixel as u8;
            }
        }
    }
    result
}

impl Recognizer {
    pub fn open(runtime: &Path, model: &Path) -> Result<Self, Box<dyn Error>> {
        let dll = runtime.canonicalize()?;
        ort::init_from(dll)?.commit();
        let session = Session::builder()?
            .with_intra_threads(1)?
            .with_inter_threads(1)?
            .with_config_entry("session.intra_op.allow_spinning", "0")?
            .with_config_entry("session.inter_op.allow_spinning", "0")?
            .commit_from_file(model)?;
        let characters = session
            .metadata()?
            .custom("character")
            .ok_or("missing CTC alphabet")?;
        let mut alphabet = vec![String::new()];
        alphabet.extend(characters.lines().map(str::to_owned));
        alphabet.push(" ".into());
        Ok(Self { session, alphabet })
    }

    pub fn predict(&mut self, image: &RgbImage) -> Result<Prediction, Box<dyn Error>> {
        let (width, values) = input(image)?;
        let tensor = Tensor::from_array(([1, 3, 48, width], values.into_boxed_slice()))?;
        let output = self.session.run(ort::inputs![tensor])?;
        let (shape, probabilities) = output[0].try_extract_tensor::<f32>()?;
        let classes = self.alphabet.len();
        if shape.len() != 3 || shape[0] != 1 || shape[2] as usize != classes {
            return Err("unexpected OCR output shape".into());
        }
        let mut last = 0;
        let mut count = 0;
        let mut sum = 0.0;
        let mut text = String::new();
        for frame in probabilities.chunks_exact(classes) {
            let (index, score) = frame
                .iter()
                .enumerate()
                .reduce(|best, item| if item.1 > best.1 { item } else { best })
                .ok_or("empty probabilities")?;
            if index != 0 && index != last {
                text.push_str(&self.alphabet[index]);
                sum += f64::from(*score);
                count += 1;
            }
            last = index;
        }
        Ok(Prediction {
            text,
            score: (sum + 1e-50) / f64::from(count + 1),
        })
    }
}
