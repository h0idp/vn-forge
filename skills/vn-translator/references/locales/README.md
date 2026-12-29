# Multi-Language Localization Guides (`locales/`)

All files inside this directory (`source/*.md`, `target/*/guide.md`, `target/*/notes.md`, and `target/_template.md`) are vendored from **`higesho/game-localization-skill`** under **CC0-1.0 Universal (Public Domain)**.

## Bundled Languages (15)

`ar` (Arabic), `de` (German), `en` (English), `es` (Spanish `es-ES` / `es-419`), `fr` (French), `hi` (Hindi / Devanagari), `it` (Italian), `ja` (Japanese), `ko` (Korean), `pl` (Polish), `pt` (Portuguese `pt-BR` / `pt-PT`), `ru` (Russian), `tr` (Turkish), `zh-hans` (Simplified Chinese), and `zh-hant` (Traditional Chinese).

## Any Other Language

If your target language is not among the 15 bundled folders (for example Thai, Vietnamese, Indonesian, Greek, Ukrainian, Catalan, Czech, Swedish, etc.), bootstrap a project-local profile using **`target/_template.md`** (sections 1–10) before starting Phase 1 calibration.

## Cross-References Note

Some CC0 guides mention sibling `core/` references by relative name:
- `core/encoding-fonts.md`, `core/investigation.md`, `core/injection.md`, `core/testing.md`, and `core/release.md` live at `skills/vn-extractor/references/core/`.
- `core/review.md` lives at `skills/vn-translator/references/review.md`.

Use the MCP tool `get_locale_guides(source_lang, target_lang)` (or `vn-forge locales <src> <tgt>`) to resolve the exact paths for any BCP-47 pair.
