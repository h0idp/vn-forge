//! Win32 locale, codepage, ANSI->Wide path/window, and GDI font hooks.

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

static CONFIG: OnceLock<ShimConfig> = OnceLock::new();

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

#[link(name = "kernel32")]
extern "system" {
    fn GetModuleHandleW(lpModuleName: *const u16) -> *mut c_void;
    fn GetModuleFileNameW(hModule: *mut c_void, lpFilename: *mut u16, nSize: u32) -> u32;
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
    fn FindFirstFileW(lp_file_name: *const u16, lp_find_file_data: *mut Win32FindDataW) -> *mut c_void;
    fn GetFileAttributesW(lp_file_name: *const u16) -> u32;
}

#[link(name = "gdi32")]
extern "system" {
    fn CreateFontA(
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
    ) -> *mut c_void;
    fn CreateFontIndirectA(lplf: *const LogFontA) -> *mut c_void;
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
        let out = &mut *lp_find_file_data;
        out.file_attributes = data_w.file_attributes;
        out.creation_time = data_w.creation_time;
        out.last_access_time = data_w.last_access_time;
        out.last_write_time = data_w.last_write_time;
        out.file_size_high = data_w.file_size_high;
        out.file_size_low = data_w.file_size_low;
        out.reserved0 = data_w.reserved0;
        out.reserved1 = data_w.reserved1;
        wide_buf_to_ansi_buf(&data_w.file_name, &mut out.file_name, cfg().codepage);
        wide_buf_to_ansi_buf(
            &data_w.alternate_file_name,
            &mut out.alternate_file_name,
            cfg().codepage,
        );
    }
    handle
}

unsafe extern "system" fn hook_get_file_attributes_a(lp_file_name: *const u8) -> u32 {
    let Some(wide) = ansi_to_wide_nul(lp_file_name, cfg().codepage) else {
        return INVALID_FILE_ATTRIBUTES;
    };
    GetFileAttributesW(wide.as_ptr())
}

// --- Window text ANSI -> Wide hooks ---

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
    CreateWindowExW(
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
    )
}

// --- GDI Font hooks ---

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
    let mut face_buf = [0u8; 32];
    let face_ptr = if !c.face_name.is_empty() {
        let bytes = c.face_name.as_bytes();
        let n = bytes.len().min(31);
        face_buf[..n].copy_from_slice(&bytes[..n]);
        face_buf.as_ptr()
    } else {
        psz_face_name
    };
    CreateFontA(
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
        return CreateFontIndirectA(lplf);
    }
    let c = cfg();
    let mut lf = *lplf;
    if c.charset >= 0 {
        lf.lf_char_set = c.charset as u8;
    }
    if !c.face_name.is_empty() {
        lf.lf_face_name.fill(0);
        let bytes = c.face_name.as_bytes();
        let n = bytes.len().min(31);
        lf.lf_face_name[..n].copy_from_slice(&bytes[..n]);
    }
    CreateFontIndirectA(&lf)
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
    let loaded_cfg = base_dir
        .as_ref()
        .and_then(|dir| std::fs::read_to_string(dir.join("vn_forge_shim.ini")).ok())
        .map(|text| ShimConfig::parse_ini(&text))
        .unwrap_or_default();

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
    if c.hook_fonts && (c.charset >= 0 || !c.face_name.is_empty()) {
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
