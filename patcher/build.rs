fn main() {
    #[cfg(target_os = "windows")]
    {
        let mut res = winres::WindowsResource::new();
        let icon_path = "assets/icon.ico";
        if std::path::Path::new(icon_path).exists() {
            res.set_icon(icon_path);
        }
        res.set("ProductName", "vn-forge Patcher");
        res.set("FileDescription", "Standalone Visual Novel Localization Patcher");
        res.set("InternalName", "vn-forge-patcher");
        res.set("OriginalFilename", "vn-forge-patcher.exe");
        res.set("FileVersion", "0.1.0.0");
        res.set("ProductVersion", "0.1.0.0");
        let _ = res.compile();
    }
}
