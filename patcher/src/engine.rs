use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::sync::mpsc::Sender;

#[derive(Clone, Debug, Deserialize)]
pub struct ModifiedFileEntry {
    pub path: String,
    #[allow(dead_code)]
    pub original_sha256: String,
    pub patched_sha256: String,
    pub strategy: String,
    pub payload_file: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct AddedFileEntry {
    pub path: String,
    pub sha256: String,
    pub payload_file: String,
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

pub fn load_manifest(payload_dir: &Path) -> Result<PatchManifest, String> {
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

pub fn quick_check_source(source_dir: &Path, manifest: &PatchManifest) -> bool {
    if !source_dir.is_dir() {
        return false;
    }
    manifest
        .source_integrity
        .keys()
        .all(|rel| source_dir.join(rel).is_file())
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

pub fn run_install(
    source_dir: &Path,
    dest_dir: &Path,
    payload_dir: &Path,
    manifest: &PatchManifest,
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

    emit_step(&tx, 0.35, "Copying original game files to destination...");
    let copied = copy_dir_recursive(&src_canon, &dst_canon)?;
    emit_step(&tx, 0.55, format!("Copied {copied} original file(s)."));

    let total_ops = (manifest.modified_files.len() + manifest.added_files.len()).max(1);
    let mut done_ops = 0usize;

    for item in &manifest.modified_files {
        let dst_file = dst_canon.join(&item.path);
        if let Some(parent) = dst_file.parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        let payload_file = payload_dir.join(&item.payload_file);
        if !payload_file.is_file() {
            return Err(format!("Missing payload file: {}", item.payload_file));
        }

        match item.strategy.as_str() {
            "xor_diff" => {
                let orig_bytes = fs::read(src_canon.join(&item.path))
                    .map_err(|e| format!("Cannot read original {}: {e}", item.path))?;
                let diff_bytes = fs::read(&payload_file)
                    .map_err(|e| format!("Cannot read diff {}: {e}", item.payload_file))?;
                let patched = apply_xor_diff(&orig_bytes, &diff_bytes);
                fs::write(&dst_file, patched)
                    .map_err(|e| format!("Cannot write patched {}: {e}", item.path))?;
            }
            "replace" => {
                fs::copy(&payload_file, &dst_file)
                    .map_err(|e| format!("Cannot replace {}: {e}", item.path))?;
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

    for item in &manifest.added_files {
        let dst_file = dst_canon.join(&item.path);
        if let Some(parent) = dst_file.parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        let payload_file = payload_dir.join(&item.payload_file);
        fs::copy(&payload_file, &dst_file)
            .map_err(|e| format!("Cannot copy added file {}: {e}", item.path))?;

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
        let payload = root.join("payload");
        fs::create_dir_all(&orig).unwrap();
        fs::create_dir_all(payload.join("files")).unwrap();

        let orig_script = b"jp_line_original";
        let patched_script = b"es_line_translated_longer!";
        fs::write(orig.join("script.txt"), orig_script).unwrap();
        fs::write(orig.join("untouched.bin"), b"keep_me").unwrap();

        let diff = apply_xor_diff(orig_script, patched_script);
        fs::write(payload.join("files/script.txt.xordiff"), &diff).unwrap();
        fs::write(payload.join("files/extra.txt"), b"added_file").unwrap();

        let orig_hash = sha256_file(&orig.join("script.txt")).unwrap();
        let mut h_patched = Sha256::new();
        h_patched.update(patched_script);
        let patched_hash = format!("{:x}", h_patched.finalize());
        let added_hash = sha256_file(&payload.join("files/extra.txt")).unwrap();

        let mut source_integrity = BTreeMap::new();
        source_integrity.insert("script.txt".to_string(), orig_hash.clone());

        let manifest = PatchManifest {
            schema_version: "1.0.0".to_string(),
            project_id: "demo".to_string(),
            title: Some("Demo VN".to_string()),
            target_lang: "es-419".to_string(),
            source_integrity,
            modified_files: vec![ModifiedFileEntry {
                path: "script.txt".to_string(),
                original_sha256: orig_hash,
                patched_sha256: patched_hash,
                strategy: "xor_diff".to_string(),
                payload_file: "files/script.txt.xordiff".to_string(),
            }],
            added_files: vec![AddedFileEntry {
                path: "extra.txt".to_string(),
                sha256: added_hash,
                payload_file: "files/extra.txt".to_string(),
            }],
        };

        run_install(&orig, &dest, &payload, &manifest, None).unwrap();

        assert_eq!(fs::read(dest.join("script.txt")).unwrap(), patched_script);
        assert_eq!(fs::read(dest.join("untouched.bin")).unwrap(), b"keep_me");
        assert_eq!(fs::read(dest.join("extra.txt")).unwrap(), b"added_file");
        assert_eq!(fs::read(orig.join("script.txt")).unwrap(), orig_script);

        fs::write(orig.join("script.txt"), b"tampered").unwrap();
        let dest2 = root.join("dest2");
        assert!(run_install(&orig, &dest2, &payload, &manifest, None).is_err());

        let _ = fs::remove_dir_all(&root);
    }
}
