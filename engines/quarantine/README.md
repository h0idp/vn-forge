# Adapter Quarantine (`engines/quarantine/`)

When `vn-reverse-engineer` or `vn-extractor` encounters an unknown or proprietary visual novel engine, any newly written extractor/injector adapter **must** be placed in this quarantine directory first.

## Promotion Rules

An adapter in `engines/quarantine/` may only be promoted into the permanent `engines/registry.json` + `src/vn_forge/adapters/` library after passing two gates:

1. **Automated Round-Trip Gate:** Extracting the unmodified source text and re-injecting it without changes must succeed and verify cleanly (zero corrupted tags, zero byte/structural regressions, game boots identically).
2. **Generalization Review:** No hardcoded absolute paths, game-specific titles, or single-title hacks. Parameters (encoding, box limits, archive filenames) must be driven by `meta.json`.

Use the MCP tool `promote_quarantined_adapter` once both checks pass.
