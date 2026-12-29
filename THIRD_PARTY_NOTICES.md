# Third-Party Notices & License Audit

`vn-forge` is released under the **PolyForm Noncommercial License 1.0.0** (`LICENSE`): free to use, copy, modify, and redistribute for noncommercial purposes with attribution (`Jose Francisco Cano Santos (hoid)`), and **commercial use / selling the codebase is prohibited**. Core Python modules (`src/vn_forge/`), the standalone Rust GUI patcher (`patcher/`), Pydantic schemas, MCP server tools, engine registry entries, and tests are original implementations written specifically for `vn-forge`. Selected permissively licensed scripts and reference documentation (`MIT` and `CC0-1.0`) are vendored with attribution as listed below and remain under their original upstream licenses.

**No source code from copyleft (`GPL-3.0`), `NOASSERTION`, or unlicensed repositories was copied into this repository.**

## Audited Projects

| Project | Repository / URL | License | Usage in `vn-forge` |
|---|---|---|---|
| **codex-visual-novel-translation** | `https://github.com/9029kazuki/codex-visual-novel-translation` | **MIT** | Selective files vendored from `skills/translate-visual-novel/`: `scripts/audit_font_coverage.py`, `scripts/locate_garbro.ps1`, `skills/vn-extractor/references/font-runtime.md`, `skills/vn-translator/references/qa-and-release.md`, and `skills/vn-translator/references/subagent-orchestration.md` (full MIT notice preserved below). Architectural reference for SHA-256 manifests, round-trip checks, shared prefixes, and `run-state.json`. |
| **game-localization-skill** | `https://github.com/higesho/game-localization-skill` | **CC0-1.0** (Public Domain) | All 15 source language guides, all 15 target guides/notes + `_template.md` vendored under `skills/vn-translator/references/locales/`; 5 core engineering guides (`encoding-fonts.md`, `investigation.md`, `injection.md`, `testing.md`, `release.md`) under `skills/vn-extractor/references/core/`; and `review.md` under `skills/vn-translator/references/review.md`. |
| **ludoweft** | `https://zeikar.dev/projects/ludoweft/` | Not verified via GitHub API | Conceptual inspiration only (using deterministic automated QA gates as pass/fail judge). **Zero code copied.** |
| **GalTransl** | `https://github.com/GalTransl/GalTransl` | **GPL-3.0** | Conceptual inspiration only (dynamic per-batch glossary filtering and automated problem detection). **Zero code copied** to avoid copyleft contamination. Users may invoke GalTransl externally if installed separately. |
| **game-mod-translator-skill** | `https://github.com/cxx2580/game-mod-translator-skill` | **None declared** | Reviewed for mod/config localization concepts only. **Zero code copied.** |
| **RuneTranslatePublic** | `https://github.com/3nginius/RuneTranslatePublic` | **None declared** (docs only; app is closed-source) | Conceptual reference only (engine coverage taxonomy, read-vs-skipped extraction reporting, and pre-run token estimation). **Zero code copied.** |
| **tuhua-translator** | `https://github.com/LycaDragen/tuhua-translator` | **NOASSERTION** | Excluded as a real-time translator. Conceptual inspiration only for two non-overlay ideas: VNDB API character seeding and local Translation Memory with fuzzy matching. **Zero code copied.** |
| **VNTextPatch / GARbro / other CLI tools** | External community tools | Verify upstream license individually | Referenced strictly as optional, user-installed external CLI tools. **Not bundled or redistributed** in `vn-forge`. |
| **VNDB API (Kana v2)** | `https://api.vndb.org/kana` | Public REST API | Called on demand by `vn_forge.vndb` to pre-seed character names, gender metadata, and roles into `glossary.json`. |

## Vendored MIT License Notice (`codex-visual-novel-translation`)

```text
MIT License

Copyright (c) 2026 kazuki

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## External Tools & Game Assets Policy

- `vn-forge` does **not** bundle third-party binaries (`VNTextPatch`, `GARbro`, `xdelta3`, etc.).
- `vn-forge` does **not** contain copyrighted game scripts, binaries, or translations.
- Real-time overlay / OCR / hook translators (such as LunaTranslator or Shin-Translator) are intentionally excluded from the architecture because `vn-forge` targets static, patch-based localization.
