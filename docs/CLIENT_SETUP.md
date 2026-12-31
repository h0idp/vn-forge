# Connecting `vn-forge` to Any AI Agent or MCP Client

`vn-forge` is **client-agnostic**. It communicates through two open standards:
1. **Model Context Protocol (MCP over `stdio`)** — `vn-forge-mcp` exposes all 37 deterministic localization, project-bootstrap, UI-audit, smoke-test, reverse-engineering, locale-shim, managed-tool, font-audit, self-contained patcher build, and contribution tools to **any** MCP-compatible host.
2. **Agent Skills (`SKILL.md` + `AGENTS.md`)** — plain Markdown playbooks under `skills/` that work with any agent supporting Skills or custom system instructions.

> `vn-forge` does **not** automatically edit your local client configs. Install the Python environment once (`uv sync --extra dev` inside `D:\Proyectos\vn-forge`), then connect whichever agent(s) you prefer.

---

## 1. Universal MCP Server Command (Works With Any MCP Host)

Every MCP host needs three values:
- **Transport:** `stdio`
- **Command:** `uv`
- **Arguments:** `["run", "--directory", "D:/Proyectos/vn-forge", "vn-forge-mcp"]`

Standard JSON block (used by **Antigravity, Claude Code, Cursor, Windsurf, Zed, OpenCode, Cline**, and most MCP desktop/IDE clients):

```json
{
  "mcpServers": {
    "vn-forge": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "D:/Proyectos/vn-forge",
        "vn-forge-mcp"
      ],
      "env": {
        "VN_FORGE_API_BASE": "https://api.deepseek.com/v1",
        "VN_FORGE_API_MODEL": "deepseek-chat"
      }
    }
  }
}
```

### Codex (`~/.codex/config.toml` TOML format)

```toml
[mcp_servers.vn-forge]
command = "uv"
args = ["run", "--directory", "D:/Proyectos/vn-forge", "vn-forge-mcp"]

[mcp_servers.vn-forge.env]
VN_FORGE_API_BASE = "https://api.deepseek.com/v1"
VN_FORGE_API_MODEL = "deepseek-chat"
```

### Local Models (LM Studio / llama.cpp / vLLM)
Set `VN_FORGE_API_BASE` to `http://127.0.0.1:1234/v1` and `VN_FORGE_API_MODEL` to your loaded model name (no API key needed). For cloud APIs (DeepSeek, OpenRouter, OpenAI), export `VN_FORGE_API_KEY` (or `OPENAI_API_KEY`) in your environment or client secret manager—never commit keys to Git.

---

## 2. Loading the Agent Skills (`skills/`)

Point your agent to (or copy/symlink) the three folders under `skills/`:
- `skills/vn-extractor` — Engine detection, SHA-256 manifest, extraction, round-trip, font audit, re-injection, Rust patcher payload handoff.
- `skills/vn-translator` — Multi-language localization (15 bundled guides + `_template.md`), VNDB seeding, single user checkpoint, Agent/API/Hybrid execution, QA gates.
- `skills/vn-reverse-engineer` — Binary/PE/encoding inspection, scaffolding new engine adapters + playbooks, round-trip promotion, and clean Git contribution commits.

**Recommended: Project-local installation** (keeps global agent contexts clean and avoids extra token overhead in unrelated projects). Copy or symlink the folders into your game/workspace directory instead of global user paths:
- **Antigravity / Gemini:** `<project>/.gemini/skills/` (or pass the `SKILL.md` path directly)
- **Codex:** `<project>/.codex/skills/`
- **Claude Code:** `<project>/.claude/skills/`
- **OpenCode / Cursor / Windsurf / Zed / Custom Agents:** Load `skills/<name>/SKILL.md` as project rules, custom instructions, or workspace skills.

*(Only use global folders such as `~/.gemini/antigravity/skills/`, `~/.codex/skills/`, or `~/.claude/skills/` if you explicitly want `vn-forge` loaded in every session across all projects.)*

---

## 3. Managed External Extraction Tools (Automatic One-Command Install)

You do **not** need to hunt down common extraction tools manually. Run `uv run vn-forge install-tools` (or let any agent call `install_external_tools_tool`) to download official upstream releases into gitignored `tools/bin/` (**VNTextPatch**, **GARbro-Mod**, **rpatool**, **unrpyc**, **UberWolfCli**, **WolfTL**). You may still override any path via environment variables:
- `VNTEXTPATCH_EXE` (`VNTextPatch.exe`)
- `GARBRO_EXE` (`GARbro.Console.exe`)
- `RPATOOL_EXE` (`rpatool`)
- `UNRPYC_EXE` (`unrpyc`)
- `PYLIVEMAKER_EXE` (`lmlsb`)
- `UBERWOLF_EXE` (`UberWolfCli.exe`)
- `WOLFTL_EXE` (`WolfTL.exe`)

---

## 4. Mixing Any Two Agents (File-Based Handoff)

Because all project state lives deterministically in `work/` (`source_manifest.json`, `scripts.json`, `meta.json`, `glossary.json`, `tm.json`, `run-state.json`, `patch_manifest.json`), **any** two agents can collaborate with zero custom glue:
1. **Agent A** (e.g., Antigravity, Cursor, Zed, Claude Code) runs `vn-extractor` -> extracts `work/scripts.json` + passes `roundtrip_verify`.
2. **Agent B** (e.g., Codex, OpenCode, or the API batch loop `translate_all_batches_api`) runs `vn-translator` -> pauses once for your confirmation -> translates & passes `validate_translations(..., strict_untranslated=true)`.
3. **Agent A** finishes Phase 4 -> verifies SHA-256, runs `reinject_scripts`, and runs `build_patch_handoff` to generate `work/payload/` for `patcher/vn-forge-patcher.exe`.
