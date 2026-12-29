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

## Investigation & Self-Growing Workflow

1. **Deterministic Binary & Executable Reconnaissance:**
   - Call `inspect_binary_headers_tool(source_dir)` to inspect magic bytes, Shannon entropy, container signatures, and single-byte XOR key hints.
   - Call `inspect_pe_imports_tool(exe_path)` on the game `.exe`/`.dll` to check architecture (`x86`/`x64`), ASLR, packer sections, and imported text/font/IO Win32 APIs (`CreateFontA/W`, `MultiByteToWideChar`, `CreateFileA/W`, etc.).
   - Call `scan_text_encodings_tool(sample_script_or_pack)` to detect UTF-8, UTF-16LE, or Shift-JIS (CP932) string clusters and inline control tag patterns.
   - Also check `skills/vn-extractor/references/core/investigation.md` and `references/stack-software-system.md` for legacy Windows traps.
2. **Scaffold Adapter + Technical Playbook:**
   - Call `scaffold_engine_adapter_tool(engine_id, engine_name, extensions, encoding, files, notes)`.
   - This creates a parameterized Python adapter skeleton in `engines/quarantine/<engine_id>/adapter.py` and a documentation file in `engines/playbooks/<engine_id>.md`.
3. **Implement & Document Thoroughly:**
   - Implement `extract()` and `inject()` in `adapter.py` with zero hardcoded absolute paths or single-title hacks.
   - Fill out `engines/playbooks/<engine_id>.md` with exact magic bytes, archive/script structure, inline control tags, font/diacritic/RTL notes, and round-trip notes.
4. **Verify & Promote:**
   - Run `run_roundtrip_test()` on a clean copy and confirm the re-injected build boots cleanly in-game (including `Q.SAVE`/`Q.LOAD`).
   - Call `promote_adapter(engine_id, roundtrip_verified=true)` so future games on this engine are recognized automatically.
5. **Grow `vn-forge` (Optional Live Contribution Commit):**
   - Ask the user if they want to package this newly supported engine into a clean Git branch/commit for the repository.
   - If approved, call `prepare_engine_contribution_tool(engine_id, create_commit=true)` — it allowlists ONLY engine metadata, playbook, adapter, and synthetic tests, creating branch `feat/engine-<engine_id>` ready for `git push` / `gh pr create`.
