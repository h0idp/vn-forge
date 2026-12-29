# License Audit & Project Evaluation

This document explains why `vn-forge` is licensed under **PolyForm Noncommercial License 1.0.0** and summarizes every community project reviewed while designing the architecture.

## Why PolyForm Noncommercial License 1.0.0?

- Allows anyone to **use, copy, modify, and share** `vn-forge` freely for personal, educational, research, and community fan-translation work.
- Requires preserving the author's name (`Jose Francisco Cano Santos (hoid)`) and license notices.
- Explicitly **prohibits commercial use or selling the software/code** without separate written permission.
- Specifically drafted for software code (unlike Creative Commons BY-NC, which recommends against use on code), while remaining 100% compatible with vendored **MIT** (`codex-visual-novel-translation`) and **CC0-1.0** (`game-localization-skill`) files whose original upstream license notices are preserved in `THIRD_PARTY_NOTICES.md`.
- **Zero** `GPL-3.0`, unlicensed, or `NOASSERTION` source code was copied into this repository.

## Detailed Repository Audit

### Vendored Permissive Components (With Attribution)
1. **`9029kazuki/codex-visual-novel-translation` (MIT):**
   - Vendored selectively from `skills/translate-visual-novel/` (the language-agnostic English skill, avoiding duplication of our core Python pipeline): `scripts/audit_font_coverage.py`, `scripts/locate_garbro.ps1`, `font-runtime.md`, `qa-and-release.md`, and `subagent-orchestration.md`. Full MIT license text is included in `THIRD_PARTY_NOTICES.md`.
2. **`higesho/game-localization-skill` (CC0-1.0 / Public Domain):**
   - Vendored to support localization across practically any language: all 15 source notes, all 15 target guides/notes + `_template.md` under `skills/vn-translator/references/locales/`, 5 core engineering references (`encoding-fonts.md`, `investigation.md`, `injection.md`, `testing.md`, `release.md`) under `skills/vn-extractor/references/core/`, and `review.md` under `skills/vn-translator/references/review.md`.

### Conceptual References Only (Zero Code Copied)
3. **`ludoweft` (`https://zeikar.dev/projects/ludoweft/`, license not verified via GitHub API):**
   - Conceptual inspiration for treating deterministic automated QA checks as strict pass/fail gates.
4. **`GalTransl/GalTransl` (GPL-3.0):**
   - Standard batch LLM localization suite. **No code was imported** due to its `GPL-3.0` license. We only adopted the high-level concepts of dynamic per-batch glossary filtering and automated post-translation problem detection in clean-room Python.
5. **`3nginius/RuneTranslatePublic` (No license declared; docs-only):**
   - Closed-source app; public repo holds documentation only. Used solely as a reference checklist for engine coverage, read-vs-skipped reporting, and pre-run token estimation.
6. **`cxx2580/game-mod-translator-skill` (No license declared):**
   - Focused on general game mods (Unity/Unreal/RPG Maker/Minecraft). Reviewed conceptually only; zero code copied.

### Excluded (Real-Time Hook / Overlay Translators)
- **`LycaDragen/tuhua-translator` (`NOASSERTION`)**, **`HIllya51/LunaTranslator`**, and **`leo2august/Shin-Translator`**:
  - These target live hooking/OCR overlays rather than static patch creation. They are excluded from the `vn-forge` pipeline.
  - From the general idea space popularized by `tuhua-translator`, we implemented two clean-room, non-overlay utilities: VNDB Kana API v2 character seeding (`src/vn_forge/vndb.py`) and local fuzzy Translation Memory (`src/vn_forge/tm.py`).

### Distilled Lessons from Prior Local Production (`StackSoftwareSystem` / `LOST M`)
- Language isolation (one target language per session/workspace).
- Mandatory hidden-branch audit (e.g., conditional `<IF>` dialogue blocks missed by naive parsers).
- Effective length budgeting that counts variable tokens at worst-case expanded width.
- Custom charmap / Win32 proxy notes for CP932 legacy engines rendering Western diacritics (`áéíóúüñ¿¡`).
- Pilot slice verification (including `Q.SAVE`/`Q.LOAD` and choice wrapping) before launching full-script translation.
- Optional queue splitting (`main`, `ui`, `mature`) for practical model routing without self-censorship.
