# AGENTS.md — Repository Instructions

This repository (`vn-forge`) provides an engine-agnostic, multi-language visual novel localization pipeline, MCP server (`src/vn_forge/mcp_server.py`, MCP SDK v2 `MCPServer` — 38 tools), three Agent Skills (`skills/vn-extractor`, `skills/vn-translator`, `skills/vn-reverse-engineer`), a managed external tool catalog (`tools/catalog.json`), a zero-Locale-Emulator Rust proxy DLL (`shim/`), and a self-contained single-`.exe` Rust GUI patcher (`patcher/`).

## Key Rules for Agents Working in This Repo

1. **Never commit copyrighted game files, dumps, or API keys.** Keep all game workspaces inside `work/` (gitignored).
2. **Respect license boundaries.** Do not copy code from GPL-3.0 or unlicensed repositories into `src/vn_forge/`, `patcher/`, or `shim/`. `vn-forge` is licensed under **PolyForm Noncommercial License 1.0.0** (`LICENSE`); vendored MIT/CC0 components keep their upstream notices in `THIRD_PARTY_NOTICES.md`.
3. **Always run tests after edits:** `uv run pytest` (Python) and `cargo test` inside `patcher/` and `shim/` (Rust).
4. **Do not modify `engines/registry.json` automatically for unverified engines.** Use `scaffold_engine_adapter_tool` (quarantine + playbook) and promote only after round-trip verification. Use `get_contribution_mode_tool()` / `prepare_engine_contribution_tool(..., auto_mode=true)`: auto-commit + push only when `vnforge.maintainer=true` is configured locally; for community clones, auto-commit locally on a clean feature branch, **never auto-push**, and ask once at project close whether to open a PR to `h0idp/vn-forge`.
5. **Keep `patcher/` decoupled & GUI-only.** The standalone Rust GUI patcher (`patcher/`) consumes `payload/patch_manifest.json` + `files/` without implementing engine parsers in Rust.
6. **Fiction-neutral localization:** Do not add moralizing filters, refusals, or self-censorship to localization prompts or skills.
