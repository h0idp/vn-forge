//! Full virtual borderless-fullscreen display hook ported from LOST M (`pantalla_moderna.c`).
//!
//! Intercepts `ChangeDisplaySettingsA/W`, `SetWindowPos`, `GetDC`, `ReleaseDC`,
//! `BeginPaint`, `EndPaint`, `ScreenToClient`, and `ClientToScreen` so fixed-resolution
//! GDI visual novels stay at native desktop resolution with aspect-ratio-preserving scaling,
//! preventing Alt-Tab window resizing on other open Windows applications.

#![cfg(target_os = "windows")]

use std::ffi::c_void;
use std::sync::Mutex;

const GWL_STYLE: i32 = -16;
const GWL_EXSTYLE: i32 = -20;
const WS_POPUP: i32 = 0x8000_0000u32 as i32;
const WS_VISIBLE: i32 = 0x1000_0000;
const WS_CLIPCHILDREN: i32 = 0x0200_0000;

const MONITOR_DEFAULTTONEAREST: u32 = 2;
const SWP_NOSIZE: u32 = 0x0001;
const SWP_NOMOVE: u32 = 0x0002;
const SWP_FRAMECHANGED: u32 = 0x0020;
const SWP_SHOWWINDOW: u32 = 0x0040;
const HWND_TOPMOST: *mut c_void = (-1isize) as *mut c_void;

const CDS_TEST: u32 = 0x0000_0002;
const DISP_CHANGE_SUCCESSFUL: i32 = 0;
const WM_DISPLAYCHANGE: u32 = 0x007E;
const SMTO_BLOCK: u32 = 0x0001;
const SMTO_ABORTIFHUNG: u32 = 0x0002;
const SM_CXSCREEN: i32 = 0;
const SM_CYSCREEN: i32 = 1;

const BI_RGB: u32 = 0;
const DIB_RGB_COLORS: u32 = 0;
const SRCCOPY: u32 = 0x00CC_0020;
const BLACKNESS: u32 = 0x0000_0042;
const HALFTONE: i32 = 4;

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Point {
    pub x: i32,
    pub y: i32,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct Rect {
    pub left: i32,
    pub top: i32,
    pub right: i32,
    pub bottom: i32,
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct MonitorInfo {
    pub cb_size: u32,
    pub rc_monitor: Rect,
    pub rc_work: Rect,
    pub dw_flags: u32,
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct PaintStruct {
    pub hdc: *mut c_void,
    pub f_erase: i32,
    pub rc_paint: Rect,
    pub f_restore: i32,
    pub f_inc_update: i32,
    pub rgb_reserved: [u8; 32],
}

#[repr(C)]
#[derive(Clone, Copy)]
struct BitmapInfoHeader {
    bi_size: u32,
    bi_width: i32,
    bi_height: i32,
    bi_planes: u16,
    bi_bit_count: u16,
    bi_compression: u32,
    bi_size_image: u32,
    bi_x_pels_per_meter: i32,
    bi_y_pels_per_meter: i32,
    bi_clr_used: u32,
    bi_clr_important: u32,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct BitmapInfo {
    bmi_header: BitmapInfoHeader,
    bmi_colors: [u32; 1],
}

#[derive(Clone, Copy)]
struct PaintState {
    hdc_real: *mut c_void,
    rc_real: Rect,
}

struct DisplayState {
    enabled: bool,
    modern_mode: bool,
    hwnd_game: *mut c_void,
    logical_width: i32,
    logical_height: i32,
    mem_dc: *mut c_void,
    mem_bmp: *mut c_void,
    mem_bmp_prev: *mut c_void,
    back_dc: *mut c_void,
    back_bmp: *mut c_void,
    back_bmp_prev: *mut c_void,
    back_width: i32,
    back_height: i32,
}

unsafe impl Send for DisplayState {}

impl DisplayState {
    const fn new() -> Self {
        Self {
            enabled: false,
            modern_mode: false,
            hwnd_game: std::ptr::null_mut(),
            logical_width: 800,
            logical_height: 600,
            mem_dc: std::ptr::null_mut(),
            mem_bmp: std::ptr::null_mut(),
            mem_bmp_prev: std::ptr::null_mut(),
            back_dc: std::ptr::null_mut(),
            back_bmp: std::ptr::null_mut(),
            back_bmp_prev: std::ptr::null_mut(),
            back_width: 0,
            back_height: 0,
        }
    }
}

static STATE: Mutex<DisplayState> = Mutex::new(DisplayState::new());
thread_local! {
    static PAINT_STACK: std::cell::RefCell<Vec<PaintState>> = const { std::cell::RefCell::new(Vec::new()) };
}

#[link(name = "user32")]
extern "system" {
    fn IsWindow(hwnd: *mut c_void) -> i32;
    fn GetClientRect(hwnd: *mut c_void, lp_rect: *mut Rect) -> i32;
    fn GetSystemMetrics(n_index: i32) -> i32;
    fn MonitorFromWindow(hwnd: *mut c_void, dw_flags: u32) -> *mut c_void;
    fn GetMonitorInfoW(hmonitor: *mut c_void, lpmi: *mut MonitorInfo) -> i32;
    fn SetWindowLongA(hwnd: *mut c_void, n_index: i32, dw_new_long: i32) -> i32;
    fn SetWindowPos(
        hwnd: *mut c_void,
        hwnd_insert_after: *mut c_void,
        x: i32,
        y: i32,
        cx: i32,
        cy: i32,
        u_flags: u32,
    ) -> i32;
    fn SendMessageTimeoutA(
        hwnd: *mut c_void,
        msg: u32,
        w_param: usize,
        l_param: isize,
        fu_flags: u32,
        u_timeout: u32,
        lpdw_result: *mut usize,
    ) -> isize;
    fn GetDC(hwnd: *mut c_void) -> *mut c_void;
    fn ReleaseDC(hwnd: *mut c_void, hdc: *mut c_void) -> i32;
    fn BeginPaint(hwnd: *mut c_void, lp_paint: *mut PaintStruct) -> *mut c_void;
    fn EndPaint(hwnd: *mut c_void, lp_paint: *const PaintStruct) -> i32;
    fn ScreenToClient(hwnd: *mut c_void, lp_point: *mut Point) -> i32;
    fn ClientToScreen(hwnd: *mut c_void, lp_point: *mut Point) -> i32;
}

#[link(name = "gdi32")]
extern "system" {
    fn CreateCompatibleDC(hdc: *mut c_void) -> *mut c_void;
    fn DeleteDC(hdc: *mut c_void) -> i32;
    fn CreateDIBSection(
        hdc: *mut c_void,
        lpbmi: *const BitmapInfo,
        usage: u32,
        ppv_bits: *mut *mut c_void,
        h_section: *mut c_void,
        offset: u32,
    ) -> *mut c_void;
    fn SelectObject(hdc: *mut c_void, h: *mut c_void) -> *mut c_void;
    fn DeleteObject(ho: *mut c_void) -> i32;
    fn PatBlt(hdc: *mut c_void, x: i32, y: i32, w: i32, h: i32, rop: u32) -> i32;
    fn BitBlt(
        hdc: *mut c_void,
        x: i32,
        y: i32,
        cx: i32,
        cy: i32,
        hdc_src: *mut c_void,
        x1: i32,
        y1: i32,
        rop: u32,
    ) -> i32;
    fn StretchBlt(
        hdc_dest: *mut c_void,
        x_dest: i32,
        y_dest: i32,
        w_dest: i32,
        h_dest: i32,
        hdc_src: *mut c_void,
        x_src: i32,
        y_src: i32,
        w_src: i32,
        h_src: i32,
        rop: u32,
    ) -> i32;
    fn SetStretchBltMode(hdc: *mut c_void, mode: i32) -> i32;
    fn SetBrushOrgEx(hdc: *mut c_void, x: i32, y: i32, lppt: *mut Point) -> i32;
}

pub fn init(enabled: bool, logical_width: i32, logical_height: i32) {
    if let Ok(mut st) = STATE.lock() {
        st.enabled = enabled;
        if logical_width > 0 && logical_height > 0 {
            st.logical_width = logical_width;
            st.logical_height = logical_height;
        }
    }
}

pub fn register_window(hwnd: *mut c_void, hwnd_parent: *mut c_void) {
    if hwnd.is_null() || !hwnd_parent.is_null() {
        return;
    }
    if let Ok(mut st) = STATE.lock() {
        if !st.enabled {
            return;
        }
        if st.hwnd_game.is_null() {
            st.hwnd_game = hwnd;
        }
    }
}

fn ensure_dib_surface(width: i32, height: i32) -> Option<(*mut c_void, *mut c_void, *mut c_void)> {
    if width <= 0 || height <= 0 {
        return None;
    }
    unsafe {
        let dc = CreateCompatibleDC(std::ptr::null_mut());
        if dc.is_null() {
            return None;
        }
        let bmi = BitmapInfo {
            bmi_header: BitmapInfoHeader {
                bi_size: std::mem::size_of::<BitmapInfoHeader>() as u32,
                bi_width: width,
                bi_height: -height,
                bi_planes: 1,
                bi_bit_count: 32,
                bi_compression: BI_RGB,
                bi_size_image: 0,
                bi_x_pels_per_meter: 0,
                bi_y_pels_per_meter: 0,
                bi_clr_used: 0,
                bi_clr_important: 0,
            },
            bmi_colors: [0],
        };
        let mut bits: *mut c_void = std::ptr::null_mut();
        let bmp = CreateDIBSection(
            dc,
            &bmi,
            DIB_RGB_COLORS,
            &mut bits,
            std::ptr::null_mut(),
            0,
        );
        if bmp.is_null() {
            let _ = DeleteDC(dc);
            return None;
        }
        let prev = SelectObject(dc, bmp);
        if prev.is_null() || prev == (-1isize) as *mut c_void {
            let _ = DeleteObject(bmp);
            let _ = DeleteDC(dc);
            return None;
        }
        Some((dc, bmp, prev))
    }
}

fn ensure_mem_dc(st: &mut DisplayState) -> bool {
    if !st.mem_dc.is_null() {
        return true;
    }
    if let Some((dc, bmp, prev)) = ensure_dib_surface(st.logical_width, st.logical_height) {
        unsafe {
            let _ = PatBlt(dc, 0, 0, st.logical_width, st.logical_height, BLACKNESS);
        }
        st.mem_dc = dc;
        st.mem_bmp = bmp;
        st.mem_bmp_prev = prev;
        true
    } else {
        false
    }
}

fn release_backbuffer(st: &mut DisplayState) {
    if st.back_dc.is_null() {
        return;
    }
    unsafe {
        if !st.back_bmp_prev.is_null() {
            let _ = SelectObject(st.back_dc, st.back_bmp_prev);
            st.back_bmp_prev = std::ptr::null_mut();
        }
        if !st.back_bmp.is_null() {
            let _ = DeleteObject(st.back_bmp);
            st.back_bmp = std::ptr::null_mut();
        }
        let _ = DeleteDC(st.back_dc);
    }
    st.back_dc = std::ptr::null_mut();
    st.back_width = 0;
    st.back_height = 0;
}

fn ensure_backbuffer(st: &mut DisplayState, width: i32, height: i32) -> bool {
    if !st.back_dc.is_null() && st.back_width == width && st.back_height == height {
        return true;
    }
    release_backbuffer(st);
    if let Some((dc, bmp, prev)) = ensure_dib_surface(width, height) {
        st.back_dc = dc;
        st.back_bmp = bmp;
        st.back_bmp_prev = prev;
        st.back_width = width;
        st.back_height = height;
        true
    } else {
        false
    }
}

pub fn calc_dest_rect(cw: i32, ch: i32, lw: i32, lh: i32) -> (i32, i32, i32, i32) {
    let (dw, dh) = if (cw as i64) * (lh as i64) >= (ch as i64) * (lw as i64) {
        let dh = ch;
        let dw = ((ch as i64) * (lw as i64) / (lh as i64)) as i32;
        (dw.min(cw), dh)
    } else {
        let dw = cw;
        let dh = ((cw as i64) * (lh as i64) / (lw as i64)) as i32;
        (dw, dh.min(ch))
    };
    let ox = (cw - dw) / 2;
    let oy = (ch - dh) / 2;
    (dw, dh, ox, oy)
}

pub fn map_factors(cw: i32, ch: i32, lw: i32, lh: i32) -> (f64, f64, f64) {
    let ex = cw as f64 / lw as f64;
    let ey = ch as f64 / lh as f64;
    let e = ex.min(ey);
    let ox = (cw as f64 - (lw as f64) * e) * 0.5;
    let oy = (ch as f64 - (lh as f64) * e) * 0.5;
    (e, ox, oy)
}

fn present_to_window() {
    let Ok(mut st) = STATE.lock() else {
        return;
    };
    if st.hwnd_game.is_null() || st.mem_dc.is_null() {
        return;
    }
    unsafe {
        let mut rc = Rect::default();
        if GetClientRect(st.hwnd_game, &mut rc) == 0 {
            return;
        }
        let cw = rc.right - rc.left;
        let ch = rc.bottom - rc.top;
        if cw <= 0 || ch <= 0 {
            return;
        }
        if !ensure_backbuffer(&mut st, cw, ch) {
            return;
        }
        let dc_real = GetDC(st.hwnd_game);
        if dc_real.is_null() {
            return;
        }
        let _ = PatBlt(st.back_dc, 0, 0, cw, ch, BLACKNESS);
        let (dw, dh, ox, oy) = calc_dest_rect(cw, ch, st.logical_width, st.logical_height);
        if dw > 0 && dh > 0 {
            let prev_mode = SetStretchBltMode(st.back_dc, HALFTONE);
            let mut prev_org = Point::default();
            let has_org = SetBrushOrgEx(st.back_dc, 0, 0, &mut prev_org) != 0;
            let _ = StretchBlt(
                st.back_dc,
                ox,
                oy,
                dw,
                dh,
                st.mem_dc,
                0,
                0,
                st.logical_width,
                st.logical_height,
                SRCCOPY,
            );
            if has_org {
                let _ = SetBrushOrgEx(st.back_dc, prev_org.x, prev_org.y, std::ptr::null_mut());
            }
            if prev_mode != 0 {
                let _ = SetStretchBltMode(st.back_dc, prev_mode);
            }
        }
        let _ = BitBlt(dc_real, 0, 0, cw, ch, st.back_dc, 0, 0, SRCCOPY);
        let _ = ReleaseDC(st.hwnd_game, dc_real);
    }
}

fn apply_borderless_fullscreen(hwnd: *mut c_void) {
    if hwnd.is_null() {
        return;
    }
    unsafe {
        if IsWindow(hwnd) == 0 {
            return;
        }
        let _ = SetWindowLongA(hwnd, GWL_STYLE, WS_POPUP | WS_VISIBLE | WS_CLIPCHILDREN);
        let _ = SetWindowLongA(hwnd, GWL_EXSTYLE, 0);
        let monitor = MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST);
        let mut mi = MonitorInfo {
            cb_size: std::mem::size_of::<MonitorInfo>() as u32,
            rc_monitor: Rect::default(),
            rc_work: Rect::default(),
            dw_flags: 0,
        };
        if !monitor.is_null() && GetMonitorInfoW(monitor, &mut mi) != 0 {
            let _ = SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                mi.rc_monitor.left,
                mi.rc_monitor.top,
                mi.rc_monitor.right - mi.rc_monitor.left,
                mi.rc_monitor.bottom - mi.rc_monitor.top,
                SWP_FRAMECHANGED | SWP_SHOWWINDOW,
            );
        }
    }
}

fn notify_display_change(hwnd: *mut c_void, width: i32, height: i32) {
    if hwnd.is_null() {
        return;
    }
    unsafe {
        if IsWindow(hwnd) == 0 {
            return;
        }
        let lparam = ((width as u16 as usize) | ((height as u16 as usize) << 16)) as isize;
        let _ = SendMessageTimeoutA(
            hwnd,
            WM_DISPLAYCHANGE,
            32,
            lparam,
            SMTO_ABORTIFHUNG | SMTO_BLOCK,
            2000,
            std::ptr::null_mut(),
        );
    }
}

fn handle_change_display_settings(lp_dev_mode: *mut c_void, dw_flags: u32) -> i32 {
    if !lp_dev_mode.is_null() {
        if (dw_flags & CDS_TEST) != 0 {
            return DISP_CHANGE_SUCCESSFUL;
        }
        let (hwnd, lw, lh) = {
            let Ok(mut st) = STATE.lock() else {
                return DISP_CHANGE_SUCCESSFUL;
            };
            st.modern_mode = true;
            (st.hwnd_game, st.logical_width, st.logical_height)
        };
        apply_borderless_fullscreen(hwnd);
        notify_display_change(hwnd, lw, lh);
        return DISP_CHANGE_SUCCESSFUL;
    }

    let hwnd = {
        let Ok(mut st) = STATE.lock() else {
            return DISP_CHANGE_SUCCESSFUL;
        };
        st.modern_mode = false;
        st.hwnd_game
    };
    unsafe {
        notify_display_change(hwnd, GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN));
    }
    DISP_CHANGE_SUCCESSFUL
}

pub unsafe extern "system" fn hook_change_display_settings_a(
    lp_dev_mode: *mut c_void,
    dw_flags: u32,
) -> i32 {
    handle_change_display_settings(lp_dev_mode, dw_flags)
}

pub unsafe extern "system" fn hook_change_display_settings_w(
    lp_dev_mode: *mut c_void,
    dw_flags: u32,
) -> i32 {
    handle_change_display_settings(lp_dev_mode, dw_flags)
}

pub unsafe extern "system" fn hook_set_window_pos(
    hwnd: *mut c_void,
    hwnd_insert_after: *mut c_void,
    mut x: i32,
    mut y: i32,
    mut cx: i32,
    mut cy: i32,
    mut u_flags: u32,
) -> i32 {
    let active = STATE
        .lock()
        .map(|st| st.enabled && st.modern_mode && !hwnd.is_null() && hwnd == st.hwnd_game)
        .unwrap_or(false);
    if active {
        let monitor = MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST);
        let mut mi = MonitorInfo {
            cb_size: std::mem::size_of::<MonitorInfo>() as u32,
            rc_monitor: Rect::default(),
            rc_work: Rect::default(),
            dw_flags: 0,
        };
        if !monitor.is_null() && GetMonitorInfoW(monitor, &mut mi) != 0 {
            x = mi.rc_monitor.left;
            y = mi.rc_monitor.top;
            cx = mi.rc_monitor.right - mi.rc_monitor.left;
            cy = mi.rc_monitor.bottom - mi.rc_monitor.top;
            u_flags &= !(SWP_NOMOVE | SWP_NOSIZE);
        }
    }
    SetWindowPos(hwnd, hwnd_insert_after, x, y, cx, cy, u_flags)
}

pub unsafe extern "system" fn hook_get_dc(hwnd: *mut c_void) -> *mut c_void {
    if let Ok(mut st) = STATE.lock() {
        if st.enabled && st.modern_mode && !hwnd.is_null() && hwnd == st.hwnd_game {
            if ensure_mem_dc(&mut st) {
                return st.mem_dc;
            }
        }
    }
    GetDC(hwnd)
}

pub unsafe extern "system" fn hook_release_dc(hwnd: *mut c_void, hdc: *mut c_void) -> i32 {
    let (is_mem, is_game) = STATE
        .lock()
        .map(|st| (!hdc.is_null() && hdc == st.mem_dc, !hwnd.is_null() && hwnd == st.hwnd_game))
        .unwrap_or((false, false));
    if is_mem {
        if is_game {
            present_to_window();
        }
        return 1;
    }
    ReleaseDC(hwnd, hdc)
}

pub unsafe extern "system" fn hook_begin_paint(
    hwnd: *mut c_void,
    lp_paint: *mut PaintStruct,
) -> *mut c_void {
    let dc_real = BeginPaint(hwnd, lp_paint);
    if dc_real.is_null() || lp_paint.is_null() {
        return dc_real;
    }
    let (mem_dc, lw, lh) = {
        let Ok(mut st) = STATE.lock() else {
            return dc_real;
        };
        if !(st.enabled && st.modern_mode && !hwnd.is_null() && hwnd == st.hwnd_game) {
            return dc_real;
        }
        if !ensure_mem_dc(&mut st) {
            return dc_real;
        }
        (st.mem_dc, st.logical_width, st.logical_height)
    };
    PAINT_STACK.with(|stack| {
        stack.borrow_mut().push(PaintState {
            hdc_real: (*lp_paint).hdc,
            rc_real: (*lp_paint).rc_paint,
        });
    });
    (*lp_paint).hdc = mem_dc;
    (*lp_paint).rc_paint = Rect {
        left: 0,
        top: 0,
        right: lw,
        bottom: lh,
    };
    mem_dc
}

pub unsafe extern "system" fn hook_end_paint(
    hwnd: *mut c_void,
    lp_paint: *const PaintStruct,
) -> i32 {
    if !lp_paint.is_null() {
        let (is_mem, is_game) = STATE
            .lock()
            .map(|st| {
                (
                    !(*lp_paint).hdc.is_null() && (*lp_paint).hdc == st.mem_dc,
                    !hwnd.is_null() && hwnd == st.hwnd_game,
                )
            })
            .unwrap_or((false, false));
        if is_mem && is_game {
            let saved = PAINT_STACK.with(|stack| stack.borrow_mut().pop());
            if let Some(prev) = saved {
                let mut local = *lp_paint;
                local.hdc = prev.hdc_real;
                local.rc_paint = prev.rc_real;
                let res = EndPaint(hwnd, &local);
                present_to_window();
                return res;
            }
        }
    }
    EndPaint(hwnd, lp_paint)
}

pub unsafe extern "system" fn hook_screen_to_client(
    hwnd: *mut c_void,
    lp_point: *mut Point,
) -> i32 {
    if lp_point.is_null() {
        return ScreenToClient(hwnd, lp_point);
    }
    let (active, lw, lh) = STATE
        .lock()
        .map(|st| {
            (
                st.enabled && st.modern_mode && !hwnd.is_null() && hwnd == st.hwnd_game,
                st.logical_width,
                st.logical_height,
            )
        })
        .unwrap_or((false, 800, 600));
    if !active {
        return ScreenToClient(hwnd, lp_point);
    }
    let mut rc = Rect::default();
    let mut origin = Point::default();
    if GetClientRect(hwnd, &mut rc) == 0 || ClientToScreen(hwnd, &mut origin) == 0 {
        return ScreenToClient(hwnd, lp_point);
    }
    let cw = rc.right - rc.left;
    let ch = rc.bottom - rc.top;
    if cw <= 0 || ch <= 0 {
        return ScreenToClient(hwnd, lp_point);
    }
    let (scale, ox, oy) = map_factors(cw, ch, lw, lh);
    if scale <= 0.0 {
        return ScreenToClient(hwnd, lp_point);
    }
    let lx = (((*lp_point).x - origin.x) as f64 - ox) / scale;
    let ly = (((*lp_point).y - origin.y) as f64 - oy) / scale;
    let ix = lx.round() as i32;
    let iy = ly.round() as i32;
    (*lp_point).x = ix.clamp(0, lw - 1);
    (*lp_point).y = iy.clamp(0, lh - 1);
    1
}

pub unsafe extern "system" fn hook_client_to_screen(
    hwnd: *mut c_void,
    lp_point: *mut Point,
) -> i32 {
    if lp_point.is_null() {
        return ClientToScreen(hwnd, lp_point);
    }
    let (active, lw, lh) = STATE
        .lock()
        .map(|st| {
            (
                st.enabled && st.modern_mode && !hwnd.is_null() && hwnd == st.hwnd_game,
                st.logical_width,
                st.logical_height,
            )
        })
        .unwrap_or((false, 800, 600));
    if !active {
        return ClientToScreen(hwnd, lp_point);
    }
    let mut rc = Rect::default();
    let mut origin = Point::default();
    if GetClientRect(hwnd, &mut rc) == 0 || ClientToScreen(hwnd, &mut origin) == 0 {
        return ClientToScreen(hwnd, lp_point);
    }
    let cw = rc.right - rc.left;
    let ch = rc.bottom - rc.top;
    if cw <= 0 || ch <= 0 {
        return ClientToScreen(hwnd, lp_point);
    }
    let (scale, ox, oy) = map_factors(cw, ch, lw, lh);
    let sx = origin.x as f64 + ox + ((*lp_point).x as f64) * scale;
    let sy = origin.y as f64 + oy + ((*lp_point).y as f64) * scale;
    (*lp_point).x = sx.round() as i32;
    (*lp_point).y = sy.round() as i32;
    1
}
