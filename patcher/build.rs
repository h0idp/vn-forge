use std::env;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use flate2::write::ZlibEncoder;
use flate2::Compression;

fn collect_files(root: &Path, cur: &Path, out: &mut Vec<String>) {
    let Ok(entries) = fs::read_dir(cur) else {
        return;
    };
    let mut sorted: Vec<_> = entries.flatten().collect();
    sorted.sort_by_key(|e| e.file_name());
    for entry in sorted {
        let p = entry.path();
        if p.is_dir() {
            collect_files(root, &p, out);
        } else if p.is_file() {
            if let Ok(rel) = p.strip_prefix(root) {
                let norm = rel.to_string_lossy().replace('\\', "/");
                out.push(norm);
            }
        }
    }
}

fn rust_raw_str(s: &str) -> String {
    format!("r#\"{s}\"#")
}

fn main() {
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_TITLE");
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_DESCRIPTION");
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_FILENAME");
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_VERSION");
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_ICON");
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_ICON_RGBA");
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_ICON_W");
    println!("cargo:rerun-if-env-changed=VN_FORGE_PATCH_ICON_H");
    println!("cargo:rerun-if-env-changed=VN_FORGE_EMBED_PAYLOAD_DIR");

    let out_dir = PathBuf::from(env::var("OUT_DIR").expect("OUT_DIR missing"));

    // 1. Generate self-contained embedded payload module (if VN_FORGE_EMBED_PAYLOAD_DIR is set)
    let embed_dir_opt = env::var("VN_FORGE_EMBED_PAYLOAD_DIR")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from);

    let mut payload_rs = String::new();
    if let Some(embed_dir) = embed_dir_opt.filter(|d| d.join("patch_manifest.json").is_file()) {
        let manifest_path = embed_dir.join("patch_manifest.json");
        println!("cargo:rerun-if-changed={}", manifest_path.display());

        let mut rel_files = Vec::new();
        collect_files(&embed_dir, &embed_dir, &mut rel_files);
        rel_files.retain(|r| r != "patch_manifest.json");

        payload_rs.push_str("#[allow(dead_code)]\npub const HAS_EMBEDDED_PAYLOAD: bool = true;\n");
        payload_rs.push_str(&format!(
            "pub const EMBEDDED_MANIFEST: Option<&'static [u8]> = Some(include_bytes!({}));\n",
            rust_raw_str(&manifest_path.to_string_lossy())
        ));
        let z_dir = out_dir.join("embedded_z");
        if z_dir.exists() {
            let _ = fs::remove_dir_all(&z_dir);
        }
        fs::create_dir_all(&z_dir).expect("failed to create embedded_z dir");

        payload_rs.push_str("pub fn get_embedded_file(rel: &str) -> Option<(&'static [u8], bool)> {\n");
        payload_rs.push_str("    let norm = rel.replace('\\\\', \"/\");\n");
        payload_rs.push_str("    match norm.as_str() {\n");
        for (idx, rel) in rel_files.iter().enumerate() {
            let abs = embed_dir.join(rel);
            println!("cargo:rerun-if-changed={}", abs.display());
            let raw = fs::read(&abs).expect("failed reading payload file to embed");
            let mut enc = ZlibEncoder::new(Vec::new(), Compression::default());
            enc.write_all(&raw).expect("failed compressing payload file");
            let compressed = enc.finish().expect("failed finalizing zlib stream");
            if compressed.len() < raw.len() {
                let z_path = z_dir.join(format!("blob_{idx:04}.z"));
                fs::write(&z_path, &compressed).expect("failed writing compressed payload blob");
                payload_rs.push_str(&format!(
                    "        {} => Some((include_bytes!({}), true)),\n",
                    rust_raw_str(rel),
                    rust_raw_str(&z_path.to_string_lossy())
                ));
            } else {
                payload_rs.push_str(&format!(
                    "        {} => Some((include_bytes!({}), false)),\n",
                    rust_raw_str(rel),
                    rust_raw_str(&abs.to_string_lossy())
                ));
            }
        }
        payload_rs.push_str("        _ => None,\n    }\n}\n");
    } else {
        payload_rs.push_str("#[allow(dead_code)]\npub const HAS_EMBEDDED_PAYLOAD: bool = false;\n");
        payload_rs.push_str("pub const EMBEDDED_MANIFEST: Option<&'static [u8]> = None;\n");
        payload_rs.push_str("pub fn get_embedded_file(_rel: &str) -> Option<(&'static [u8], bool)> { None }\n");
    }
    fs::write(out_dir.join("embedded_payload.rs"), payload_rs)
        .expect("failed to write embedded_payload.rs");

    // 2. Generate embedded RGBA icon module (for window titlebar + header squircle badge)
    let rgba_path = env::var("VN_FORGE_PATCH_ICON_RGBA")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from);
    let icon_w: u32 = env::var("VN_FORGE_PATCH_ICON_W")
        .ok()
        .and_then(|s| s.parse().ok())
        .unwrap_or(0);
    let icon_h: u32 = env::var("VN_FORGE_PATCH_ICON_H")
        .ok()
        .and_then(|s| s.parse().ok())
        .unwrap_or(0);

    let icon_rs = if let Some(p) = rgba_path.filter(|p| p.is_file() && icon_w > 0 && icon_h > 0) {
        println!("cargo:rerun-if-changed={}", p.display());
        format!(
            "pub const EMBEDDED_ICON_RGBA: Option<(&'static [u8], u32, u32)> = Some((include_bytes!({}), {icon_w}, {icon_h}));\n",
            rust_raw_str(&p.to_string_lossy())
        )
    } else {
        "pub const EMBEDDED_ICON_RGBA: Option<(&'static [u8], u32, u32)> = None;\n".to_string()
    };
    fs::write(out_dir.join("embedded_icon.rs"), icon_rs).expect("failed to write embedded_icon.rs");

    // 3. Embed Windows PE .rsrc icon and VERSIONINFO metadata
    #[cfg(target_os = "windows")]
    {
        let title = env::var("VN_FORGE_PATCH_TITLE")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| "vn-forge Patcher".to_string());
        let description = env::var("VN_FORGE_PATCH_DESCRIPTION")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| format!("{title} — Standalone Visual Novel Patcher"));
        let filename = env::var("VN_FORGE_PATCH_FILENAME")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| "vn-forge-patcher.exe".to_string());
        let version = env::var("VN_FORGE_PATCH_VERSION")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| "1.0.0.0".to_string());
        let icon_path = env::var("VN_FORGE_PATCH_ICON")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| "assets/icon.ico".to_string());

        let mut res = winres::WindowsResource::new();
        if Path::new(&icon_path).is_file() {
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
