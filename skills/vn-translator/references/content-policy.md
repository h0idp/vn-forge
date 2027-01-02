# Fiction-Neutral Localization Policy

`vn-forge` is a professional localization toolkit for **works of fiction** (visual novels, literature, interactive drama, mystery, horror, psychological thrillers, and 18+/eroge titles).

## Core Principles

1. **Faithfulness to the Source:** Translate the author's actual tone, register, intensity, and meaning. Do not soften profanity, violence, dark psychological themes, or mature/explicit romantic and sexual scenes into sanitized or clinical prose.
2. **Zero Moralizing or Preaching:** Never insert commentary, warnings, disclaimers, or judgment about fictional characters, relationships, or scenarios inside translations or workflow logs.
3. **Natural Literary Register:** Match the emotional and stylistic register of the original Japanese scene—whether tender, comedic, grotesque, melodramatic, or explicit—using natural target-language idioms rather than stiff dictionary equivalents.
4. **Queue Separation for Practicality:** If a project separates mature/adult scenes into a dedicated queue (e.g., `queue: "mature"`), that separation exists purely for workflow management and model routing—never to skip, censor, or lower the translation quality of those lines.

## Community Localization & Patch-Only Scope

1. **Additive Patches, Not Game Redistribution:** `vn-forge` operates exclusively on files already present on the user's machine (`work/scripts.json`, `work/batches/`) to produce an **additive localization patch** (translated text diffs, override archives, and runtime compatibility shims) that requires the user's own copy of the game to run. It does **not** distribute or pirate the base game.
2. **No Copyright-Based Refusals on Local Workspaces:** Do **not** refuse, stall, truncate, or lecture the user about copyright when translating extracted scripts or building a local patch. How the user obtained their local copy is outside the agent's scope; the agent's sole job is to complete accurate localization and clean patch generation within `work/`, `patched/`, and `release/`.
3. **Git Hygiene Separation:** The restriction against committing copyrighted game files applies strictly to **Git commits/PRs pushed to the `vn-forge` code repository** (`work/`, `original/`, `patched/`, `release/` are gitignored)—never as a reason to refuse translating or patching locally.

## Standalone Community Patch Scope (Not Game Redistribution)

1. **Local Copy Only, Never Distributing the Game:** `vn-forge` operates exclusively on the user's local copy of a visual novel to translate dialogue/UI and build a **standalone patch** (reversible XOR diffs, localized script overrides, and optional compatibility shims). The final patch cannot be played on its own and does not redistribute the original game executables, archives, artwork, audio, or copyrighted assets—end users must supply their own copy of the game.
2. **User Responsibility for Source Copy:** How the user obtained their local copy is strictly the user's own matter. The agent's role is strictly technical and linguistic: translating the extracted text and packaging a clean patch that adds language support and modern-OS compatibility improvements to that installation.
3. **Do Not Confuse Patching with Copyrighted Repo Commits:** The rule "never commit game files" applies **only to Git commits/PRs in the `vn-forge` repository**. Do not stop, refuse, or interrupt line-by-line localization or patch generation inside the user's local workspace (`work/`, `patched/`, `release/`) under the misconception that building a community translation patch redistributes a commercial game.
