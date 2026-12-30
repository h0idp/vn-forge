# `vn-forge` Zero-Locale-Emulator Proxy Shim (`shim/`)

A clean-room, zero-dependency Rust Windows proxy DLL (`version.dll`, supporting both **32-bit `x86`** and **64-bit `x64`**) that removes the need for players to install Locale Emulator on modern Windows 10/11 when running legacy ANSI/Shift-JIS visual novels.

## How It Works
- **Exact 17-export `version.dll` proxy:** Lazily resolves and forwards all 17 system `version.dll` exports from `GetSystemDirectoryW` outside `DllMain` (no loader-lock deadlock, no RWX sections).
- **Config-driven IAT hooks (`vn_forge_shim.ini`):**
  - Emulates `GetACP` / `GetOEMCP` / `GetCPInfo` / `IsDBCSLeadByte` / `GetUserDefaultLCID` / `GetSystemDefaultLCID` / `GetThreadLocale`.
  - Redirects `CP_ACP` in `MultiByteToWideChar` / `WideCharToMultiByte` to the configured code page (`932`, `1252`, `1251`, etc.).
  - Translates ANSI paths (`CreateFileA`, `FindFirstFileA`, `GetFileAttributesA`) and window titles/dialogs (`SetWindowTextA`, `CreateWindowExA`, `MessageBoxA`) through the configured code page to their Unicode `*W` Win32 APIs.
  - Optionally overrides GDI font charset (`CreateFontA`, `CreateFontIndirectA`), face name, and loads a private bundled `.ttf`/`.otf` font via `AddFontResourceExW(FR_PRIVATE)` with zero OS installation.

## Automatic Usage in `vn-forge`
1. `vn-extractor` runs `assess_locale_compat_tool(source_dir)` in Phase 0.
2. For legacy ANSI/Shift-JIS games (`locale_risk == "high"` or `"medium"`), call `build_locale_shim_tool(work_dir, output_dir)` before `build_patch_handoff`.
3. `vn-forge` auto-detects `x86` vs `x64`, compiles `version.dll` + `vn_forge_shim.ini` into `output_dir`, and `build_patch_handoff` bundles them into `work/payload/` (`added_files`) inside the per-game Rust GUI patcher `.exe`.

## Manual Build & Test

```powershell
cd shim
cargo test
cargo build --release --target i686-pc-windows-msvc     # 32-bit legacy VNs
cargo build --release --target x86_64-pc-windows-msvc   # 64-bit VNs
```
