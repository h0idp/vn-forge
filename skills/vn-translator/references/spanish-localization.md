# Japanese -> Spanish Localization Quick Sheet (`es-419` / `es-ES`)

> For full sourced rules, Windows code pages, font recommendations, and variant vocabulary tables (`es-ES` vs. `es-419`), also read `locales/source/ja.md`, `locales/target/es/guide.md`, and `locales/target/es/notes.md` (resolved via `get_locale_guides("ja", "es-419")`).

Core guidelines for natural, high-consistency Japanese-to-Spanish visual novel localization.

## 1. Pronoun & Gender Agreement
- Japanese omits grammatical gender and subjects frequently. Always check `dynamic_glossary.characters` for the speaker's and listener's gender before translating adjectives, participles, and nouns (*cansado/cansada*, *listo/lista*, *amigo/amiga*).
- When a character's gender is genuinely ambiguous in the scene and not yet in the glossary, flag the line rather than guessing blindly.

## 2. Register (`tú` vs. `usted`)
- Map Japanese politeness levels (`keigo`, `-desu/-masu`, plain form) to Spanish `usted` vs. `tú` based on the relationship defined in `glossary.json`, **not** mechanically line-by-line.
- Track relationship shifts across the story: if two characters switch from formal to intimate mid-route, reflect that shift deliberately and keep it consistent thereafter.
- For `es-419` (neutral Latin American Spanish), avoid heavy regional slang unless a character intentionally speaks in a dialect (e.g., Kansai-ben).

## 3. Natural Phrasing (Avoiding *Calcos*)
- Avoid robotic Japanese/English calques:
  - *Bad:* "No puede ser ayudado." -> *Good:* "No hay remedio." / "Qué se le va a hacer."
  - *Bad:* "Hacer mi mejor esfuerzo." -> *Good:* "Dar lo mejor de mí." / "Esforzarme al máximo."
  - *Bad:* "Es por eso que..." (overused) -> Vary connectors naturally.
- Keep ellipses (`...`) and em-dashes (`—`) consistent with Spanish typography and engine charmap limits.
- Preserve opening punctuation (`¿`, `¡`) whenever the engine's font/charmap supports them.

## 4. Honorifics & Interjections
- Follow the user's confirmed `honorifics_policy` in `glossary.json` (`keep`, `adapt`, or `omit`) strictly across all batches.
- Adapt Japanese vocal tics and sighs (`えっ`, `あっ`, `ふぅ`, `くっ`) into natural Spanish reactions (`¿Eh?`, `Ah`, `Uf`, `Maldición` / `Agh`) matching the speaker's personality.
