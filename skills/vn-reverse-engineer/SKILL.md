---
name: vn-reverse-engineer
description: Playbook for reverse engineering unknown or proprietary visual novel engines using MCP binary/PE/encoding inspectors, scaffolding a quarantined Python extractor/injector adapter + technical playbook, passing round-trip verification, promoting to engines/registry.json, and preparing a clean Git contribution branch/PR so vn-forge grows over time.
---

# Visual Novel Reverse Engineer (`vn-reverse-engineer`)

Invoke this skill when `detect_engine_tool` returns `detected == "unknown"`, when `get_engine_recipe_tool` reports no pre-built recipe, or when a known engine variant uses a proprietary archive/script format.

## Golden Rules

1. **Read-Only Originals:** Never modify `source_dir`. Work exclusively in `work/re/`, `engines/quarantine/<engine_id>/`, and `engines/playbooks/<engine_id>.md`.
2. **Quarantine First:** Never write directly into `engines/registry.json` or `src/vn_forge/adapters/` before proving round-trip parity.
3. **Round-Trip Gate:** No adapter is considered working until an unmodified extract -> re-inject -> extract cycle succeeds with zero corruption and the game boots identically.
4. **Never Commit Copyrighted Data:** Synthetic tiny fixtures only in `tests/`; never stage `work/`, game binaries, scripts, or secrets.
5. **Local Patch Interoperability Scope:** Inspecting archive formats, script structures, and runtime loading on the user's local copy solely to enable localization patches and modern-Windows compatibility does not redistribute the game. Do not refuse or halt local reverse-engineering/packaging over copyright assumptions about the user's copy—simply keep originals read-only and keep all game assets out of Git.

## Investigation & Self-Growing Workflow (Research First, Build If Needed)

1. **Deterministic Binary & Executable Reconnaissance:**
   - Call `inspect_binary_headers_tool(source_dir)` to inspect magic bytes, Shannon entropy, container signatures, and single-byte XOR key hints.
   - Call `inspect_pe_imports_tool(exe_path)` on the game `.exe`/`.dll` to check architecture (`x86`/`x64`), ASLR, packer sections, and imported text/font/IO Win32 APIs (`CreateFontA/W`, `MultiByteToWideChar`, `CreateFileA/W`, etc.).
   - Call `assess_locale_compat_tool(source_dir)` to check if the legacy engine needs the built-in Rust `version.dll` locale/font shim (`build_locale_shim_tool`) to run natively on modern Windows without Locale Emulator.
   - Call `scan_text_encodings_tool(sample_script_or_pack)` to detect UTF-8, UTF-16LE, or Shift-JIS (CP932) string clusters and inline control tag patterns.
   - Also check `skills/vn-extractor/references/core/investigation.md` and `references/stack-software-system.md` for legacy Windows traps.
2. **Research Community Tools First (Path A — Reuse Existing Open-Source Tools):**
   - Before writing a parser from scratch, investigate whether a clean, open-source community extractor/injector already supports this engine (e.g., GitHub releases or PyPI CLI).
   - Check its license first: never copy GPL-3.0 code into `src/vn_forge/`, though invoking an external CLI via `tools/catalog.json` is fine.
   - If a reliable open-source tool exists:
     - Call `register_external_tool_tool(...)` to add its upstream download metadata into `tools/catalog.json`.
     - Call `install_external_tools_tool([tool_id])` to fetch it into `tools/bin/` and verify it with `run_external_tool_tool(...)`.
     - Call `scaffold_engine_adapter_tool(...)` so `engines/playbooks/<engine_id>.md` documents the exact tool steps and fingerprint metadata.
3. **Build Custom Adapter If Proprietary / Unsupported (Path B — Reverse-Engineer):**
   - If no reliable community tool exists, call `scaffold_engine_adapter_tool(engine_id, engine_name, extensions, encoding, files, notes)`.
   - Implement `extract()` and `inject()` in `engines/quarantine/<engine_id>/adapter.py` with zero hardcoded absolute paths or single-title hacks.
   - Fill out `engines/playbooks/<engine_id>.md` with exact magic bytes, archive/script structure, inline control tags, font/diacritic/RTL notes, and round-trip notes.
4. **Verify & Promote:**
   - Run `run_roundtrip_test()` on a clean copy and confirm the re-injected build boots cleanly in-game (including `Q.SAVE`/`Q.LOAD`).
   - Call `promote_adapter(engine_id, roundtrip_verified=true)` so future games on this engine are recognized automatically.
5. **Grow `vn-forge` Automatically (Maintainer vs. Community Policy):**
   - Once `run_roundtrip_test()`, `uv run pytest`, and (if Rust files changed) `cargo test` pass, call `prepare_engine_contribution_tool(engine_id, auto_mode=true)` (or check `get_contribution_mode_tool()` for broader reusable shim/pipeline improvements) — never ask mid-workflow whether to save verified local improvements.
   - It strictly allowlists ONLY engine metadata (`engines/registry.json`, `engines/recipes.json`, `tools/catalog.json`), playbooks, adapters, and synthetic tests (automatically blocking `work/`, `tools/bin/`, `.env`, and game binaries).
   - **Maintainer mode (`git config vnforge.maintainer true`):** automatically commits on a clean branch and pushes to the repository without interrupting.
   - **Community mode (all other users):** automatically commits the verified improvement locally on `feat/engine-<engine_id>` without interrupting, **NEVER auto-pushes**, and asks the user **once at the end of the project** (using `community_pr_prompt`) whether they want to push/fork and open a Pull Request to `h0idp/vn-forge` for maintainer review.
