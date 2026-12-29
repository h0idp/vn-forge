"""Glossary persistence and dynamic per-batch term/character filtering."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from .schemas import CharacterEntry, Glossary, ScriptEntry, TermEntry


def load_glossary(path: str | Path) -> Glossary:
    return Glossary.model_validate_json(Path(path).read_text(encoding="utf-8"))


def save_glossary(glossary: Glossary, path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(glossary.model_dump_json(indent=2), encoding="utf-8")
    return out


def match_batch_glossary(
    glossary: Glossary,
    entries: Iterable[ScriptEntry],
) -> dict[str, list]:
    """Return ONLY the characters and terms that actually appear in `entries`.

    Keeping the dynamic glossary lean improves LLM adherence and saves prompt tokens.
    """
    entry_list = list(entries)
    combined_text = "\n".join(
        f"{e.speaker or ''}\n{e.original}" for e in entry_list
    )
    combined_lower = combined_text.lower()

    matched_chars: list[CharacterEntry] = []
    for ch in glossary.characters:
        if (
            ch.source_name in combined_text
            or ch.target_name.lower() in combined_lower
            or any(
                (e.speaker or "") in (ch.source_name, ch.target_name)
                for e in entry_list
            )
        ):
            matched_chars.append(ch)

    matched_terms: list[TermEntry] = []
    for term in glossary.terms:
        if term.case_sensitive:
            if term.source in combined_text:
                matched_terms.append(term)
        else:
            if term.source.lower() in combined_lower:
                matched_terms.append(term)

    return {
        "characters": matched_chars,
        "terms": matched_terms,
    }
