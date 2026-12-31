//! `vn-forge` Clean-Room Zero-Locale-Emulator Proxy DLL (`version.dll`).

pub mod config;

#[cfg(target_os = "windows")]
mod display;
#[cfg(target_os = "windows")]
mod hooks;
#[cfg(target_os = "windows")]
mod iat;
#[cfg(target_os = "windows")]
mod proxy_version;

#[cfg(target_os = "windows")]
mod dllmain {
    use std::ffi::c_void;

    const DLL_PROCESS_ATTACH: u32 = 1;
    const DLL_PROCESS_DETACH: u32 = 0;

    #[link(name = "kernel32")]
    extern "system" {
        fn DisableThreadLibraryCalls(hLibModule: *mut c_void) -> i32;
    }

    #[no_mangle]
    unsafe extern "system" fn DllMain(
        hinst_dll: *mut c_void,
        fdw_reason: u32,
        _lpv_reserved: *mut c_void,
    ) -> i32 {
        if fdw_reason == DLL_PROCESS_ATTACH {
            let _ = DisableThreadLibraryCalls(hinst_dll);
            crate::hooks::install_all_hooks(hinst_dll);
        } else if fdw_reason == DLL_PROCESS_DETACH {
            crate::display::cleanup();
        }
        1
    }
}
