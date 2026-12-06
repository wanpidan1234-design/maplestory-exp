//! Read a user-selected field of the visible game window. Coordinates are
//! physical pixels relative to its client area. No game input is generated.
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

    pub fn run() -> Result<()> {
        let args: Vec<_> = std::env::args().skip(1).collect();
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
