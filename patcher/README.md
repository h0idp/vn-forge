# `vn-forge` Standalone Rust GUI Patcher (`patcher/`)

A clean, **GUI-only** standalone Windows patcher template written in Rust (`eframe` + `rfd` + `sha2` + `serde`), designed so end users only double-click a single `.exe` without installing Python or using a terminal.

## How It Connects to `vn-forge`

1. After finishing translation and re-injection in `vn-forge`, run `build_patch_handoff(work_dir, original_dir, patched_dir, bundle_payload=true, use_xor_diff=true)`.
2. `vn-forge` produces `work/payload/` containing:
   - `patch_manifest.json` — project title, target language, required original file SHA-256 hashes (`source_integrity`), modified files (`xor_diff` or `replace`), and added files.
   - `files/` — reversible bytewise XOR diffs (`.xordiff`, containing zero unmodified copyrighted original bytes) and any newly added files (e.g., proxy DLLs or custom fonts).
3. Place the `payload/` folder next to `vn-forge-patcher.exe` (or pick it inside the GUI).

## Features
- **GUI-Only `.exe`:** Clean dark Windows 11 interface with DWM dark titlebar, spring-animated progress bar, and ES/EN UI switch (`src/i18n.rs`).
- **Original Files Strictly Read-Only:** Verifies every original file's SHA-256 before copying to a separate destination folder, and refuses to overwrite the original directory.
- **Post-Patch Verification:** Recomputes SHA-256 on every patched and added file before reporting success.
- **Engine-Agnostic:** Works identically for Ren'Py, RPG Maker, KiriKiri, Artemis, or proprietary engines without re-implementing engine parsers in Rust.

## Build & Test

```powershell
cd patcher
cargo test
cargo build --release
# Output: target/release/vn-forge-patcher.exe
```
