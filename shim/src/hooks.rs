//! Win32 locale, codepage, ANSI->Wide path/window/menu, and GDI font hooks.

#![cfg(target_os = "windows")]

use crate::config::ShimConfig;
use crate::iat::{patch_module_iat, HookSpec};
use std::ffi::c_void;
use std::path::PathBuf;
use std::sync::OnceLock;

const CP_ACP: u32 = 0;
const CP_THREAD_ACP: u32 = 3;
const FR_PRIVATE: u32 = 0x10;
const INVALID_HANDLE_VALUE: *mut c_void = (-1isize) as *mut c_void;
const INVALID_FILE_ATTRIBUTES: u32 = 0xFFFF_FFFF;

// Menu flags for InsertMenuA / AppendMenuA / ModifyMenuA
const MF_BITMAP: u32 = 0x0004;
const MF_OWNERDRAW: u32 = 0x0100;
const MF_SEPARATOR: u32 = 0x0800;
const MF_NON_STRING_MASK: u32 = MF_BITMAP | MF_OWNERDRAW | MF_SEPARATOR;

// Menu item info flags for InsertMenuItemA / SetMenuItemInfoA
const MIIM_TYPE: u32 = 0x0000_0010;
const MIIM_STRING: u32 = 0x0000_0040;
const MFT_NON_STRING_MASK: u32 = MF_BITMAP | MF_OWNERDRAW | MF_SEPARATOR;

static CONFIG: OnceLock<ShimConfig> = OnceLock::new();
static CMDLINE_A: OnceLock<Vec<u8>> = OnceLock::new();
static CMDLINE_W: OnceLock<Vec<u16>> = OnceLock::new();

fn cfg() -> &'static ShimConfig {
    CONFIG.get_or_init(ShimConfig::default)
}

#[repr(C)]
#[derive(Clone, Copy)]
struct FileTime {
    low: u32,
    high: u32,
}

#[repr(C)]
pub struct Win32FindDataA {
    file_attributes: u32,
    creation_time: FileTime,
    last_access_time: FileTime,
    last_write_time: FileTime,
    file_size_high: u32,
    file_size_low: u32,
    reserved0: u32,
    reserved1: u32,
    file_name: [u8; 260],
    alternate_file_name: [u8; 14],
}

#[repr(C)]
struct Win32FindDataW {
    file_attributes: u32,
    creation_time: FileTime,
    last_access_time: FileTime,
    last_write_time: FileTime,
    file_size_high: u32,
    file_size_low: u32,
    reserved0: u32,
    reserved1: u32,
    file_name: [u16; 260],
    alternate_file_name: [u16; 14],
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct LogFontA {
    lf_height: i32,
    lf_width: i32,
    lf_escapement: i32,
    lf_orientation: i32,
    lf_weight: i32,
    lf_italic: u8,
    lf_underline: u8,
    lf_strike_out: u8,
    lf_char_set: u8,
    lf_out_precision: u8,
    lf_clip_precision: u8,
    lf_quality: u8,
    lf_pitch_and_family: u8,
    lf_face_name: [u8; 32],
}

#[repr(C)]
#[derive(Clone, Copy)]
struct LogFontW {
    lf_height: i32,
    lf_width: i32,
    lf_escapement: i32,
    lf_orientation: i32,
    lf_weight: i32,
    lf_italic: u8,
    lf_underline: u8,
    lf_strike_out: u8,
    lf_char_set: u8,
    lf_out_precision: u8,
    lf_clip_precision: u8,
    lf_quality: u8,
    lf_pitch_and_family: u8,
    lf_face_name: [u16; 32],
}

/// Exact Win32 `MENUITEMINFOA` / `MENUITEMINFOW` binary layout (identical offsets on x86 and x64).
/// Note: Legacy Win95/Delphi/KiriKiri apps may pass a smaller `cb_size` (omitting `hbmp_item`).
#[repr(C)]
#[derive(Clone, Copy)]
pub struct MenuItemInfoA {
    cb_size: u32,
    f_mask: u32,
    f_type: u32,
    f_state: u32,
    w_id: u32,
    h_sub_menu: *mut c_void,
    hbmp_checked: *mut c_void,
    hbmp_unchecked: *mut c_void,
    dw_item_data: usize,
    dw_type_data: *mut u8,
    cch: u32,
    hbmp_item: *mut c_void,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct MenuItemInfoW {
    cb_size: u32,
    f_mask: u32,
    f_type: u32,
    f_state: u32,
    w_id: u32,
    h_sub_menu: *mut c_void,
    hbmp_checked: *mut c_void,
    hbmp_unchecked: *mut c_void,
    dw_item_data: usize,
    dw_type_data: *mut u16,
    cch: u32,
    hbmp_item: *mut c_void,
}

#[link(name = "kernel32")]
extern "system" {
    fn GetModuleHandleW(lpModuleName: *const u16) -> *mut c_void;
    fn GetModuleFileNameW(hModule: *mut c_void, lpFilename: *mut u16, nSize: u32) -> u32;
    fn GetCommandLineA() -> *mut u8;
    fn GetCommandLineW() -> *mut u16;
    fn MultiByteToWideChar(
        code_page: u32,
        dw_flags: u32,
        lp_multi_byte_str: *const u8,
        cb_multi_byte: i32,
        lp_wide_char_str: *mut u16,
        cch_wide_char: i32,
    ) -> i32;
    fn WideCharToMultiByte(
        code_page: u32,
        dw_flags: u32,
        lp_wide_char_str: *const u16,
        cch_wide_char: i32,
        lp_multi_byte_str: *mut u8,
        cb_multi_byte: i32,
        lp_default_char: *const u8,
        lp_used_default_char: *mut i32,
    ) -> i32;
    fn GetCPInfo(code_page: u32, lp_cp_info: *mut c_void) -> i32;
    fn IsDBCSLeadByteEx(code_page: u32, test_char: u8) -> i32;
    fn CreateFileW(
        lp_file_name: *const u16,
        dw_desired_access: u32,
        dw_share_mode: u32,
        lp_security_attributes: *mut c_void,
        dw_creation_disposition: u32,
        dw_flags_and_attributes: u32,
        h_template_file: *mut c_void,
    ) -> *mut c_void;
    fn FindFirstFileW(
        lp_file_name: *const u16,
        lp_find_file_data: *mut Win32FindDataW,
    ) -> *mut c_void;
    fn FindNextFileW(h_find_file: *mut c_void, lp_find_file_data: *mut Win32FindDataW) -> i32;
    fn GetFileAttributesW(lp_file_name: *const u16) -> u32;
}

#[link(name = "gdi32")]
extern "system" {
    fn CreateFontW(
        c_height: i32,
        c_width: i32,
        c_escapement: i32,
        c_orientation: i32,
        c_weight: i32,
        b_italic: u32,
        b_underline: u32,
        b_strike_out: u32,
        i_char_set: u32,
        i_out_precision: u32,
        i_clip_precision: u32,
        i_quality: u32,
        i_pitch_and_family: u32,
        psz_face_name: *const u16,
    ) -> *mut c_void;
    fn CreateFontIndirectW(lplf: *const LogFontW) -> *mut c_void;
    fn AddFontResourceExW(name: *const u16, fl: u32, res: *mut c_void) -> i32;
}

#[link(name = "user32")]
extern "system" {
    fn SetWindowTextW(hwnd: *mut c_void, lp_string: *const u16) -> i32;
    fn MessageBoxW(
        hwnd: *mut c_void,
        lp_text: *const u16,
        lp_caption: *const u16,
        u_type: u32,
    ) -> i32;
    fn CreateWindowExW(
        dw_ex_style: u32,
        lp_class_name: *const u16,
        lp_window_name: *const u16,
        dw_style: u32,
        x: i32,
        y: i32,
        n_width: i32,
        n_height: i32,
        hwnd_parent: *mut c_void,
        h_menu: *mut c_void,
        h_instance: *mut c_void,
        lp_param: *mut c_void,
    ) -> *mut c_void;
    fn InsertMenuW(
        h_menu: *mut c_void,
        u_position: u32,
        u_flags: u32,
        u_id_new_item: usize,
        lp_new_item: *const u16,
    ) -> i32;
    fn AppendMenuW(
        h_menu: *mut c_void,
        u_flags: u32,
        u_id_new_item: usize,
        lp_new_item: *const u16,
    ) -> i32;
    fn ModifyMenuW(
        h_menu: *mut c_void,
        u_position: u32,
        u_flags: u32,
        u_id_new_item: usize,
        lp_new_item: *const u16,
    ) -> i32;
    fn InsertMenuItemW(
        h_menu: *mut c_void,
        item: u32,
        f_by_position: i32,
        lpmi: *const MenuItemInfoW,
    ) -> i32;
    fn SetMenuItemInfoW(
        h_menu: *mut c_void,
        item: u32,
        f_by_position: i32,
        lpmi: *const MenuItemInfoW,
    ) -> i32;
    fn GetMenuStringW(
        h_menu: *mut c_void,
        u_id_item: u32,
        lp_string: *mut u16,
        cch_max: i32,
        flags: u32,
    ) -> i32;
}

unsafe fn ansi_to_wide_nul(ptr: *const u8, cp: u32) -> Option<Vec<u16>> {
    if ptr.is_null() {
        return None;
    }
    let needed = MultiByteToWideChar(cp, 0, ptr, -1, std::ptr::null_mut(), 0);
    if needed <= 0 {
        return None;
    }
    let mut out = vec![0u16; needed as usize];
    let written = MultiByteToWideChar(cp, 0, ptr, -1, out.as_mut_ptr(), needed);
    if written <= 0 {
        return None;
    }
    Some(out)
}

unsafe fn wide_buf_to_ansi_buf(src: &[u16], dst: &mut [u8], cp: u32) {
    dst.fill(0);
    let _ = WideCharToMultiByte(
        cp,
        0,
        src.as_ptr(),
        -1,
        dst.as_mut_ptr(),
        dst.len() as i32,
        std::ptr::null(),
        std::ptr::null_mut(),
    );
    if let Some(last) = dst.last_mut() {
        *last = 0;
    }
}

unsafe fn copy_find_data_w_to_a(data_w: &Win32FindDataW, out: &mut Win32FindDataA, cp: u32) {
    out.file_attributes = data_w.file_attributes;
    out.creation_time = data_w.creation_time;
    out.last_access_time = data_w.last_access_time;
    out.last_write_time = data_w.last_write_time;
    out.file_size_high = data_w.file_size_high;
    out.file_size_low = data_w.file_size_low;
    out.reserved0 = data_w.reserved0;
    out.reserved1 = data_w.reserved1;
    wide_buf_to_ansi_buf(&data_w.file_name, &mut out.file_name, cp);
    wide_buf_to_ansi_buf(&data_w.alternate_file_name, &mut out.alternate_file_name, cp);
}

// --- Locale & CodePage hooks ---

extern "system" fn hook_get_acp() -> u32 {
    cfg().codepage
}

extern "system" fn hook_get_oemcp() -> u32 {
    cfg().codepage
}

extern "system" fn hook_get_lcid() -> u32 {
    cfg().lcid
}

unsafe extern "system" fn hook_get_cp_info(code_page: u32, lp_cp_info: *mut c_void) -> i32 {
    let cp = if code_page == CP_ACP || code_page == CP_THREAD_ACP {
        cfg().codepage
    } else {
        code_page
    };
    GetCPInfo(cp, lp_cp_info)
}

unsafe extern "system" fn hook_is_dbcs_lead_byte(test_char: u8) -> i32 {
    IsDBCSLeadByteEx(cfg().codepage, test_char)
}

unsafe extern "system" fn hook_multi_byte_to_wide_char(
    code_page: u32,
    dw_flags: u32,
    lp_multi_byte_str: *const u8,
    cb_multi_byte: i32,
    lp_wide_char_str: *mut u16,
    cch_wide_char: i32,
) -> i32 {
    let cp = if code_page == CP_ACP || code_page == CP_THREAD_ACP {
        cfg().codepage
    } else {
        code_page
    };
    MultiByteToWideChar(
        cp,
        dw_flags,
        lp_multi_byte_str,
        cb_multi_byte,
        lp_wide_char_str,
        cch_wide_char,
    )
}

unsafe extern "system" fn hook_wide_char_to_multi_byte(
    code_page: u32,
    dw_flags: u32,
    lp_wide_char_str: *const u16,
    cch_wide_char: i32,
    lp_multi_byte_str: *mut u8,
    cb_multi_byte: i32,
    lp_default_char: *const u8,
    lp_used_default_char: *mut i32,
) -> i32 {
    let cp = if code_page == CP_ACP || code_page == CP_THREAD_ACP {
        cfg().codepage
    } else {
        code_page
    };
    WideCharToMultiByte(
        cp,
        dw_flags,
        lp_wide_char_str,
        cch_wide_char,
        lp_multi_byte_str,
        cb_multi_byte,
        lp_default_char,
        lp_used_default_char,
    )
}

// --- File path ANSI -> Wide hooks ---

unsafe extern "system" fn hook_create_file_a(
    lp_file_name: *const u8,
    dw_desired_access: u32,
    dw_share_mode: u32,
    lp_security_attributes: *mut c_void,
    dw_creation_disposition: u32,
    dw_flags_and_attributes: u32,
    h_template_file: *mut c_void,
) -> *mut c_void {
    let Some(wide) = ansi_to_wide_nul(lp_file_name, cfg().codepage) else {
        return INVALID_HANDLE_VALUE;
    };
    CreateFileW(
        wide.as_ptr(),
        dw_desired_access,
        dw_share_mode,
        lp_security_attributes,
        dw_creation_disposition,
        dw_flags_and_attributes,
        h_template_file,
    )
}

unsafe extern "system" fn hook_find_first_file_a(
    lp_file_name: *const u8,
    lp_find_file_data: *mut Win32FindDataA,
) -> *mut c_void {
    if lp_find_file_data.is_null() {
        return INVALID_HANDLE_VALUE;
    }
    let Some(wide) = ansi_to_wide_nul(lp_file_name, cfg().codepage) else {
        return INVALID_HANDLE_VALUE;
    };
    let mut data_w: Win32FindDataW = std::mem::zeroed();
    let handle = FindFirstFileW(wide.as_ptr(), &mut data_w);
    if handle != INVALID_HANDLE_VALUE {
        copy_find_data_w_to_a(&data_w, &mut *lp_find_file_data, cfg().codepage);
    }
    handle
}

unsafe extern "system" fn hook_find_next_file_a(
    h_find_file: *mut c_void,
    lp_find_file_data: *mut Win32FindDataA,
) -> i32 {
    if lp_find_file_data.is_null() {
        return 0;
    }
    let mut data_w: Win32FindDataW = std::mem::zeroed();
    let ok = FindNextFileW(h_find_file, &mut data_w);
    if ok != 0 {
        copy_find_data_w_to_a(&data_w, &mut *lp_find_file_data, cfg().codepage);
    }
    ok
}

unsafe extern "system" fn hook_get_file_attributes_a(lp_file_name: *const u8) -> u32 {
    let Some(wide) = ansi_to_wide_nul(lp_file_name, cfg().codepage) else {
        return INVALID_FILE_ATTRIBUTES;
    };
    GetFileAttributesW(wide.as_ptr())
}

// --- Window text & MessageBox ANSI -> Wide hooks ---

unsafe extern "system" fn hook_set_window_text_a(hwnd: *mut c_void, lp_string: *const u8) -> i32 {
    let wide = ansi_to_wide_nul(lp_string, cfg().codepage);
    let ptr = wide.as_ref().map_or(std::ptr::null(), |v| v.as_ptr());
    SetWindowTextW(hwnd, ptr)
}

unsafe extern "system" fn hook_message_box_a(
    hwnd: *mut c_void,
    lp_text: *const u8,
    lp_caption: *const u8,
    u_type: u32,
) -> i32 {
    let w_text = ansi_to_wide_nul(lp_text, cfg().codepage);
    let w_cap = ansi_to_wide_nul(lp_caption, cfg().codepage);
    MessageBoxW(
        hwnd,
        w_text.as_ref().map_or(std::ptr::null(), |v| v.as_ptr()),
        w_cap.as_ref().map_or(std::ptr::null(), |v| v.as_ptr()),
        u_type,
    )
}

unsafe extern "system" fn hook_create_window_ex_a(
    dw_ex_style: u32,
    lp_class_name: *const u8,
    lp_window_name: *const u8,
    dw_style: u32,
    x: i32,
    y: i32,
    n_width: i32,
    n_height: i32,
    hwnd_parent: *mut c_void,
    h_menu: *mut c_void,
    h_instance: *mut c_void,
    lp_param: *mut c_void,
) -> *mut c_void {
    // lpClassName can be an integer ATOM (<= 0xFFFF); never dereference ATOMs!
    let is_atom = (lp_class_name as usize) <= 0xFFFF;
    let w_class = if is_atom {
        None
    } else {
        ansi_to_wide_nul(lp_class_name, cfg().codepage)
    };
    let class_ptr: *const u16 = if is_atom {
        lp_class_name as *const u16
    } else {
        w_class.as_ref().map_or(std::ptr::null(), |v| v.as_ptr())
    };
    let w_title = ansi_to_wide_nul(lp_window_name, cfg().codepage);
    let title_ptr = w_title.as_ref().map_or(std::ptr::null(), |v| v.as_ptr());
    let hwnd = CreateWindowExW(
        dw_ex_style,
        class_ptr,
        title_ptr,
        dw_style,
        x,
        y,
        n_width,
        n_height,
        hwnd_parent,
        h_menu,
        h_instance,
        lp_param,
    );
    crate::display::register_window(hwnd, dw_style, hwnd_parent);
    hwnd
}

// --- Native Win32 Menu ANSI -> Wide hooks (prevents menu bar mojibake in KiriKiri/VCL/etc.) ---

unsafe fn menu_item_info_a_to_w(
    lpmi: *const MenuItemInfoA,
) -> Option<(MenuItemInfoW, Option<Vec<u16>>)> {
    if lpmi.is_null() {
        return None;
    }
    let src_cb = (*lpmi).cb_size as usize;
    let full_cb = std::mem::size_of::<MenuItemInfoW>();
    // Minimum valid MENUITEMINFO size is up through `cch` (44 bytes on x86, 72 bytes on x64).
    if src_cb < 40 || src_cb > full_cb {
        return None;
    }
    let mut dst: MenuItemInfoW = std::mem::zeroed();
    std::ptr::copy_nonoverlapping(
        lpmi as *const u8,
        &mut dst as *mut MenuItemInfoW as *mut u8,
        src_cb,
    );

    let has_string = (dst.f_mask & MIIM_STRING) != 0
        || ((dst.f_mask & MIIM_TYPE) != 0 && (dst.f_type & MFT_NON_STRING_MASK) == 0);

    let mut wide_buf: Option<Vec<u16>> = None;
    if has_string && !dst.dw_type_data.is_null() {
        let src_ptr = dst.dw_type_data as *const u8;
        if let Some(mut w) = ansi_to_wide_nul(src_ptr, cfg().codepage) {
            dst.dw_type_data = w.as_mut_ptr();
            dst.cch = w.len().saturating_sub(1) as u32;
            wide_buf = Some(w);
        }
    }
    Some((dst, wide_buf))
}

unsafe extern "system" fn hook_insert_menu_a(
    h_menu: *mut c_void,
    u_position: u32,
    u_flags: u32,
    u_id_new_item: usize,
    lp_new_item: *const u8,
) -> i32 {
    if (u_flags & MF_NON_STRING_MASK) != 0 || lp_new_item.is_null() {
        return InsertMenuW(
            h_menu,
            u_position,
            u_flags,
            u_id_new_item,
            lp_new_item as *const u16,
        );
    }
    let wide = ansi_to_wide_nul(lp_new_item, cfg().codepage);
    let ptr = wide.as_ref().map_or(std::ptr::null(), |v| v.as_ptr());
    InsertMenuW(h_menu, u_position, u_flags, u_id_new_item, ptr)
}

unsafe extern "system" fn hook_append_menu_a(
    h_menu: *mut c_void,
    u_flags: u32,
    u_id_new_item: usize,
    lp_new_item: *const u8,
) -> i32 {
    if (u_flags & MF_NON_STRING_MASK) != 0 || lp_new_item.is_null() {
        return AppendMenuW(h_menu, u_flags, u_id_new_item, lp_new_item as *const u16);
    }
    let wide = ansi_to_wide_nul(lp_new_item, cfg().codepage);
    let ptr = wide.as_ref().map_or(std::ptr::null(), |v| v.as_ptr());
    AppendMenuW(h_menu, u_flags, u_id_new_item, ptr)
}

unsafe extern "system" fn hook_modify_menu_a(
    h_menu: *mut c_void,
    u_position: u32,
    u_flags: u32,
    u_id_new_item: usize,
    lp_new_item: *const u8,
) -> i32 {
    if (u_flags & MF_NON_STRING_MASK) != 0 || lp_new_item.is_null() {
        return ModifyMenuW(
            h_menu,
            u_position,
            u_flags,
            u_id_new_item,
            lp_new_item as *const u16,
        );
    }
    let wide = ansi_to_wide_nul(lp_new_item, cfg().codepage);
    let ptr = wide.as_ref().map_or(std::ptr::null(), |v| v.as_ptr());
    ModifyMenuW(h_menu, u_position, u_flags, u_id_new_item, ptr)
}

unsafe extern "system" fn hook_insert_menu_item_a(
    h_menu: *mut c_void,
    item: u32,
    f_by_position: i32,
    lpmi: *const MenuItemInfoA,
) -> i32 {
    let Some((info_w, _keep_alive)) = menu_item_info_a_to_w(lpmi) else {
        return 0;
    };
    InsertMenuItemW(h_menu, item, f_by_position, &info_w)
}

unsafe extern "system" fn hook_set_menu_item_info_a(
    h_menu: *mut c_void,
    item: u32,
    f_by_position: i32,
    lpmi: *const MenuItemInfoA,
) -> i32 {
    let Some((info_w, _keep_alive)) = menu_item_info_a_to_w(lpmi) else {
        return 0;
    };
    SetMenuItemInfoW(h_menu, item, f_by_position, &info_w)
}

unsafe extern "system" fn hook_get_menu_string_a(
    h_menu: *mut c_void,
    u_id_item: u32,
    lp_string: *mut u8,
    cch_max: i32,
    flags: u32,
) -> i32 {
    let wlen = GetMenuStringW(h_menu, u_id_item, std::ptr::null_mut(), 0, flags);
    if wlen <= 0 {
        if !lp_string.is_null() && cch_max > 0 {
            *lp_string = 0;
        }
        return 0;
    }
    let mut wbuf = vec![0u16; (wlen + 2) as usize];
    let got = GetMenuStringW(h_menu, u_id_item, wbuf.as_mut_ptr(), wbuf.len() as i32, flags);
    if got <= 0 {
        if !lp_string.is_null() && cch_max > 0 {
            *lp_string = 0;
        }
        return 0;
    }
    let cp = cfg().codepage;
    if lp_string.is_null() || cch_max <= 0 {
        let bytes = WideCharToMultiByte(
            cp,
            0,
            wbuf.as_ptr(),
            got,
            std::ptr::null_mut(),
            0,
            std::ptr::null(),
            std::ptr::null_mut(),
        );
        return bytes.max(0);
    }
    let dst = std::slice::from_raw_parts_mut(lp_string, cch_max as usize);
    wide_buf_to_ansi_buf(&wbuf[..(got as usize + 1)], dst, cp);
    let mut out_len = 0usize;
    while out_len < dst.len() && dst[out_len] != 0 {
        out_len += 1;
    }
    out_len as i32
}

// --- GDI Font ANSI -> Wide hooks (fixes Shift-JIS font faces like "ＭＳ 明朝" on non-JP Windows) ---

unsafe extern "system" fn hook_create_font_a(
    c_height: i32,
    c_width: i32,
    c_escapement: i32,
    c_orientation: i32,
    c_weight: i32,
    b_italic: u32,
    b_underline: u32,
    b_strike_out: u32,
    i_char_set: u32,
    i_out_precision: u32,
    i_clip_precision: u32,
    i_quality: u32,
    i_pitch_and_family: u32,
    psz_face_name: *const u8,
) -> *mut c_void {
    let c = cfg();
    let charset = if c.charset >= 0 {
        c.charset as u32
    } else {
        i_char_set
    };
    let wide_face: Option<Vec<u16>> = if !c.face_name.is_empty() {
        let mut w: Vec<u16> = c.face_name.encode_utf16().collect();
        w.push(0);
        Some(w)
    } else if !psz_face_name.is_null() {
        ansi_to_wide_nul(psz_face_name, if c.codepage != 0 { c.codepage } else { CP_ACP })
    } else {
        None
    };
    let face_ptr = wide_face.as_ref().map_or(std::ptr::null(), |v| v.as_ptr());
    CreateFontW(
        c_height,
        c_width,
        c_escapement,
        c_orientation,
        c_weight,
        b_italic,
        b_underline,
        b_strike_out,
        charset,
        i_out_precision,
        i_clip_precision,
        i_quality,
        i_pitch_and_family,
        face_ptr,
    )
}

unsafe extern "system" fn hook_create_font_indirect_a(lplf: *const LogFontA) -> *mut c_void {
    if lplf.is_null() {
        return CreateFontIndirectW(std::ptr::null());
    }
    let c = cfg();
    let src = &*lplf;
    let mut lf_w = LogFontW {
        lf_height: src.lf_height,
        lf_width: src.lf_width,
        lf_escapement: src.lf_escapement,
        lf_orientation: src.lf_orientation,
        lf_weight: src.lf_weight,
        lf_italic: src.lf_italic,
        lf_underline: src.lf_underline,
        lf_strike_out: src.lf_strike_out,
        lf_char_set: if c.charset >= 0 {
            c.charset as u8
        } else {
            src.lf_char_set
        },
        lf_out_precision: src.lf_out_precision,
        lf_clip_precision: src.lf_clip_precision,
        lf_quality: src.lf_quality,
        lf_pitch_and_family: src.lf_pitch_and_family,
        lf_face_name: [0u16; 32],
    };

    if !c.face_name.is_empty() {
        for (i, u) in c.face_name.encode_utf16().take(31).enumerate() {
            lf_w.lf_face_name[i] = u;
        }
    } else if src.lf_face_name[0] != 0 {
        let mut nul_buf = [0u8; 33];
        nul_buf[..32].copy_from_slice(&src.lf_face_name);
        let cp = if c.codepage != 0 { c.codepage } else { CP_ACP };
        if let Some(wide) = ansi_to_wide_nul(nul_buf.as_ptr(), cp) {
            for (i, &u) in wide.iter().take(31).enumerate() {
                lf_w.lf_face_name[i] = u;
            }
        }
    }
    CreateFontIndirectW(&lf_w)
}

// --- Command-line argument injection hooks (e.g. `-fsmethod=cds -dbstyle=gdi` for KiriKiri2) ---

unsafe extern "system" fn hook_get_command_line_a() -> *mut u8 {
    let orig_ptr = GetCommandLineA();
    let extra = cfg().extra_args.trim();
    if extra.is_empty() || orig_ptr.is_null() {
        return orig_ptr;
    }
    let buf = CMDLINE_A.get_or_init(|| {
        let mut len = 0usize;
        while *orig_ptr.add(len) != 0 && len < 32768 {
            len += 1;
        }
        let orig_slice = std::slice::from_raw_parts(orig_ptr, len);
        let mut out = Vec::with_capacity(len + extra.len() + 2);
        out.extend_from_slice(orig_slice);
        let orig_lossy = String::from_utf8_lossy(orig_slice);
        if !orig_lossy.contains(extra) {
            out.push(b' ');
            out.extend_from_slice(extra.as_bytes());
        }
        out.push(0);
        out
    });
    buf.as_ptr() as *mut u8
}

unsafe extern "system" fn hook_get_command_line_w() -> *mut u16 {
    let orig_ptr = GetCommandLineW();
    let extra = cfg().extra_args.trim();
    if extra.is_empty() || orig_ptr.is_null() {
        return orig_ptr;
    }
    let buf = CMDLINE_W.get_or_init(|| {
        let mut len = 0usize;
        while *orig_ptr.add(len) != 0 && len < 32768 {
            len += 1;
        }
        let orig_slice = std::slice::from_raw_parts(orig_ptr, len);
        let orig_str = String::from_utf16_lossy(orig_slice);
        let mut out = Vec::with_capacity(len + extra.len() + 2);
        out.extend_from_slice(orig_slice);
        if !orig_str.contains(extra) {
            out.push(b' ' as u16);
            out.extend(extra.encode_utf16());
        }
        out.push(0);
        out
    });
    buf.as_ptr() as *mut u16
}

pub fn expand_extra_args(raw: &str, exe_dir: &str) -> String {
    if raw.is_empty() || exe_dir.is_empty() {
        return raw.to_string();
    }
    let clean_dir = exe_dir.trim_end_matches(['\\', '/']);
    raw.replace("{exe_dir}", clean_dir)
}

unsafe fn module_dir(hmodule: *mut c_void) -> Option<PathBuf> {
    let mut buf = [0u16; 1024];
    let len = GetModuleFileNameW(hmodule, buf.as_mut_ptr(), buf.len() as u32) as usize;
    if len == 0 || len >= buf.len() {
        return None;
    }
    let s = String::from_utf16_lossy(&buf[..len]);
    PathBuf::from(s).parent().map(|p| p.to_path_buf())
}

/// Initialize configuration, load optional private font, and patch the host executable's IAT.
pub unsafe fn install_all_hooks(self_module: *mut c_void) {
    let base_dir = module_dir(self_module).or_else(|| module_dir(std::ptr::null_mut()));
    let mut loaded_cfg = base_dir
        .as_ref()
        .and_then(|dir| std::fs::read_to_string(dir.join("vn_forge_shim.ini")).ok())
        .map(|text| ShimConfig::parse_ini(&text))
        .unwrap_or_default();
    if !loaded_cfg.extra_args.is_empty() {
        if let Some(dir) = &base_dir {
            loaded_cfg.extra_args = expand_extra_args(&loaded_cfg.extra_args, &dir.to_string_lossy());
        }
    }

    let _ = CONFIG.set(loaded_cfg);
    let c = cfg();

    if !c.private_font.is_empty() {
        if let Some(dir) = &base_dir {
            let font_path = dir.join(&c.private_font);
            if font_path.is_file() {
                let mut wide: Vec<u16> = font_path.to_string_lossy().encode_utf16().collect();
                wide.push(0);
                let _ = AddFontResourceExW(wide.as_ptr(), FR_PRIVATE, std::ptr::null_mut());
            }
        }
    }

    let mut specs: Vec<HookSpec> = Vec::new();
    if c.codepage != 0 && c.hook_locale_queries {
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "GetACP",
            replacement: hook_get_acp as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "GetOEMCP",
            replacement: hook_get_oemcp as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "GetCPInfo",
            replacement: hook_get_cp_info as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "IsDBCSLeadByte",
            replacement: hook_is_dbcs_lead_byte as *const () as usize,
        });
    }
    if c.lcid != 0 && c.hook_locale_queries {
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "GetUserDefaultLCID",
            replacement: hook_get_lcid as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "GetSystemDefaultLCID",
            replacement: hook_get_lcid as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "GetThreadLocale",
            replacement: hook_get_lcid as *const () as usize,
        });
    }
    if c.codepage != 0 && c.hook_multibyte {
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "MultiByteToWideChar",
            replacement: hook_multi_byte_to_wide_char as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "WideCharToMultiByte",
            replacement: hook_wide_char_to_multi_byte as *const () as usize,
        });
    }
    if c.codepage != 0 && c.hook_file_paths {
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "CreateFileA",
            replacement: hook_create_file_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "FindFirstFileA",
            replacement: hook_find_first_file_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "FindNextFileA",
            replacement: hook_find_next_file_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "GetFileAttributesA",
            replacement: hook_get_file_attributes_a as *const () as usize,
        });
    }
    if c.codepage != 0 && c.hook_window_text {
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "SetWindowTextA",
            replacement: hook_set_window_text_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "MessageBoxA",
            replacement: hook_message_box_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "CreateWindowExA",
            replacement: hook_create_window_ex_a as *const () as usize,
        });
    }
    if c.codepage != 0 && c.hook_menus {
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "InsertMenuA",
            replacement: hook_insert_menu_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "AppendMenuA",
            replacement: hook_append_menu_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "ModifyMenuA",
            replacement: hook_modify_menu_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "InsertMenuItemA",
            replacement: hook_insert_menu_item_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "SetMenuItemInfoA",
            replacement: hook_set_menu_item_info_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "GetMenuStringA",
            replacement: hook_get_menu_string_a as *const () as usize,
        });
    }
    if c.hook_fonts && (c.codepage != 0 || c.charset >= 0 || !c.face_name.is_empty()) {
        specs.push(HookSpec {
            dll_lower: "gdi32.dll",
            func_name: "CreateFontA",
            replacement: hook_create_font_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "gdi32.dll",
            func_name: "CreateFontIndirectA",
            replacement: hook_create_font_indirect_a as *const () as usize,
        });
    }
    if c.hook_display {
        crate::display::init(true, c.logical_width, c.logical_height);
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "ChangeDisplaySettingsA",
            replacement: crate::display::hook_change_display_settings_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "ChangeDisplaySettingsW",
            replacement: crate::display::hook_change_display_settings_w as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "SetWindowPos",
            replacement: crate::display::hook_set_window_pos as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "GetClientRect",
            replacement: crate::display::hook_get_client_rect as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "GetDC",
            replacement: crate::display::hook_get_dc as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "GetDCEx",
            replacement: crate::display::hook_get_dc_ex as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "ReleaseDC",
            replacement: crate::display::hook_release_dc as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "BeginPaint",
            replacement: crate::display::hook_begin_paint as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "EndPaint",
            replacement: crate::display::hook_end_paint as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "ScreenToClient",
            replacement: crate::display::hook_screen_to_client as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "user32.dll",
            func_name: "ClientToScreen",
            replacement: crate::display::hook_client_to_screen as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "gdi32.dll",
            func_name: "BitBlt",
            replacement: crate::display::hook_bit_blt as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "gdi32.dll",
            func_name: "StretchBlt",
            replacement: crate::display::hook_stretch_blt as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "gdi32.dll",
            func_name: "StretchDIBits",
            replacement: crate::display::hook_stretch_di_bits as *const () as usize,
        });
    }
    if !c.extra_args.is_empty() {
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "GetCommandLineA",
            replacement: hook_get_command_line_a as *const () as usize,
        });
        specs.push(HookSpec {
            dll_lower: "kernel32.dll",
            func_name: "GetCommandLineW",
            replacement: hook_get_command_line_w as *const () as usize,
        });
    }

    let main_exe = GetModuleHandleW(std::ptr::null());
    if !main_exe.is_null() {
        let _ = patch_module_iat(main_exe as *mut u8, &specs);
    }
    for mod_name in &c.hook_modules {
        let mut wide: Vec<u16> = mod_name.encode_utf16().collect();
        wide.push(0);
        let hmod = GetModuleHandleW(wide.as_ptr());
        if !hmod.is_null() {
            let _ = patch_module_iat(hmod as *mut u8, &specs);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn expands_exe_dir_placeholder_in_extra_args() {
        assert_eq!(
            expand_extra_args(
                r#"-startup="{exe_dir}\vn_forge_boot.tjs""#,
                r"D:\Games\My VN\"
            ),
            r#"-startup="D:\Games\My VN\vn_forge_boot.tjs""#
        );
        assert_eq!(
            expand_extra_args("-fsmethod=cds -dbstyle=gdi", r"D:\Games\My VN"),
            "-fsmethod=cds -dbstyle=gdi"
        );
    }
}
