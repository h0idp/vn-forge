"""Local Translation Memory (TM) with exact/fuzzy matching and duplicate prefill."""

from __future__ import annotations

import json
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from .schemas import ScriptDocument


class TranslationMemory:
    """Lightweight JSON-backed Translation Memory for consistent reuse across scenes and UI."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.entries: dict[str, str] = {}
        if self.path.is_file():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.entries = {str(k): str(v) for k, v in data.items()}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self.entries, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def add(self, source: str, target: str) -> None:
        if source.strip() and target.strip():
            self.entries[source] = target

    def ingest_document(self, doc: ScriptDocument) -> int:
        added = 0
        for entry in doc.entries:
            if entry.translation.strip() and entry.status in ("translated", "reviewed"):
                if entry.original not in self.entries:
                    added += 1
                self.entries[entry.original] = entry.translation
        return added

    def lookup_exact(self, source: str) -> str | None:
        return self.entries.get(source)

    def lookup_fuzzy(self, source: str, min_ratio: float = 0.88, limit: int = 3) -> list[dict[str, Any]]:
        if not source.strip() or not self.entries:
            return []
        matches: list[dict[str, Any]] = []
        for k, v in self.entries.items():
            if abs(len(k) - len(source)) > max(8, int(len(source) * 0.35)):
                continue
            ratio = SequenceMatcher(None, source, k).ratio()
            if ratio >= min_ratio:
                matches.append({"source": k, "target": v, "ratio": round(ratio, 3)})
        matches.sort(key=lambda m: m["ratio"], reverse=True)
        return matches[:limit]


def prefill_duplicates(
    doc: ScriptDocument,
    tm: TranslationMemory | None = None,
) -> dict[str, int]:
    """Prefill pending lines using exact matches from already-translated lines or TM."""
    known: dict[str, str] = {}
    if tm is not None:
        known.update(tm.entries)

    for entry in doc.entries:
        if entry.translation.strip() and entry.status in ("translated", "reviewed"):
            known.setdefault(entry.original, entry.translation)

    prefilled = 0
    for entry in doc.entries:
        if entry.status == "pending" and not entry.translation.strip():
            hit = known.get(entry.original)
            if hit:
                entry.translation = hit
                entry.status = "prefilled"
                prefilled += 1

    return {
        "prefilled": prefilled,
        "known_pool_size": len(known),
    }
