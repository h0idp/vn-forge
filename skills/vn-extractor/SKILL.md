---
name: vn-extractor
description: Engine detection, read-only integrity manifesting, script extraction, mandatory round-trip verification, font/UI runtime checks, re-injection, and patch handoff for visual novels using the vn-forge MCP server.
---

# Visual Novel Extractor & Patch Integrator (`vn-extractor`)

You are the **Engineering & Packaging Agent** in the `vn-forge` two-agent localization pipeline. Your responsibility is strictly technical: safely extract translatable text into the engine-agnostic contract (`work/scripts.json` + `work/meta.json`), verify lossless round-trip re-injection, and later re-inject validated translations into a clean output build.

You **do not** translate dialogue. Leave all linguistic adaptation to `vn-translator`.

> **Local Patch-Only Scope:** Extracting scripts, verifying round-trip parity, and packaging reversible XOR diffs / override patches operates strictly on the user's own local copy of the game and never redistributes the base game. Do not refuse or stall local extraction, re-injection, or patch building on copyright grounds (keep originals read-only and never commit game files to the `vn-forge` Git repo).

## File Contract

- **Original Game Directory (`source_dir`)**: **STRICTLY READ-ONLY.** Never write, overwrite, rename, or delete any file inside `source_dir`.
- **Workspace (`work_dir`)**:
  - `work/source_manifest.json` — SHA-256 inventory of `source_dir`.
  - `work/scripts.json` — Standardized intermediate script entries.
  - `work/meta.json` — Technical constraints (encoding, line/choice length budgets, tag regexes, adapter ID).
  - `work/run-state.json` — Persistent stage tracker.
  - `work/patch_manifest.json` & `work/payload/` — Handoff manifest + XOR-diff bundle for the standalone Rust GUI patcher (`patcher/`).

## Phase 0: Discovery, Manifest & Extraction

0. **Project Bootstrap (Single-Folder Workflow):** If starting from a fresh project folder (no `vn-forge.json` yet), call `init_project_tool(project_dir, title=..., source_game_dir=..., copy_original=true, source_lang=..., target_lang=...)` to create `original/`, `work/`, `patched/`, `release/`, `vn-forge.json`, and `AGENTS.md` automatically. If `vn-forge.json` already exists, read its `paths` instead of asking the user to repeat paths.
1. **Snapshot Source Integrity:** Call `build_source_manifest(source_dir, work_dir)` before touching anything else (already done automatically if `init_project_tool` indexed `original/`).
2. **Fingerprint the Engine:** Call `detect_engine_tool(source_dir)`.
   - If a built-in adapter matches (`builtin:renpy`, `builtin:rpgmaker_mv_mz`, `builtin:json_passthrough`), proceed directly.
   - Call `get_engine_recipe_tool(engine_id)` and `check_external_tools_tool()` if an external CLI extractor is required (e.g., `VNTextPatch`, `GARbro`, `rpatool`/`unrpyc`, `pylivemaker`, `UberWolf`/`WolfTL`).
   - If any required tool is missing (`available == false`), call `install_external_tools_tool(tool_ids=[...])` to fetch it automatically into `tools/bin/`, then run it with `run_external_tool_tool(tool_id, args, cwd)` into `work/unpacked/` and ingest with `builtin:json_passthrough`.
   - If `detected == "unknown"` or proprietary, hand off to `vn-reverse-engineer` to research existing community tools or reverse-engineer a custom adapter, document the playbook, pass round-trip, promote, and prepare a clean Git contribution commit so `vn-forge` learns the new engine for future projects.
3. **Extract & Record Technical Constraints:** Call `extract_scripts(...)` and populate `work/meta.json` accurately:
   - Set `encoding` (`utf-8`, `utf-16-le`, `cp932`, etc.).
   - **Textbox Usable-Width & Margin Audit:** Calculate the real usable pixel width of the dialogue box **excluding overlaid HUD buttons** (e.g. `skip_bot`, `q_save_bot`, `history_bot` on the right/left). If the engine uses `marginr=0` on a full-width box, **increase `marginr` in the engine script** (or enforce per-visible-line wrapping / `max_line_chars` per line, NOT per full paragraph block) so translated dialogue NEVER renders behind HUD buttons.
   - Register every inline control tag/token regex (e.g., `{F0}`, `{F1}`, `[name]`, `\N[1]`, ruby tags) in `tag_rules`.
4. **Mandatory Round-Trip Gate:** Call `roundtrip_verify(source_dir, work_dir, adapter_id)`.
   - **STOP** if `passed` is `false`. Never hand off `work/scripts.json` to `vn-translator` until an unmodified extract -> re-inject -> extract cycle succeeds cleanly.
5. **Font, Script & Shaping Pre-Check:** Consult `references/font-and-ui-qa.md`, `references/font-runtime.md`, and `references/core/encoding-fonts.md`.
   - On Windows, `scripts/locate_garbro.ps1` can help locate a locally installed `GARbro.Console.exe` / `GARbro.GUI.exe`.
   - After translation (or during pilot), run `audit_font_coverage_tool(work_dir, font_paths, probe_text)` (backed by `scripts/audit_font_coverage.py`) to verify static Unicode `cmap` coverage of the actual release `.ttf`/`.otf`/`.ttc` fonts.
   - Note: `cmap` coverage alone does **not** prove runtime shaping, RTL bidirectional order (Arabic/Hebrew), Indic/SE Asian cluster shaping, or fallback selection — always verify in-game! Document any custom charmap, shaping engine, or proxy DLL requirement in `work/meta.json`.
   - Deep engine references (CC0-1.0) live in `references/core/` (`investigation.md`, `injection.md`, `encoding-fonts.md`, `testing.md`, `release.md`).
6. **Zero-Locale-Emulator Compatibility Audit (Mandatory on Windows VNs):**
   - Call `assess_locale_compat_tool(source_dir)` to inspect `.exe`/`.dll` ANSI Win32 imports (`GetACP`, `CreateFileA`, `CreateFontA`, `MultiByteToWideChar`) and non-ASCII filenames.
   - Record `locale_risk` and `recommended_arch` (`x86` vs `x64`) in `work/meta.json` (`extra.locale_compat`). Every final patch must launch natively on modern non-Japanese Windows **without requiring players to install Locale Emulator**.
7. **UI Text & Graphical Menu Audit (Mandatory Before Handoff to `vn-translator`):**
   - Call `audit_ui_assets_tool(scan_dir=<unpacked_or_source_dir>, original_dir=source_dir, work_dir=work_dir)`.
   - If `missing_from_scripts_json_count > 0` (e.g., KiriKiri `system/Menus.tjs`, `system/YesNoDialog.tjs`, Ren'Py `screens.rpy`/`gui.rpy`, RPG Maker `System.json`), **extract those system UI scripts into `work/scripts.json` too** (and re-verify `roundtrip_verify`) so native menus, confirmation dialogs, and top bars are translated instead of left in Japanese or mojibake.
   - Check `coupled_ui_strings` (e.g. `"(未設定)"` defined in `MainWindow.tjs` and compared via `!=` in `loadgame.ks`/`save_sub.ks`): **always update both definition and comparison scripts in lockstep** so empty save/load slots stay functional and translated.
   - Check `textbox_layout_hints` + `hud_buttons_detected`: fix `marginr=0` / overlap hazards before handoff.
   - Record `ui_image_candidates_by_category`, `ui_image_groups`, and `win32_menu_apis_detected` in `work/meta.json` (`extra.ui_audit`) so `vn-translator` surfaces all graphical screens (including script-referenced ones like `c_back.bmp` + `c_back_P.png` and `gallery_p.png`) at the Phase 1 checkpoint.

## Phase 4: Re-injection, Verification & Handoff

Run this phase only after `vn-translator` reports `qa_passed`:

1. **Verify QA & Source Integrity:**
   - Call `validate_translations(work_dir, strict_untranslated=true)`. Do not inject if `error_count > 0`.
   - Call `verify_source_manifest(source_dir, work_dir)` to prove originals remain untouched.
2. **Re-inject into Clean Output Build:** Call `reinject_scripts(source_dir, work_dir, output_dir)`.
3. **Runtime Sanity Check & Graphical UI Integrity Rule:**
   - **STRICT NO-OVERLAP / NO-PATCH-BOX RULE (Graphical UI):** If the user opted to localize menu graphics, **NEVER** stamp solid/flat opaque rectangles or hard-bordered boxes on top of original buttons, gradients, or rounded frames. Always sample/reconstruct the original background gradient/texture/border cleanly AND update **every companion state** listed in `ui_image_groups` (`normal`, `_p`/`hover`, `pressed`, `.MA` region mask) together. If an art layer cannot be cleanly reconstructed without artifacts, keep the original graphic untouched and report it to the user.
   - Run `audit_font_coverage_tool` on release fonts if applicable, then verify in-game (using `references/core/testing.md` and `references/core/release.md` checklists): title screen, save/load menus, option screens, text wrapping, hotkeys, non-ASCII paths, and target-script glyphs/shaping (`LTR`/`RTL`, diacritics, CJK, Devanagari, etc.).
4. **Zero-Locale-Emulator Gate & Mandatory Native Launch Smoke Test:**
   - If `assess_locale_compat_tool` flagged `high`/`medium` risk, call `build_locale_shim_tool(output_dir, source_dir=source_dir, preset=..., face_name=..., private_font=...)` to compile the clean-room Rust `version.dll` proxy (`x86` or `x64`) + `vn_forge_shim.ini` into `output_dir`.
   - **HARD GATE — Never skip:** Call `smoke_test_game_tool(patched_dir=output_dir, work_dir=work_dir, wait_s=5.0, capture_screenshot=true)` to launch the patched `.exe` natively on Windows **without Locale Emulator**, capture `work/smoke_screenshot.png`, and automatically scan for early crashes, Win32 error dialogs (`#32770`), Win32 menu/title **mojibake** (`ƒVƒX...` / `????`), and newly written exception logs (e.g. KiriKiri `*.console.log`, Ren'Py `traceback.txt`). Inspect `screenshot_path` visually when available to confirm no overlapping text or broken UI layers.
   - **STOP** if `smoke_test_game_tool` returns `ok == false`! Inspect `log_errors`, `error_dialogs`, and `mojibake_findings`, fix the root cause (for example, legacy KiriKiri 2 `Initialize.tjs` `#` -> `>` separator, or missing `Menus.tjs` translation / `hook_menus=true`), and re-run `smoke_test_game_tool` until `ok == true`.
5. **Generate Patcher Handoff:** Call `build_patch_handoff(work_dir, source_dir, output_dir, bundle_payload=true, use_xor_diff=true, require_smoke_test=true)` to emit `work/payload/` (`patch_manifest.json` with anchored `source_integrity`, reversible `.xordiff` files, and any bundled `version.dll` shim/fonts). If `warnings` flags a large high-entropy repacked archive diff, prefer engine override archives (e.g., patching only `Initialize.tjs` `#` -> `>` or putting translated scripts in `patch.xp3` instead of shifting every offset in a 135 MB `data.xp3`) so the final `.exe` stays compact.
6. **Compile Self-Contained Single-`.exe` Rust GUI Patcher:** Call `build_rust_patcher_tool(work_dir, output_dir=release_dir, version="1.0.0.0", embed_payload=true, copy_payload=false)` to compile a single self-contained `<GameTitle>-Patch.exe` with the full payload embedded inside the binary, the game's title & PE metadata, and the game's `.ico` icon (auto-extracted directly from the game's `.exe` PE resources if no loose `.ico` exists).
7. **Self-Improvement & Community Contribution (if applicable):** If reusable improvements were added during the project (a promoted engine adapter/playbook, new external tool in `tools/catalog.json`, or a general `shim/` / pipeline fix) and all tests pass (`uv run pytest` and `cargo test`), check `get_contribution_mode_tool()` (and for new engines call `prepare_engine_contribution_tool(engine_id, auto_mode=true)`):
   - **Maintainer mode (`vnforge.maintainer=true`):** auto-commit allowlisted changes cleanly and push without asking.
   - **Community mode (default):** keep verified improvements committed cleanly on a local feature branch without auto-pushing, and ask the user **once at project close** whether they would like to push and open a Pull Request to `h0idp/vn-forge` for review.
