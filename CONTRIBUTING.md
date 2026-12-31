# Contributing New Engines, Adapters & Playbooks (`CONTRIBUTING.md`)

`vn-forge` is designed to **grow organically as people localize new visual novels**. Whenever an agent or contributor reverse engineers an unsupported engine, the project provides built-in tools to package that knowledge into a clean, safe Git commit and Pull Request.

## Live Engine-Growth Workflow

1. **Investigate & Research Existing Tools (Read-Only):**
   - Run `inspect_binary_headers_tool`, `inspect_pe_imports_tool`, and `scan_text_encodings_tool` against the original game folder (never modifying originals).
   - First check if an open-source community CLI tool already handles the engine: if so, register it in `tools/catalog.json` via `register_external_tool_tool` and download it into gitignored `tools/bin/` via `install_external_tools_tool`.
2. **Scaffold Adapter + Playbook:**
   - Call `scaffold_engine_adapter_tool(engine_id, engine_name, extensions, encoding, files, notes)`.
   - This creates:
     - `engines/quarantine/<engine_id>/adapter.py` (parameterized Python `EngineAdapter` skeleton)
     - `engines/quarantine/<engine_id>/adapter_meta.json`
     - `engines/playbooks/<engine_id>.md` (technical documentation)
3. **Implement & Pass Round-Trip Gate:**
   - Implement `extract()` and `inject()` with zero hardcoded paths or single-title hacks.
   - Verify lossless identity round-trip (`run_roundtrip_test`) and add a unit test in `tests/test_<engine_id>.py` using minimal synthetic fixture data (never real copyrighted game files!).
4. **Promote to Registry:**
   - Call `promote_adapter(engine_id, roundtrip_verified=true)` to register the fingerprint in `engines/registry.json`.
5. **Auto-Save Locally & Contribute via Pull Request (`h0idp/vn-forge`):**
   - Call `prepare_engine_contribution_tool(engine_id, auto_mode=true)` (or check `get_contribution_mode_tool()`).
   - This tool **strictly allowlists** only engine metadata, `tools/catalog.json`, playbooks, adapter code, and synthetic tests—it automatically blocks `work/`, `tools/bin/`, `.env`, keys, executables, and game archives (`.xp3`, `.rpa`, `.arc`, `.cmp`, etc.).
   - **Community contributors (default):** verified improvements are committed cleanly on a local branch (`feat/engine-<engine_id>`) without interrupting your translation and are **never auto-pushed**. At the end of the project, the agent asks once if you want to push to your fork and open a Pull Request to `h0idp/vn-forge` for maintainer review.
   - **Repository maintainer only (opt-in local config):** setting `git config --local vnforge.maintainer true` (stored only in local `.git/config`, never committed) allows agents to auto-commit and push verified allowlisted improvements directly.

## License & Legal Rules

- Never commit copyrighted game scripts, binaries, CGs, fonts without free licenses, or API keys.
- Contributions to `vn-forge` are licensed under the repository's **PolyForm Noncommercial License 1.0.0** (`LICENSE`), preserving attribution and prohibiting commercial sale of the codebase.
- Never copy code from `GPL-3.0` or unlicensed repositories into `src/vn_forge/`.
