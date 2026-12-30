# `vn-forge` Standalone Rust GUI Patcher (`patcher/`)

A clean, **GUI-only** standalone Windows patcher written in Rust (`eframe` + `rfd` + `sha2` + `serde`), compiled automatically at the end of every localization with **that specific game's name, metadata, and `.ico` icon** so end users simply double-click `<GameTitle>-Patch.exe`.

## Per-Game Build Workflow (Automatic)

1. Run `build_patch_handoff(work_dir, original_dir, patched_dir, bundle_payload=true, use_xor_diff=true)` to emit `work/payload/` (`patch_manifest.json` + reversible `.xordiff` diffs).
2. Run `build_rust_patcher_tool(work_dir)` (or `uv run vn-forge build-patcher <work_dir>`):
   - Auto-detects the game title from `work/meta.json` / `work/patch_manifest.json` and any `.ico` file from `source_dir` (or accepts explicit `title` / `icon_path` / `exe_name` / `version`).
   - Passes `VN_FORGE_PATCH_TITLE`, `VN_FORGE_PATCH_DESCRIPTION`, `VN_FORGE_PATCH_FILENAME`, `VN_FORGE_PATCH_VERSION`, and `VN_FORGE_PATCH_ICON` into `patcher/build.rs`.
   - Compiles `cargo build --release` with the game's embedded `.ico` icon, Windows `VERSIONINFO`, and native window title.
   - Assembles `work/release/<GameTitle>-Patch.exe` alongside `work/release/payload/` ready for distribution.

## Features
- **Per-Game Identity:** Custom `.exe` filename, embedded game `.ico` icon, Windows `ProductName`/`FileDescription`, and window title baked in at build time.
- **GUI-Only `.exe`:** Dark Windows 11 interface with DWM dark titlebar, spring-animated progress bar, and ES/EN UI switch (`src/i18n.rs`).
- **Original Files Strictly Read-Only:** Verifies every original file's SHA-256 before copying to a separate destination folder, and refuses to overwrite the original directory.
- **Post-Patch Verification:** Recomputes SHA-256 on every patched and added file before reporting success.
- **Engine-Agnostic:** Works identically across Ren'Py, RPG Maker, KiriKiri, Artemis, or proprietary engines without re-implementing engine parsers in Rust.

## Manual Build & Test

```powershell
cd patcher
cargo test
$env:VN_FORGE_PATCH_TITLE = "My Game Patch"
$env:VN_FORGE_PATCH_FILENAME = "My-Game-Patch.exe"
$env:VN_FORGE_PATCH_ICON = "path\to\game\icon.ico"
cargo build --release
```
