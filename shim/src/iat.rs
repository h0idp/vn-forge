//! Clean-room in-memory PE32/PE32+ Import Address Table (IAT) patcher.
//!
//! Uses only `VirtualProtect(PAGE_READWRITE)` temporarily per slot (never RWX),
//! works identically on x86 (32-bit) and x64 (64-bit), and never touches OS system DLLs.

#![cfg(target_os = "windows")]

use std::ffi::c_void;

const PAGE_READWRITE: u32 = 0x04;
const IMAGE_DOS_SIGNATURE: u16 = 0x5A4D;
const IMAGE_NT_SIGNATURE: u32 = 0x0000_4550;

#[link(name = "kernel32")]
extern "system" {
    fn VirtualProtect(
        lpAddress: *mut c_void,
        dwSize: usize,
        flNewProtect: u32,
        lpflOldProtect: *mut u32,
    ) -> i32;
}

#[repr(C)]
struct ImageImportDescriptor {
    original_first_thunk: u32,
    time_date_stamp: u32,
    forwarder_chain: u32,
    name: u32,
    first_thunk: u32,
}

unsafe fn read_cstr_ascii(ptr: *const u8) -> String {
    if ptr.is_null() {
        return String::new();
    }
    let mut len = 0usize;
    while len < 260 && *ptr.add(len) != 0 {
        len += 1;
    }
    let slice = std::slice::from_raw_parts(ptr, len);
    String::from_utf8_lossy(slice).into_owned()
}

pub struct HookSpec {
    pub dll_lower: &'static str,
    pub func_name: &'static str,
    pub replacement: usize,
}

/// Patch matching IAT entries in a loaded PE module (`module_base`), returning the count patched.
pub unsafe fn patch_module_iat(module_base: *mut u8, specs: &[HookSpec]) -> usize {
    if module_base.is_null() || specs.is_empty() {
        return 0;
    }
    let dos_magic = *(module_base as *const u16);
    if dos_magic != IMAGE_DOS_SIGNATURE {
        return 0;
    }
    let e_lfanew = *(module_base.add(0x3C) as *const i32);
    if e_lfanew <= 0 || e_lfanew > 0x10_0000 {
        return 0;
    }
    let nt_headers = module_base.add(e_lfanew as usize);
    let pe_sig = *(nt_headers as *const u32);
    if pe_sig != IMAGE_NT_SIGNATURE {
        return 0;
    }

    let opt_header = nt_headers.add(24);
    let opt_magic = *(opt_header as *const u16);
    // DataDirectory[1] = Import Directory
    let dd_offset: usize = match opt_magic {
        0x10B => 96,  // PE32 (x86)
        0x20B => 112, // PE32+ (x64)
        _ => return 0,
    };

    let import_rva = *(opt_header.add(dd_offset + 8) as *const u32);
    let import_size = *(opt_header.add(dd_offset + 12) as *const u32);
    if import_rva == 0 || import_size == 0 {
        return 0;
    }

    let mut desc = module_base.add(import_rva as usize) as *const ImageImportDescriptor;
    let mut patched = 0usize;

    loop {
        if (*desc).name == 0 && (*desc).first_thunk == 0 {
            break;
        }
        let dll_name = read_cstr_ascii(module_base.add((*desc).name as usize)).to_ascii_lowercase();
        let orig_rva = if (*desc).original_first_thunk != 0 {
            (*desc).original_first_thunk
        } else {
            (*desc).first_thunk
        };

        let matching_any = specs.iter().any(|s| s.dll_lower == dll_name);
        if matching_any && orig_rva != 0 && (*desc).first_thunk != 0 {
            let mut orig_thunk = module_base.add(orig_rva as usize) as *const usize;
            let mut iat_thunk = module_base.add((*desc).first_thunk as usize) as *mut usize;
            let ordinal_flag: usize = 1usize << (usize::BITS - 1);

            while *orig_thunk != 0 && *iat_thunk != 0 {
                let val = *orig_thunk;
                if (val & ordinal_flag) == 0 {
                    // IMAGE_IMPORT_BY_NAME: u16 Hint + ASCII Name
                    let name_ptr = module_base.add(val + 2);
                    let fn_name = read_cstr_ascii(name_ptr);
                    if let Some(spec) = specs
                        .iter()
                        .find(|s| s.dll_lower == dll_name && s.func_name == fn_name)
                    {
                        let mut old_prot: u32 = 0;
                        if VirtualProtect(
                            iat_thunk as *mut c_void,
                            std::mem::size_of::<usize>(),
                            PAGE_READWRITE,
                            &mut old_prot,
                        ) != 0
                        {
                            *iat_thunk = spec.replacement;
                            let mut ignored: u32 = 0;
                            let _ = VirtualProtect(
                                iat_thunk as *mut c_void,
                                std::mem::size_of::<usize>(),
                                old_prot,
                                &mut ignored,
                            );
                            patched += 1;
                        }
                    }
                }
                orig_thunk = orig_thunk.add(1);
                iat_thunk = iat_thunk.add(1);
            }
        }
        desc = desc.add(1);
    }

    patched
}
