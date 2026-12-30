# Architecture — `vn-forge`

`vn-forge` decouples **binary/script reverse engineering** from **linguistic localization** and **end-user binary patching**.

```text
[Original Game Dir (READ-ONLY)]
        │
        ▼
  vn-extractor Skill + MCP Tools
  (build_source_manifest -> detect_engine -> extract_scripts -> roundtrip_verify)
        │
        ▼  (work/scripts.json, work/meta.json, work/run-state.json)
  vn-translator Skill + MCP Tools
  (get_locale_guides -> seed_glossary_vndb -> prefill_from_tm -> pilot slice -> SINGLE USER CHECKPOINT)
        │
        ├── Agent Mode (Any MCP agent reads batch_XXXX.json -> writes .translated.json)
        └── API Mode   (translate_all_batches_api -> DeepSeek / OpenRouter / LM Studio / OpenAI-compatible)
        │
        ▼  (Automated QA gates: validate_translations + export_flagged_lines)
  vn-extractor Skill (Phase 4)
  (verify_source_manifest -> audit_font_coverage_tool -> reinject_scripts -> build_patch_handoff -> build_rust_patcher_tool)
        │
        ▼  (work/release/<GameTitle>-Patch.exe + payload/)
  [Per-Game Standalone Rust GUI Patcher (with game title & .ico)]
```

## Core Design Principles

1. **Two-Layer Separation (Engine vs. Core):**
   - Adapters only translate between engine-specific files and `ScriptDocument` (`work/scripts.json`).
   - Core localization modules (`locales`, `vndb`, `tm`, `glossary`, `batcher`, `validator`, `api_worker`) never parse game formats directly.
2. **Quarantine & Learning Loop:**
   - Unknown engines are reverse engineered using `skills/vn-reverse-engineer/SKILL.md`.
   - New adapters are saved to `engines/quarantine/<engine_id>/` via `quarantine_adapter`.
   - Promotion to `engines/registry.json` via `promote_adapter` requires `roundtrip_verified=True` and manual/agent confirmation that no single-game paths or title hacks are hardcoded.
3. **Hybrid Translation Execution (Agent + API):**
   - Users choose per project whether to run batches directly inside an Agent session (flat-rate subscription workflows), via an OpenAI-compatible API endpoint (e.g., DeepSeek, OpenRouter, LM Studio local server), or hybrid (bulk draft via API + editorial pass / flagged lines via Agent).
   - Dedicated queues (e.g., `main`, `ui`, `mature`) allow practical routing (such as routing specific scenes to a preferred model) without skipping or censoring fiction.
4. **Deterministic QA Gates & Static Font Coverage:**
   - Agents propose translations; deterministic Python validators (`validate_document`) act as the pass/fail gate for control tags, effective length limits, whitespace rules, script-aware source-residue checks, and encoding/charmap safety. Static font Unicode coverage is verified via `audit_font_coverage_tool` (`scripts/audit_font_coverage.py`).
5. **Pilot Slice & Language Isolation (Distilled Production Lessons):**
   - Run one target language per workspace (`source -> single target`). Never feed another target language's draft into a translation session.
   - Before translating 10,000+ lines, run an end-to-end pilot slice (first scene + first choice + target-script pangram/probe) and verify word wrap, glyphs/shaping, and save/load (`Q.SAVE`/`Q.LOAD`).
6. **File-Based Handoff Across Clients:**
   - Because all state lives in `work/` (`scripts.json`, `meta.json`, `glossary.json`, `tm.json`, `run-state.json`), you can run `vn-extractor` in Antigravity and `vn-translator` in Codex (or vice versa) with zero fragile agent-to-agent glue.
