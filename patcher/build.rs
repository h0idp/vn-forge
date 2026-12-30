fn main() {
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_TITLE");
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_DESCRIPTION");
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_FILENAME");
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_VERSION");
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_ICON");

    #[cfg(target_os = "windows")]
    {
        let title = std::env::var("VN_FORGE_PATCH_TITLE")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| "vn-forge Patcher".to_string());
        let description = std::env::var("VN_FORGE_PATCH_DESCRIPTION")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| format!("{title} — Standalone Visual Novel Patcher"));
        let filename = std::env::var("VN_FORGE_PATCH_FILENAME")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| "vn-forge-patcher.exe".to_string());
        let version = std::env::var("VN_FORGE_PATCH_VERSION")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| "0.1.0.0".to_string());
        let icon_path = std::env::var("VN_FORGE_PATCH_ICON")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| "assets/icon.ico".to_string());

        let mut res = winres::WindowsResource::new();
        if std::path::Path::new(&icon_path).is_file() {
            println!("cargo:rerun-if-changed={icon_path}");
            res.set_icon(&icon_path);
        }
        let internal_name = filename.trim_end_matches(".exe");
        res.set("ProductName", &title);
        res.set("FileDescription", &description);
        res.set("InternalName", internal_name);
        res.set("OriginalFilename", &filename);
        res.set("FileVersion", &version);
        res.set("ProductVersion", &version);
        if let Err(err) = res.compile() {
            println!("cargo:warning=winres resource compilation skipped: {err}");
        }
    }
}
