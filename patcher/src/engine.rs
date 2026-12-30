use flate2::read::ZlibDecoder;
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::mpsc::Sender;

pub mod embedded {
    include!(concat!(env!("OUT_DIR"), "/embedded_payload.rs"));
}

pub mod embedded_icon {
    include!(concat!(env!("OUT_DIR"), "/embedded_icon.rs"));
}

#[derive(Clone, Debug, Deserialize)]
pub struct ModifiedFileEntry {
    pub path: String,
    #[allow(dead_code)]
    pub original_sha256: String,
    pub patched_sha256: String,
    pub strategy: String,
    pub payload_file: String,
    #[serde(default)]
    pub lang: Option<String>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct AddedFileEntry {
    pub path: String,
    pub sha256: String,
    pub payload_file: String,
    #[serde(default)]
    pub lang: Option<String>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct PatchManifest {
    #[allow(dead_code)]
    pub schema_version: String,
    pub project_id: String,
    #[serde(default)]
    pub title: Option<String>,
    pub target_lang: String,
    #[serde(default)]
    pub languages: Vec<String>,
    #[serde(default)]
    pub game_exe: Option<String>,
    #[serde(default)]
    pub includes_locale_shim: bool,
    #[serde(default)]
    pub source_integrity: BTreeMap<String, String>,
    #[serde(default)]
    pub modified_files: Vec<ModifiedFileEntry>,
    #[serde(default)]
    pub added_files: Vec<AddedFileEntry>,
}

impl PatchManifest {
    pub fn display_title(&self) -> &str {
        self.title.as_deref().unwrap_or(&self.project_id)
    }

    pub fn available_languages(&self) -> Vec<String> {
        if !self.languages.is_empty() {
            return self.languages.clone();
        }
        vec![self.target_lang.clone()]
    }

    pub fn is_multilingual(&self) -> bool {
        self.available_languages().len() > 1
    }

    pub fn monogram(&self) -> String {
        let words: Vec<&str> = self
            .display_title()
            .split(|c: char| !c.is_alphanumeric())
            .filter(|w| !w.is_empty())
            .collect();
        match words.as_slice() {
            [] => "VN".to_string(),
            [single] => single.chars().take(2).collect::<String>().to_uppercase(),
            [first, second, ..] => {
                let a = first.chars().next().unwrap_or('V');
                let b = second.chars().next().unwrap_or('N');
                format!("{a}{b}").to_uppercase()
            }
        }
    }
}

#[derive(Clone, Debug)]
pub enum PayloadSource {
    Embedded,
    Directory(PathBuf),
}

impl PayloadSource {
    pub fn is_embedded(&self) -> bool {
        matches!(self, PayloadSource::Embedded)
    }

    pub fn read_bytes(&self, rel: &str) -> Result<Vec<u8>, String> {
        match self {
            PayloadSource::Embedded => {
                let (slice, is_compressed) = embedded::get_embedded_file(rel)
                    .ok_or_else(|| format!("Missing embedded payload entry: {rel}"))?;
                if is_compressed {
                    let mut decoder = ZlibDecoder::new(slice);
                    let mut out = Vec::new();
                    decoder
                        .read_to_end(&mut out)
                        .map_err(|e| format!("Failed decompressing embedded entry '{rel}': {e}"))?;
                    Ok(out)
                } else {
                    Ok(slice.to_vec())
                }
            }
            PayloadSource::Directory(dir) => {
                let path = dir.join(rel);
                fs::read(&path).map_err(|e| format!("Cannot read payload file {}: {e}", path.display()))
            }
        }
    }
}

#[derive(Clone, Debug)]
pub enum ProgressEvent {
    Step { progress: f32, message: String },
    Log(String),
    Finished(Result<(), String>),
}

pub fn sha256_file(path: &Path) -> Result<String, String> {
    let mut file = File::open(path).map_err(|e| format!("Cannot open {}: {e}", path.display()))?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 1024 * 64];
    loop {
        let n = file
            .read(&mut buf)
            .map_err(|e| format!("Read error on {}: {e}", path.display()))?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Ok(format!("{:x}", hasher.finalize()))
}

pub fn load_embedded_manifest() -> Option<Result<PatchManifest, String>> {
    embedded::EMBEDDED_MANIFEST.map(|raw| {
        serde_json::from_slice(raw).map_err(|e| format!("Invalid embedded patch_manifest.json: {e}"))
    })
}

pub fn load_manifest_from_dir(payload_dir: &Path) -> Result<PatchManifest, String> {
    let manifest_path = payload_dir.join("patch_manifest.json");
    let raw = fs::read_to_string(&manifest_path)
        .map_err(|e| format!("Cannot read {}: {e}", manifest_path.display()))?;
    serde_json::from_str(&raw).map_err(|e| format!("Invalid patch_manifest.json: {e}"))
}

pub fn locate_default_payload_dir() -> Option<PathBuf> {
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let candidate = dir.join("payload");
            if candidate.join("patch_manifest.json").is_file() {
                return Some(candidate);
            }
        }
    }
    let cwd_candidate = PathBuf::from("payload");
    if cwd_candidate.join("patch_manifest.json").is_file() {
        return Some(cwd_candidate);
    }
    None
}

pub fn resolve_initial_payload() -> (Option<PayloadSource>, Option<PatchManifest>, Option<String>) {
    if let Some(res) = load_embedded_manifest() {
        return match res {
            Ok(m) => (Some(PayloadSource::Embedded), Some(m), None),
            Err(e) => (None, None, Some(e)),
        };
    }
    if let Some(dir) = locate_default_payload_dir() {
        return match load_manifest_from_dir(&dir) {
            Ok(m) => (Some(PayloadSource::Directory(dir)), Some(m), None),
            Err(e) => (None, None, Some(e)),
        };
    }
    (None, None, None)
}

pub fn quick_check_source(source_dir: &Path, manifest: &PatchManifest) -> bool {
    if !source_dir.is_dir() {
        return false;
    }
    if !manifest.source_integrity.is_empty() {
        return manifest
            .source_integrity
            .keys()
            .all(|rel| source_dir.join(rel).is_file());
    }
    if let Some(exe) = &manifest.game_exe {
        return source_dir.join(exe).is_file();
    }
    fs::read_dir(source_dir)
        .map(|mut it| it.next().is_some())
        .unwrap_or(false)
}

pub fn apply_xor_diff(orig_bytes: &[u8], diff_bytes: &[u8]) -> Vec<u8> {
    let common = orig_bytes.len().min(diff_bytes.len());
    let mut out = vec![0u8; diff_bytes.len()];
    for i in 0..common {
        out[i] = orig_bytes[i] ^ diff_bytes[i];
    }
    if diff_bytes.len() > common {
        out[common..].copy_from_slice(&diff_bytes[common..]);
    }
    out
}

fn emit_step(tx: &Option<Sender<ProgressEvent>>, progress: f32, msg: impl Into<String>) {
    let s = msg.into();
    if let Some(t) = tx {
        let _ = t.send(ProgressEvent::Step {
            progress: progress.clamp(0.0, 1.0),
            message: s.clone(),
        });
        let _ = t.send(ProgressEvent::Log(s));
    }
}

fn copy_dir_recursive(src: &Path, dst: &Path) -> Result<usize, String> {
    fs::create_dir_all(dst).map_err(|e| format!("Cannot create {}: {e}", dst.display()))?;
    let mut count = 0usize;
    for entry in fs::read_dir(src).map_err(|e| format!("Cannot read {}: {e}", src.display()))? {
        let entry = entry.map_err(|e| e.to_string())?;
        let ty = entry.file_type().map_err(|e| e.to_string())?;
        let from = entry.path();
        let to = dst.join(entry.file_name());
        if ty.is_dir() {
            count += copy_dir_recursive(&from, &to)?;
        } else if ty.is_file() {
            fs::copy(&from, &to).map_err(|e| {
                format!("Failed copying {} -> {}: {e}", from.display(), to.display())
            })?;
            count += 1;
        }
    }
    Ok(count)
}

fn entry_matches_lang(entry_lang: &Option<String>, selected_lang: Option<&str>) -> bool {
    match (entry_lang.as_deref(), selected_lang) {
        (None, _) => true,
        (Some(_), None) => true,
        (Some(l), Some(sel)) => l.eq_ignore_ascii_case(sel),
    }
}

pub fn run_install(
    source_dir: &Path,
    dest_dir: &Path,
    payload: &PayloadSource,
    manifest: &PatchManifest,
    selected_lang: Option<&str>,
    tx: Option<Sender<ProgressEvent>>,
) -> Result<(), String> {
    let src_canon = fs::canonicalize(source_dir)
        .map_err(|e| format!("Invalid source folder {}: {e}", source_dir.display()))?;
    fs::create_dir_all(dest_dir)
        .map_err(|e| format!("Cannot create destination {}: {e}", dest_dir.display()))?;
    let dst_canon = fs::canonicalize(dest_dir)
        .map_err(|e| format!("Invalid destination folder {}: {e}", dest_dir.display()))?;

    if src_canon == dst_canon || dst_canon.starts_with(&src_canon) {
        return Err("Destination folder must be outside the original game directory.".to_string());
    }

    emit_step(&tx, 0.10, "Verifying original files (SHA-256)...");
    for (rel, expected_hash) in &manifest.source_integrity {
        let orig_path = src_canon.join(rel);
        if !orig_path.is_file() {
            return Err(format!("Missing required original file: {rel}"));
        }
        let actual = sha256_file(&orig_path)?;
        if actual != *expected_hash {
            return Err(format!(
                "SHA-256 mismatch on '{rel}' (expected {expected_hash}, got {actual})"
            ));
        }
    }

    emit_step(&tx, 0.32, "Copying original game files to destination...");
    let copied = copy_dir_recursive(&src_canon, &dst_canon)?;
    emit_step(&tx, 0.55, format!("Copied {copied} original file(s)."));

    let mod_items: Vec<&ModifiedFileEntry> = manifest
        .modified_files
        .iter()
        .filter(|e| entry_matches_lang(&e.lang, selected_lang))
        .collect();
    let add_items: Vec<&AddedFileEntry> = manifest
        .added_files
        .iter()
        .filter(|e| entry_matches_lang(&e.lang, selected_lang))
        .collect();

    let total_ops = (mod_items.len() + add_items.len()).max(1);
    let mut done_ops = 0usize;

    for item in mod_items {
        let dst_file = dst_canon.join(&item.path);
        if let Some(parent) = dst_file.parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        let payload_bytes = payload.read_bytes(&item.payload_file)?;

        match item.strategy.as_str() {
            "xor_diff" => {
                let orig_bytes = fs::read(src_canon.join(&item.path))
                    .map_err(|e| format!("Cannot read original {}: {e}", item.path))?;
                let patched = apply_xor_diff(&orig_bytes, &payload_bytes);
                fs::write(&dst_file, patched)
                    .map_err(|e| format!("Cannot write patched {}: {e}", item.path))?;
            }
            "replace" => {
                fs::write(&dst_file, &payload_bytes)
                    .map_err(|e| format!("Cannot write {}: {e}", item.path))?;
            }
            other => {
                return Err(format!(
                    "Unsupported patch strategy '{other}' for {}",
                    item.path
                ));
            }
        }

        let actual_hash = sha256_file(&dst_file)?;
        if actual_hash != item.patched_sha256 {
            return Err(format!(
                "Post-patch SHA-256 verification failed on '{}'",
                item.path
            ));
        }
        done_ops += 1;
        let frac = 0.55 + 0.40 * (done_ops as f32 / total_ops as f32);
        emit_step(&tx, frac, format!("Patched: {}", item.path));
    }

    for item in add_items {
        let dst_file = dst_canon.join(&item.path);
        if let Some(parent) = dst_file.parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        let payload_bytes = payload.read_bytes(&item.payload_file)?;
        fs::write(&dst_file, &payload_bytes)
            .map_err(|e| format!("Cannot write added file {}: {e}", item.path))?;

        let actual_hash = sha256_file(&dst_file)?;
        if actual_hash != item.sha256 {
            return Err(format!(
                "SHA-256 verification failed on added file '{}'",
                item.path
            ));
        }
        done_ops += 1;
        let frac = 0.55 + 0.40 * (done_ops as f32 / total_ops as f32);
        emit_step(&tx, frac, format!("Added: {}", item.path));
    }

    emit_step(
        &tx,
        1.0,
        "Installation complete (all SHA-256 hashes verified).",
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn make_temp_dir(label: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("vn_forge_patcher_test_{label}_{nanos}"));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn xor_diff_roundtrip_and_install_verify() {
        let root = make_temp_dir("ok");
        let orig = root.join("orig");
        let dest = root.join("dest");
        let payload_dir = root.join("payload");
        fs::create_dir_all(&orig).unwrap();
        fs::create_dir_all(payload_dir.join("files")).unwrap();

        let orig_script = b"jp_line_original";
        let patched_script = b"es_line_translated_longer!";
        fs::write(orig.join("script.txt"), orig_script).unwrap();
        fs::write(orig.join("untouched.bin"), b"keep_me").unwrap();

        let diff = apply_xor_diff(orig_script, patched_script);
        fs::write(payload_dir.join("files/script.txt.xordiff"), &diff).unwrap();
        fs::write(payload_dir.join("files/extra.txt"), b"added_file").unwrap();

        let orig_hash = sha256_file(&orig.join("script.txt")).unwrap();
        let mut h_patched = Sha256::new();
        h_patched.update(patched_script);
        let patched_hash = format!("{:x}", h_patched.finalize());
        let added_hash = sha256_file(&payload_dir.join("files/extra.txt")).unwrap();

        let mut source_integrity = BTreeMap::new();
        source_integrity.insert("script.txt".to_string(), orig_hash.clone());

        let manifest = PatchManifest {
            schema_version: "1.0.0".to_string(),
            project_id: "demo".to_string(),
            title: Some("Demo VN".to_string()),
            target_lang: "es-419".to_string(),
            languages: vec!["es-419".to_string()],
            game_exe: Some("Game.exe".to_string()),
            includes_locale_shim: true,
            source_integrity,
            modified_files: vec![ModifiedFileEntry {
                path: "script.txt".to_string(),
                original_sha256: orig_hash,
                patched_sha256: patched_hash,
                strategy: "xor_diff".to_string(),
                payload_file: "files/script.txt.xordiff".to_string(),
                lang: None,
            }],
            added_files: vec![AddedFileEntry {
                path: "extra.txt".to_string(),
                sha256: added_hash,
                payload_file: "files/extra.txt".to_string(),
                lang: None,
            }],
        };

        let payload = PayloadSource::Directory(payload_dir);
        run_install(&orig, &dest, &payload, &manifest, None, None).unwrap();

        assert_eq!(fs::read(dest.join("script.txt")).unwrap(), patched_script);
        assert_eq!(fs::read(dest.join("untouched.bin")).unwrap(), b"keep_me");
        assert_eq!(fs::read(dest.join("extra.txt")).unwrap(), b"added_file");
        assert_eq!(fs::read(orig.join("script.txt")).unwrap(), orig_script);
        assert_eq!(manifest.monogram(), "DV");

        fs::write(orig.join("script.txt"), b"tampered").unwrap();
        let dest2 = root.join("dest2");
        assert!(run_install(&orig, &dest2, &payload, &manifest, None, None).is_err());

        let _ = fs::remove_dir_all(&root);
    }
}
