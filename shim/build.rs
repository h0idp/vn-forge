use std::env;
use std::fs;
use std::path::PathBuf;

const VERSION_EXPORTS: &[&str] = &[
    "GetFileVersionInfoA",
    "GetFileVersionInfoByHandle",
    "GetFileVersionInfoExA",
    "GetFileVersionInfoExW",
    "GetFileVersionInfoSizeA",
    "GetFileVersionInfoSizeExA",
    "GetFileVersionInfoSizeExW",
    "GetFileVersionInfoSizeW",
    "GetFileVersionInfoW",
    "VerFindFileA",
    "VerFindFileW",
    "VerInstallFileA",
    "VerInstallFileW",
    "VerLanguageNameA",
    "VerLanguageNameW",
    "VerQueryValueA",
    "VerQueryValueW",
];

fn main() {
    println!("cargo:rerun-if-env-changed=VN_FORGE_SHIM_PRODUCT");
    println!("cargo:rerun-if-env-changed=VN_FORGE_SHIM_VERSION");
    println!("cargo:rerun-if-changed=build.rs");

    let target_os = env::var("CARGO_CFG_TARGET_OS").unwrap_or_default();
    if target_os != "windows" {
        return;
    }

    let out_dir = PathBuf::from(env::var("OUT_DIR").expect("OUT_DIR missing"));
    let def_path = out_dir.join("version_proxy.def");

    let mut def_lines = vec!["EXPORTS".to_string()];
    for (idx, name) in VERSION_EXPORTS.iter().enumerate() {
        let ordinal = idx + 1;
        def_lines.push(format!("    {name} @{ordinal}"));
    }
    fs::write(&def_path, def_lines.join("\r\n") + "\r\n").expect("failed to write .def");
    println!("cargo:rustc-cdylib-link-arg=/DEF:{}", def_path.display());

    let product = env::var("VN_FORGE_SHIM_PRODUCT")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .unwrap_or_else(|| "vn-forge Locale Compatibility Shim".to_string());
    let version = env::var("VN_FORGE_SHIM_VERSION")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .unwrap_or_else(|| "0.1.0.0".to_string());

    let mut res = winres::WindowsResource::new();
    res.set("ProductName", &product);
    res.set(
        "FileDescription",
        "Zero-Locale-Emulator compatibility & font shim for vn-forge",
    );
    res.set("InternalName", "version");
    res.set("OriginalFilename", "version.dll");
    res.set("FileVersion", &version);
    res.set("ProductVersion", &version);
    if let Err(err) = res.compile() {
        println!("cargo:warning=winres resource compilation skipped: {err}");
    }
}
