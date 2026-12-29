# Playbook: Proprietary Legacy CP932 Engines (e.g., StackSoftwareSystem)

Distilled engineering lessons from localizing legacy early-2000s Japanese Windows visual novels (such as `StackSoftwareSystem` / `LOST M` builds) into Spanish and English. **Contains zero copyrighted game assets or title text.**

## Common Traits
- Custom compressed archives (e.g., `.cmp` packs containing XML/script tables and raster graphics).
- Hardcoded Shift-JIS (**CP932**) string handling and Win32 GDI/GUI APIs that garble accented Latin characters on Windows code page 1252.
- Placeholder tokens for player name substitution (e.g., `{F0}` / `{F1}` or private-use Unicode code points such as `U+F8F0`/`U+F8F1`).

## Key Localization Traps
1. **Hidden Conditional Branches:** Naive script parsers often skip dialogue inside `<IF>` / conditional blocks or replay scripts. Always cross-check raw archive text counts against extracted TSV/JSON counts and keep a read-vs-skipped log.
2. **Effective Width Calculation:** Player-name tokens count as their *maximum expanded width* (e.g., 6 chars per `{F0}`/`{F1}`), not their literal 4-char tag length. Configure `TagRule.effective_length` in `work/meta.json`.
3. **Spanish Diacritics (`á é í ó ú ü ñ ¿ ¡`):** Legacy CP932 engines either reject these bytes or render them double-width/blank. Two proven fixes:
   - Map unused Shift-JIS byte slots via a `charmap_es.json` (`allowed_charset_file`) + patched font / Win32 hook.
   - Use an x86 Win32 proxy DLL to emulate CP932 and translate native dialogs/menus dynamically.
4. **Rasterized Option Menus:** `OPTION` / `CONFIG` buttons and labels are often baked into custom image formats (e.g., `.CGD`, `.TEXB`). Inventory UI graphics separately from dialogue scripts.
5. **Save/Load Regression Check:** Always test `Q.SAVE` -> advance scene -> `Q.LOAD` in a QA clone after changing script lengths or encoding to verify offsets didn't corrupt save serialization.
6. **Clean-Copy Distribution:** Unify multi-disc assets and ship changes via verified hashes / binary diffs (`patch_manifest.json`) so originals remain strictly read-only.
