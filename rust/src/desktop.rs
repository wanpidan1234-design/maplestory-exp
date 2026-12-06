//! Native observation panel. UI and capture threads exchange owned snapshots.
use serde_json::{Value, json};
use std::{
    cell::RefCell,
    error::Error,
    ptr,
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicU64, Ordering},
    },
};
use windows_sys::Win32::{
    Foundation::*,
    Graphics::Gdi::*,
    System::LibraryLoader::GetModuleHandleW,
    UI::{HiDpi::*, WindowsAndMessaging::*},
};

#[derive(Default)]
pub struct Control {
    closed: AtomicBool,
    generation: AtomicU64,
    row: Mutex<Option<Value>>,
}
impl Control {
    pub fn closed(&self) -> bool {
        self.closed.load(Ordering::Acquire)
    }
    pub fn paused(&self) -> bool {
        self.revision() & 1 != 0
    }
    pub fn revision(&self) -> u64 {
        self.generation.load(Ordering::Acquire)
    }
    pub fn publish(&self, row: Value) {
        *self.row.lock().unwrap_or_else(|p| p.into_inner()) = Some(row);
    }
}

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(Some(0)).collect()
}
fn rgb(r: u32, g: u32, b: u32) -> u32 {
    r | (g << 8) | (b << 16)
}
fn text(hwnd: HWND, s: &str) {
    unsafe {
        SetWindowTextW(hwnd, wide(s).as_ptr());
    }
}
#[derive(Clone)]
struct Panel {
    control: Arc<Control>,
    background: HBRUSH,
    status: HWND,
    primary: HWND,
    detail: HWND,
    windows: HWND,
    pause: HWND,
}
thread_local! {static PANEL:RefCell<Option<Panel>>=const{RefCell::new(None)};}

fn update(p: &Panel) {
    let Some(row) = p
        .control
        .row
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .take()
    else {
        return;
    };
    let state = row["status"].as_str().unwrap_or("");
    let label = match state {
        "waiting" | "error" => row["reason"].as_str().unwrap_or("等待游戏画面"),
        "paused" => "已暂停",
        "baseline" => "已建立经验基线",
        "ok" => "正在记录",
        "gap" => "已接续",
        "auto_level" => "已确认升级",
        "auto_level_gap" => "已确认升级 · 经验下界",
        "level_pending" => "等待确认等级变化",
        "blocked" | "level_mismatch" | "decrease" => "经验变化待确认",
        _ => "正在读取游戏画面",
    };
    text(p.status, label);
    let rate = |n: usize| {
        row["windows"][n]["per_minute"]
            .as_f64()
            .map(|v| format!("{v:.0}"))
            .unwrap_or_else(|| "—".into())
    };
    text(p.primary, &format!("{}  EXP / 分", rate(0)));
    let exp = row["reading"]["current"]
        .as_u64()
        .map(|n| n.to_string())
        .unwrap_or_else(|| "—".into());
    let percent = row["reading"]["percent"]
        .as_f64()
        .map(|v| format!(" ({v:.2}%)"))
        .unwrap_or_default();
    text(
        p.detail,
        &format!(
            "当前经验  {exp}{percent}\r\n累计收益  {}",
            row["total"].as_u64().unwrap_or_default()
        ),
    );
    text(
        p.windows,
        &format!(
            "2 分钟    {}       5 分钟    {}\r\n10 分钟  {}       30 分钟  {}",
            rate(1),
            rate(2),
            rate(3),
            rate(4)
        ),
    );
}

unsafe extern "system" fn procedure(hwnd: HWND, msg: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    let panel = PANEL.with(|p| p.borrow().clone());
    // Only the window thread owns HWNDs and dispatches these messages.
    unsafe {
        match msg {
            WM_TIMER if w == 1 => {
                if let Some(p) = panel {
                    update(&p);
                }
                0
            }
            WM_COMMAND if w & 0xffff == 1 => {
                if let Some(p) = panel {
                    let old = p.control.generation.fetch_add(1, Ordering::AcqRel) & 1 != 0;
                    text(p.pause, if old { "暂停记录" } else { "继续记录" });
                }
                0
            }
            WM_CTLCOLORSTATIC => {
                if let Some(p) = panel {
                    SetTextColor(
                        w as HDC,
                        if l as HWND == p.primary {
                            rgb(145, 207, 233)
                        } else {
                            rgb(227, 243, 253)
                        },
                    );
                    SetBkColor(w as HDC, rgb(21, 43, 64));
                    p.background as LRESULT
                } else {
                    DefWindowProcW(hwnd, msg, w, l)
                }
            }
            WM_DESTROY => {
                if let Some(p) = panel {
                    p.control.closed.store(true, Ordering::Release);
                }
                KillTimer(hwnd, 1);
                PostQuitMessage(0);
                0
            }
            _ => DefWindowProcW(hwnd, msg, w, l),
        }
    }
}

struct Paint {
    brush: HBRUSH,
    body: HFONT,
    large: HFONT,
}
impl Drop for Paint {
    fn drop(&mut self) {
        unsafe {
            for object in [self.brush, self.body, self.large] {
                if !object.is_null() {
                    DeleteObject(object);
                }
            }
        }
    }
}

fn native(control: Arc<Control>) -> Result<(), Box<dyn Error>> {
    // All window object pointers below are borrowed by Win32 only for the
    // duration of each call. Fonts and brush outlive every window using them.
    unsafe {
        SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        let instance = GetModuleHandleW(ptr::null());
        let class = wide("MapleRustObserverPanel");
        let dpi = GetDpiForSystem().max(96);
        let px = |v: i32| (i64::from(v) * i64::from(dpi) / 96) as i32;
        let font = |size: i32, weight| {
            CreateFontW(
                -px(size),
                0,
                0,
                0,
                weight,
                0,
                0,
                0,
                1,
                0,
                0,
                5,
                0,
                wide("Microsoft YaHei UI").as_ptr(),
            )
        };
        let paint = Paint {
            brush: CreateSolidBrush(rgb(21, 43, 64)),
            body: font(15, 400),
            large: font(30, 700),
        };
        if paint.brush.is_null() || paint.body.is_null() || paint.large.is_null() {
            return Err("无法创建面板绘图资源".into());
        }
        let wc = WNDCLASSW {
            lpfnWndProc: Some(procedure),
            hInstance: instance,
            lpszClassName: class.as_ptr(),
            hCursor: LoadCursorW(ptr::null_mut(), IDC_ARROW),
            hbrBackground: paint.brush,
            ..Default::default()
        };
        if RegisterClassW(&wc) == 0 {
            return Err(std::io::Error::last_os_error().into());
        }
        let hwnd = CreateWindowExW(
            0,
            class.as_ptr(),
            wide("冒险岛 · 经验观察器 (Rust)").as_ptr(),
            WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX,
            CW_USEDEFAULT,
            CW_USEDEFAULT,
            px(360),
            px(356),
            ptr::null_mut(),
            ptr::null_mut(),
            instance,
            ptr::null(),
        );
        if hwnd.is_null() {
            UnregisterClassW(class.as_ptr(), instance);
            return Err(std::io::Error::last_os_error().into());
        }
        let child =
            |class: &str, label: &str, style: u32, pos: [i32; 4], id: usize, font: HFONT| {
                let [x, y, width, height] = pos;
                let child = CreateWindowExW(
                    0,
                    wide(class).as_ptr(),
                    wide(label).as_ptr(),
                    WS_CHILD | WS_VISIBLE | style,
                    px(x),
                    px(y),
                    px(width),
                    px(height),
                    hwnd,
                    id as HMENU,
                    instance,
                    ptr::null(),
                );
                if !child.is_null() {
                    SendMessageW(child, WM_SETFONT, font as WPARAM, 1);
                }
                child
            };
        let status = child(
            "STATIC",
            "正在打开观察器",
            0,
            [18, 14, 318, 40],
            0,
            paint.body,
        );
        let primary = child(
            "STATIC",
            "—  EXP / 分",
            0,
            [18, 57, 318, 48],
            0,
            paint.large,
        );
        let windows = child("STATIC", "", 0, [18, 120, 318, 54], 0, paint.body);
        let detail = child("STATIC", "", 0, [18, 186, 318, 58], 0, paint.body);
        let pause = child(
            "BUTTON",
            "暂停记录",
            WS_TABSTOP,
            [18, 258, 122, 35],
            1,
            paint.body,
        );
        if [status, primary, windows, detail, pause]
            .iter()
            .any(|h| h.is_null())
        {
            DestroyWindow(hwnd);
            UnregisterClassW(class.as_ptr(), instance);
            return Err("无法创建统计控件".into());
        }
        PANEL.with(|p| {
            p.replace(Some(Panel {
                control,
                background: paint.brush,
                status,
                primary,
                detail,
                windows,
                pause,
            }))
        });
        ShowWindow(hwnd, SW_SHOWNORMAL);
        let timer = SetTimer(hwnd, 1, 100, None);
        let mut message = MSG::default();
        let result = if timer == 0 {
            Err("无法启动面板刷新".into())
        } else {
            loop {
                match GetMessageW(&mut message, ptr::null_mut(), 0, 0) {
                    -1 => break Err(std::io::Error::last_os_error().into()),
                    0 => break Ok(()),
                    _ => {
                        if IsDialogMessageW(hwnd, &message) == 0 {
                            TranslateMessage(&message);
                            DispatchMessageW(&message);
                        }
                    }
                }
            }
        };
        if IsWindow(hwnd) != 0 {
            DestroyWindow(hwnd);
        }
        PANEL.with(|p| p.replace(None));
        UnregisterClassW(class.as_ptr(), instance);
        result
    }
}

pub fn run(runtime: &str, model: &str, db: Option<&str>) -> Result<(), Box<dyn Error>> {
    let shared = Arc::new(Control::default());
    let worker = shared.clone();
    let (runtime, model, db) = (runtime.to_owned(), model.to_owned(), db.map(str::to_owned));
    let thread = std::thread::spawn(move || {
        if let Err(error) =
            super::screen::watch(&runtime, &model, None, db.as_deref(), Some(&worker))
        {
            worker.publish(json!({"status":"error","reason":error.to_string()}));
        }
    });
    let result = native(shared.clone());
    shared.closed.store(true, Ordering::Release);
    thread.join().map_err(|_| "采样线程意外退出")?;
    result
}
