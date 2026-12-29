# Font, Encoding & UI Runtime QA Checklist

Extracting and re-injecting text is only half of visual novel localization. Classic Japanese engines frequently fail silently on Western diacritics and longer UI strings.

## 1. Runtime Glyph Verification

Never assume UTF-8 or CP932 support from static inspection alone. Boot a 5-line pilot patch containing a pangram with every required target glyph:

- **Spanish test string:** `¡Qué extraño pingüino! ¿Año nuevo en Ávila, Écija, Íñigo, Óscar y Úrsula?`
- Verify:
  - No missing-glyph boxes (`□`), tofu, or mojibake.
  - Proper kerning and proportional vs. full-width spacing (watch out for CP932 forcing double-width glyphs).
  - If the engine is locked to CP932 without Latin-1 accents, either map unused Shift-JIS slots via a custom font + `allowed_charset_file` or use a Win32 API proxy DLL.

## 2. Textbox & Choice Overflow

- Measure the maximum characters per line before wrapping breaks out of the textbox or triggers extra unwanted pagination.
- Measure choice/select button width separately (`max_choice_chars`), as choice buttons are usually much narrower than dialogue boxes.

## 3. Menus, Raster Graphics & Executable Strings

- Check `OPTION` / `CONFIG`, `SAVE` / `LOAD`, confirmation dialogs (`Yes / No`), and title screen buttons.
- Note whether menu labels live in:
  - Script files (handled by `scripts.json`)
  - Raster textures (`.png`, `.bmp`, `.tga`, `.cgd`)
  - Hardcoded Win32 resources / `.exe` / `.dll` strings
