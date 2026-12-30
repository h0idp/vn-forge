//! Lazy-loading Win32 `version.dll` proxy forwarding all 17 system exports.
//!
//! Loads the real `version.dll` from `GetSystemDirectoryW` on first call (never inside `DllMain`)
//! so loader-lock deadlocks are impossible and Windows can reside on any drive letter.

#![cfg(target_os = "windows")]

use std::ffi::c_void;
use std::sync::OnceLock;

type HModule = *mut c_void;
type FarProc = *const c_void;

#[link(name = "kernel32")]
extern "system" {
    fn GetSystemDirectoryW(lpBuffer: *mut u16, uSize: u32) -> u32;
    fn LoadLibraryW(lpLibFileName: *const u16) -> HModule;
    fn GetProcAddress(hModule: HModule, lpProcName: *const u8) -> FarProc;
}

struct RealVersionDll(usize);

static REAL_VERSION: OnceLock<RealVersionDll> = OnceLock::new();

fn real_module() -> HModule {
    let holder = REAL_VERSION.get_or_init(|| unsafe {
        let mut buf = [0u16; 520];
        let len = GetSystemDirectoryW(buf.as_mut_ptr(), (buf.len() - 16) as u32) as usize;
        if len == 0 || len >= buf.len() - 16 {
            return RealVersionDll(0);
        }
        let suffix: Vec<u16> = "\\version.dll\0".encode_utf16().collect();
        buf[len..len + suffix.len()].copy_from_slice(&suffix);
        let h = LoadLibraryW(buf.as_ptr());
        RealVersionDll(h as usize)
    });
    holder.0 as HModule
}

unsafe fn resolve(name_nul: &[u8]) -> FarProc {
    let h = real_module();
    if h.is_null() {
        return std::ptr::null();
    }
    GetProcAddress(h, name_nul.as_ptr())
}

#[no_mangle]
pub unsafe extern "system" fn GetFileVersionInfoA(
    a: *const u8,
    b: u32,
    c: u32,
    d: *mut c_void,
) -> i32 {
    let p = resolve(b"GetFileVersionInfoA\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(*const u8, u32, u32, *mut c_void) -> i32 =
        std::mem::transmute(p);
    f(a, b, c, d)
}

#[no_mangle]
pub unsafe extern "system" fn GetFileVersionInfoByHandle(
    a: u32,
    b: *mut c_void,
    c: *mut *mut c_void,
    d: *mut u32,
) -> i32 {
    let p = resolve(b"GetFileVersionInfoByHandle\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(u32, *mut c_void, *mut *mut c_void, *mut u32) -> i32 =
        std::mem::transmute(p);
    f(a, b, c, d)
}

#[no_mangle]
pub unsafe extern "system" fn GetFileVersionInfoExA(
    a: u32,
    b: *const u8,
    c: u32,
    d: u32,
    e: *mut c_void,
) -> i32 {
    let p = resolve(b"GetFileVersionInfoExA\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(u32, *const u8, u32, u32, *mut c_void) -> i32 =
        std::mem::transmute(p);
    f(a, b, c, d, e)
}

#[no_mangle]
pub unsafe extern "system" fn GetFileVersionInfoExW(
    a: u32,
    b: *const u16,
    c: u32,
    d: u32,
    e: *mut c_void,
) -> i32 {
    let p = resolve(b"GetFileVersionInfoExW\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(u32, *const u16, u32, u32, *mut c_void) -> i32 =
        std::mem::transmute(p);
    f(a, b, c, d, e)
}

#[no_mangle]
pub unsafe extern "system" fn GetFileVersionInfoSizeA(a: *const u8, b: *mut u32) -> u32 {
    let p = resolve(b"GetFileVersionInfoSizeA\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(*const u8, *mut u32) -> u32 = std::mem::transmute(p);
    f(a, b)
}

#[no_mangle]
pub unsafe extern "system" fn GetFileVersionInfoSizeExA(
    a: u32,
    b: *const u8,
    c: *mut u32,
) -> u32 {
    let p = resolve(b"GetFileVersionInfoSizeExA\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(u32, *const u8, *mut u32) -> u32 = std::mem::transmute(p);
    f(a, b, c)
}

#[no_mangle]
pub unsafe extern "system" fn GetFileVersionInfoSizeExW(
    a: u32,
    b: *const u16,
    c: *mut u32,
) -> u32 {
    let p = resolve(b"GetFileVersionInfoSizeExW\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(u32, *const u16, *mut u32) -> u32 = std::mem::transmute(p);
    f(a, b, c)
}

#[no_mangle]
pub unsafe extern "system" fn GetFileVersionInfoSizeW(a: *const u16, b: *mut u32) -> u32 {
    let p = resolve(b"GetFileVersionInfoSizeW\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(*const u16, *mut u32) -> u32 = std::mem::transmute(p);
    f(a, b)
}

#[no_mangle]
pub unsafe extern "system" fn GetFileVersionInfoW(
    a: *const u16,
    b: u32,
    c: u32,
    d: *mut c_void,
) -> i32 {
    let p = resolve(b"GetFileVersionInfoW\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(*const u16, u32, u32, *mut c_void) -> i32 =
        std::mem::transmute(p);
    f(a, b, c, d)
}

#[no_mangle]
pub unsafe extern "system" fn VerFindFileA(
    a: u32,
    b: *const u8,
    c: *const u8,
    d: *const u8,
    e: *mut u8,
    f_: *mut u32,
    g: *mut u8,
    h: *mut u32,
) -> u32 {
    let p = resolve(b"VerFindFileA\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(
        u32,
        *const u8,
        *const u8,
        *const u8,
        *mut u8,
        *mut u32,
        *mut u8,
        *mut u32,
    ) -> u32 = std::mem::transmute(p);
    f(a, b, c, d, e, f_, g, h)
}

#[no_mangle]
pub unsafe extern "system" fn VerFindFileW(
    a: u32,
    b: *const u16,
    c: *const u16,
    d: *const u16,
    e: *mut u16,
    f_: *mut u32,
    g: *mut u16,
    h: *mut u32,
) -> u32 {
    let p = resolve(b"VerFindFileW\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(
        u32,
        *const u16,
        *const u16,
        *const u16,
        *mut u16,
        *mut u32,
        *mut u16,
        *mut u32,
    ) -> u32 = std::mem::transmute(p);
    f(a, b, c, d, e, f_, g, h)
}

#[no_mangle]
pub unsafe extern "system" fn VerInstallFileA(
    a: u32,
    b: *const u8,
    c: *const u8,
    d: *const u8,
    e: *const u8,
    f_: *const u8,
    g: *mut u8,
    h: *mut u32,
) -> u32 {
    let p = resolve(b"VerInstallFileA\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(
        u32,
        *const u8,
        *const u8,
        *const u8,
        *const u8,
        *const u8,
        *mut u8,
        *mut u32,
    ) -> u32 = std::mem::transmute(p);
    f(a, b, c, d, e, f_, g, h)
}

#[no_mangle]
pub unsafe extern "system" fn VerInstallFileW(
    a: u32,
    b: *const u16,
    c: *const u16,
    d: *const u16,
    e: *const u16,
    f_: *const u16,
    g: *mut u16,
    h: *mut u32,
) -> u32 {
    let p = resolve(b"VerInstallFileW\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(
        u32,
        *const u16,
        *const u16,
        *const u16,
        *const u16,
        *const u16,
        *mut u16,
        *mut u32,
    ) -> u32 = std::mem::transmute(p);
    f(a, b, c, d, e, f_, g, h)
}

#[no_mangle]
pub unsafe extern "system" fn VerLanguageNameA(a: u32, b: *mut u8, c: u32) -> u32 {
    let p = resolve(b"VerLanguageNameA\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(u32, *mut u8, u32) -> u32 = std::mem::transmute(p);
    f(a, b, c)
}

#[no_mangle]
pub unsafe extern "system" fn VerLanguageNameW(a: u32, b: *mut u16, c: u32) -> u32 {
    let p = resolve(b"VerLanguageNameW\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(u32, *mut u16, u32) -> u32 = std::mem::transmute(p);
    f(a, b, c)
}

#[no_mangle]
pub unsafe extern "system" fn VerQueryValueA(
    a: *const c_void,
    b: *const u8,
    c: *mut *mut c_void,
    d: *mut u32,
) -> i32 {
    let p = resolve(b"VerQueryValueA\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(*const c_void, *const u8, *mut *mut c_void, *mut u32) -> i32 =
        std::mem::transmute(p);
    f(a, b, c, d)
}

#[no_mangle]
pub unsafe extern "system" fn VerQueryValueW(
    a: *const c_void,
    b: *const u16,
    c: *mut *mut c_void,
    d: *mut u32,
) -> i32 {
    let p = resolve(b"VerQueryValueW\0");
    if p.is_null() {
        return 0;
    }
    let f: unsafe extern "system" fn(*const c_void, *const u16, *mut *mut c_void, *mut u32) -> i32 =
        std::mem::transmute(p);
    f(a, b, c, d)
}
