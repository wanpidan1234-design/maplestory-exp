//! Read a user-selected field of the visible game window. Coordinates are
//! physical pixels relative to its client area. No game input is generated.
#[cfg(windows)]
#[path = "../desktop.rs"]
mod desktop;
#[cfg(windows)]
mod screen {
    use image::{DynamicImage, ImageFormat, RgbImage};
    use maple_exp::bank::Bank;
    use maple_exp::hud::Hud;
    use serde_json::json;
    use std::{error::Error, ffi::c_void, io::Cursor, mem::size_of, ptr};
    use windows::{
        Globalization::Language,
        Graphics::Imaging::BitmapDecoder,
        Media::Ocr::OcrEngine,
        Storage::Streams::{DataWriter, InMemoryRandomAccessStream},
        core::HSTRING,
    };
    use windows_sys::Win32::{
        Foundation::{HWND, POINT, RECT},
        Graphics::Gdi::*,
        UI::{HiDpi::*, WindowsAndMessaging::*},
    };

    type Result<T> = std::result::Result<T, Box<dyn Error>>;

    #[derive(Copy, Clone, PartialEq)]
    struct Client {
        hwnd: HWND,
        x: i32,
        y: i32,
        w: i32,
        h: i32,
        dpi: u32,
    }

    fn client() -> Result<Client> {
        let title: Vec<_> = "冒险岛怀旧服".encode_utf16().chain(Some(0)).collect();
        // The title is NUL-terminated. All output pointers refer to stack values.
        unsafe {
            let hwnd = FindWindowW(ptr::null(), title.as_ptr());
            if hwnd.is_null() || IsIconic(hwnd) != 0 {
                return Err("游戏窗口不可见".into());
            }
            let mut rect = RECT::default();
            let mut origin = POINT::default();
            if GetClientRect(hwnd, &mut rect) == 0 || ClientToScreen(hwnd, &mut origin) == 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            Ok(Client {
                hwnd,
                x: origin.x,
                y: origin.y,
                w: rect.right,
                h: rect.bottom,
                dpi: GetDpiForWindow(hwnd),
            })
        }
    }

    #[derive(Copy, Clone)]
    struct Region {
        x: i32,
        y: i32,
        w: i32,
        h: i32,
    }

    fn visible(c: Client, r: Region) -> Result<()> {
        if r.x < 0
            || r.y < 0
            || r.w <= 0
            || r.h <= 0
            || r.w > c.w - r.x
            || r.h > c.h - r.y
            || i64::from(r.w) * i64::from(r.h) > 4_000_000
        {
            return Err("选区超出游戏客户区或像素上限".into());
        }
        for y in [0, r.h / 2, r.h - 1] {
            for x in [0, r.w / 2, r.w - 1] {
                let point = POINT {
                    x: c.x + r.x + x,
                    y: c.y + r.y + y,
                };
                // WindowFromPoint returns a borrowed handle, including child controls.
                if unsafe { GetAncestor(WindowFromPoint(point), GA_ROOT) } != c.hwnd {
                    return Err("选区被遮挡".into());
                }
            }
        }
        Ok(())
    }

    struct Surface {
        hwnd: HWND,
        source: HDC,
        memory: HDC,
        bitmap: HBITMAP,
        previous: HGDIOBJ,
    }
    impl Drop for Surface {
        fn drop(&mut self) {
            // Restore the previous bitmap before freeing the selected DIB and DC.
            unsafe {
                if !self.previous.is_null() {
                    SelectObject(self.memory, self.previous);
                }
                if !self.bitmap.is_null() {
                    DeleteObject(self.bitmap);
                }
                if !self.memory.is_null() {
                    DeleteDC(self.memory);
                }
                if !self.source.is_null() {
                    ReleaseDC(self.hwnd, self.source);
                }
            }
        }
    }

    fn capture(r: Region) -> Result<RgbImage> {
        // Only this short-lived CLI thread changes DPI awareness.
        unsafe {
            SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        }
        let c = client()?;
        visible(c, r)?;
        let mut s = Surface {
            hwnd: c.hwnd,
            source: ptr::null_mut(),
            memory: ptr::null_mut(),
            bitmap: ptr::null_mut(),
            previous: ptr::null_mut(),
        };
        let mut bits: *mut c_void = ptr::null_mut();
        // The positive width and bounded negative height describe a top-down
        // 32-bit DIB. GDI owns the pixel allocation until Surface is dropped.
        unsafe {
            s.source = GetDC(c.hwnd);
            if s.source.is_null() {
                return Err("无法取得游戏画面".into());
            }
            s.memory = CreateCompatibleDC(s.source);
            if s.memory.is_null() {
                return Err("无法建立截图缓冲".into());
            }
            let info = BITMAPINFO {
                bmiHeader: BITMAPINFOHEADER {
                    biSize: size_of::<BITMAPINFOHEADER>() as u32,
                    biWidth: r.w,
                    biHeight: -r.h,
                    biPlanes: 1,
                    biBitCount: 32,
                    biCompression: BI_RGB,
                    ..Default::default()
                },
                ..Default::default()
            };
            s.bitmap = CreateDIBSection(
                s.source,
                &info,
                DIB_RGB_COLORS,
                &mut bits,
                ptr::null_mut(),
                0,
            );
            if s.bitmap.is_null() || bits.is_null() {
                return Err("无法分配截图内存".into());
            }
            s.previous = SelectObject(s.memory, s.bitmap);
            if s.previous.is_null()
                || BitBlt(s.memory, 0, 0, r.w, r.h, s.source, r.x, r.y, SRCCOPY) == 0
                || GdiFlush() == 0
            {
                return Err("游戏截图失败".into());
            }
        }
        if client()? != c {
            return Err("游戏窗口已移动".into());
        }
        visible(c, r)?;
        // GdiFlush has completed, the positive, checked pixel count fits usize,
        // and the backing DIB outlives the slice. Only copy the RGB channels.
        let pixels = unsafe {
            std::slice::from_raw_parts(bits.cast::<u8>(), r.w as usize * r.h as usize * 4)
        };
        let rgb: Vec<_> = pixels
            .as_chunks::<4>()
            .0
            .iter()
            .flat_map(|p| [p[2], p[1], p[0]])
            .collect();
        Ok(RgbImage::from_raw(r.w as u32, r.h as u32, rgb).ok_or("无效像素缓冲")?)
    }

    fn read_text(image: RgbImage) -> Result<String> {
        let stream = InMemoryRandomAccessStream::new()?;
        let mut encoded = Cursor::new(Vec::new());
        DynamicImage::ImageRgb8(image).write_to(&mut encoded, ImageFormat::Png)?;
        let writer = DataWriter::CreateDataWriter(&stream.GetOutputStreamAt(0)?)?;
        writer.WriteBytes(encoded.get_ref())?;
        writer.StoreAsync()?.join()?;
        writer.FlushAsync()?.join()?;
        writer.DetachStream()?;
        stream.Seek(0)?;
        let bitmap = BitmapDecoder::CreateAsync(&stream)?
            .join()?
            .GetSoftwareBitmapAsync()?
            .join()?;
        let lang = Language::CreateLanguage(&HSTRING::from("zh-Hans"))?;
        let engine = OcrEngine::TryCreateFromLanguage(&lang)
            .map_err(|_| "请在 Windows 语言选项中安装简体中文 OCR")?;
        let lines = engine.RecognizeAsync(&bitmap)?.join()?.Lines()?;
        let mut text = Vec::new();
        for line in lines {
            text.push(line.Text()?.to_string());
        }
        Ok(text.join("\n"))
    }

    struct Instance(windows_sys::Win32::Foundation::HANDLE);
    impl Instance {
        fn acquire() -> Result<Self> {
            use windows_sys::Win32::{
                Foundation::{ERROR_ALREADY_EXISTS, GetLastError},
                System::Threading::CreateMutexW,
            };
            let name: Vec<_> = r"Local\MapleExpTrackerHistoryV1"
                .encode_utf16()
                .chain(Some(0))
                .collect();
            // A live handle, rather than mutex ownership, identifies the existing recorder.
            let (handle, code) = unsafe {
                let h = CreateMutexW(ptr::null(), 0, name.as_ptr());
                (h, GetLastError())
            };
            if handle.is_null() {
                return Err(std::io::Error::from_raw_os_error(code as i32).into());
            }
            let instance = Self(handle);
            if code == ERROR_ALREADY_EXISTS {
                return Err("已有经验记录实例运行".into());
            }
            Ok(instance)
        }
    }
    impl Drop for Instance {
        fn drop(&mut self) {
            unsafe {
                windows_sys::Win32::Foundation::CloseHandle(self.0);
            }
        }
    }

    pub(super) fn watch(
        runtime: &str,
        model: &str,
        limit: Option<u64>,
        history: Option<&str>,
        ui: Option<&super::desktop::Control>,
    ) -> Result<()> {
        use maple_exp::{anchor::Locator, exp, ledger::Ledger, recognition::Recognizer};
        use std::{
            path::Path,
            time::{Duration, Instant},
        };
        unsafe {
            SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        }
        let mut reader = Recognizer::open(Path::new(runtime), Path::new(model))?;
        let mut locator = Locator::experience()?;
        let badge_locator = Locator::level()?;
        let mut levels = maple_exp::auto_level::AutoLevel::default();
        let _instance = history.map(|_| Instance::acquire()).transpose()?;
        let (mut writer, mut tracker, mut accumulated) = if let Some(path) = history {
            let (writer, ledger, elapsed) = maple_exp::writer::Writer::open(Path::new(path))?;
            (Some(writer), ledger, elapsed)
        } else {
            (None, Ledger::default(), 0.0)
        };
        let mut active_since: Option<f64> = None;
        let origin = Instant::now();
        let mut last_client = None;
        let mut frames = 0;
        let mut user_paused = false;
        let mut previous_revision = 0;
        while limit.is_none_or(|limit| frames < limit) {
            let began = Instant::now();
            let revision = ui.map_or(0, |ui| ui.revision());
            if let Some(ui) = ui {
                if ui.closed() {
                    break;
                }
                if ui.paused() {
                    previous_revision = revision;
                    if !user_paused {
                        tracker.pause();
                        levels = Default::default();
                        if let Some(start) = active_since.take() {
                            accumulated += origin.elapsed().as_secs_f64() - start;
                        }
                        ui.publish(json!({"status":"paused","total":tracker.total}));
                    }
                    user_paused = true;
                    std::thread::sleep(Duration::from_millis(80));
                    continue;
                }
                if revision != previous_revision && !user_paused {
                    tracker.pause();
                    levels = Default::default();
                    if let Some(start) = active_since.take() {
                        accumulated += origin.elapsed().as_secs_f64() - start;
                    }
                    user_paused = true;
                }
                previous_revision = revision;
                if user_paused {
                    tracker.start();
                    user_paused = false;
                }
            }
            let sample = (|| -> Result<_> {
                let c = client().inspect_err(|_| tracker.freeze())?;
                if last_client.is_some_and(|old: Client| {
                    old.hwnd != c.hwnd || (old.w, old.h, old.dpi) != (c.w, c.h, c.dpi)
                }) {
                    tracker.freeze();
                    locator = Locator::experience()?;
                }
                last_client = Some(c);
                let top = (f64::from(c.h) * 0.88).round_ties_even() as i32;
                let band = capture(Region {
                    x: 0,
                    y: top,
                    w: c.w,
                    h: c.h - top,
                })
                .inspect_err(|_| tracker.freeze())?;
                let (x, y, w, h) = locator.field(&band).ok_or("未找到经验锚点")?;
                let region = Region {
                    x: x as i32,
                    y: top + y as i32,
                    w: w as i32,
                    h: h as i32,
                };
                visible(c, region).inspect_err(|_| tracker.freeze())?;
                if client()? != c {
                    tracker.freeze();
                    return Err("窗口已变化".into());
                }
                let pixels = image::imageops::crop_imm(&band, x, y, w, h).to_image();
                let at = origin.elapsed().as_secs_f64();
                let reading = exp::read(&pixels, &mut reader)?.ok_or("经验读数未确认")?;
                let value = reading.current.ok_or("缺少绝对经验")?;
                let mut level = None;
                if let Some((lx, ly, lw, lh)) = locator
                    .scale()
                    .and_then(|scale| badge_locator.level_field(&band, scale))
                    && visible(
                        c,
                        Region {
                            x: lx as i32,
                            y: top + ly as i32,
                            w: lw as i32,
                            h: lh as i32,
                        },
                    )
                    .is_ok()
                {
                    level = maple_exp::level::read(
                        &image::imageops::crop_imm(&band, lx, ly, lw, lh).to_image(),
                        &mut reader,
                    )?;
                }
                if tracker.mode == maple_exp::ledger::Mode::Frozen {
                    levels = Default::default();
                }
                if ui.is_some_and(|ui| ui.closed() || ui.revision() != revision) {
                    return Err("采样代次已失效".into());
                }
                let (status, gain) =
                    levels.feed(&mut tracker, at, value, reading.cap, level, reading.percent);
                Ok((reading, at, status, gain, level))
            })();
            let now = origin.elapsed().as_secs_f64();
            if matches!(
                tracker.mode,
                maple_exp::ledger::Mode::Frozen | maple_exp::ledger::Mode::Blocked
            ) && let Some(start) = active_since.take()
            {
                accumulated += now - start;
            }
            match sample {
                Ok((reading, at, status, gain, level)) => {
                    if matches!(
                        status,
                        "baseline" | "ok" | "gap" | "auto_level" | "auto_level_gap"
                    ) {
                        let elapsed = accumulated + at - *active_since.get_or_insert(at);
                        if let Some(writer) = writer.as_mut() {
                            let wall = std::time::SystemTime::now()
                                .duration_since(std::time::UNIX_EPOCH)?
                                .as_secs_f64();
                            writer.append(wall, elapsed, &reading, status, gain, &tracker)?;
                        }
                    }
                    let row = json!({"status":status,"gain":gain,"total":tracker.total,"reading":reading,"level":level,"windows":tracker.rates.windows()});
                    if let Some(ui) = ui {
                        ui.publish(row);
                    } else {
                        println!("{row}");
                    }
                }
                Err(error) => {
                    let row = json!({"status":"waiting","reason":error.to_string(),"total":tracker.total});
                    if let Some(ui) = ui {
                        ui.publish(row);
                    } else {
                        println!("{row}");
                    }
                }
            }
            frames += 1;
            if limit.is_none_or(|limit| frames < limit) {
                std::thread::sleep(Duration::from_secs(1).saturating_sub(began.elapsed()));
            }
        }
        Ok(())
    }

    pub fn run() -> Result<()> {
        let args: Vec<_> = std::env::args().skip(1).collect();
        match args.as_slice() {
            [] => {
                let folder = std::env::current_exe()?
                    .parent()
                    .ok_or("缺少程序目录")?
                    .to_owned();
                let dll = folder.join("onnxruntime.dll");
                let model = folder.join("ch_PP-OCRv3_rec_infer.onnx");
                return super::desktop::run(
                    dll.to_str().ok_or("无效 DLL 路径")?,
                    model.to_str().ok_or("无效模型路径")?,
                    None,
                );
            }
            [cmd, runtime, model] if cmd == "desktop" => {
                return super::desktop::run(runtime, model, None);
            }
            [cmd, runtime, model, db] if cmd == "desktop" => {
                return super::desktop::run(runtime, model, Some(db));
            }
            [cmd, runtime, model] if cmd == "watch" => {
                return watch(runtime, model, None, None, None);
            }
            [cmd, runtime, model, count] if cmd == "watch" => {
                return watch(runtime, model, Some(count.parse()?), None, None);
            }
            [cmd, runtime, model, db] if cmd == "record" => {
                return watch(runtime, model, None, Some(db), None);
            }
            [cmd, runtime, model, db, count] if cmd == "record" => {
                return watch(runtime, model, Some(count.parse()?), Some(db), None);
            }
            _ => {}
        }
        let [mode, left, top, width, height] = args.as_slice() else {
            return Err("usage: maple-screen <hud|quiz> <left> <top> <width> <height>".into());
        };
        if !matches!(mode.as_str(), "hud" | "quiz") {
            return Err("unknown mode".into());
        }
        let r = Region {
            x: left.parse()?,
            y: top.parse()?,
            w: width.parse()?,
            h: height.parse()?,
        };
        let pixels = capture(r)?;
        if mode == "hud" {
            println!("{}", json!({"value":Hud::bundled()?.read(&pixels)}));
        } else {
            let text = read_text(pixels)?;
            // Windows OCR does not supply the pinned recognizer's confidence.
            // Use the reference-only suggestion branch for this acquisition path.
            let bank = Bank::bundled()?;
            println!("{}", json!({"text":text,"result":bank.suggest(&text)}));
        }
        Ok(())
    }
}

#[cfg(windows)]
fn main() -> Result<(), Box<dyn std::error::Error>> {
    screen::run()
}
#[cfg(not(windows))]
fn main() {
    eprintln!("maple-screen requires Windows");
    std::process::exit(1);
}
