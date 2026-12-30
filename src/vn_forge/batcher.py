"""Scene-aware batching, sliding window, deterministic shared prompt prefix, and token estimator."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from .glossary import match_batch_glossary
from .locales import get_text_direction, resolve_locale_guides
from .schemas import Glossary, ProjectMeta, ScriptDocument, ScriptEntry


def estimate_tokens(text: str) -> int:
    """Fast heuristic token estimator across scripts (CJK ~1.3, other non-Latin ~2.0, Latin ~4.0 chars/token)."""
    if not text:
        return 0
    cjk = 0
    other_non_latin = 0
    latin = 0
    for ch in text:
        code = ord(ch)
        if 0x3000 <= code <= 0x9FFF or 0xFF00 <= code <= 0xFFEF:
            cjk += 1
        elif (
            0xAC00 <= code <= 0xD7AF  # Hangul
            or 0x0400 <= code <= 0x04FF  # Cyrillic
            or 0x0590 <= code <= 0x08FF  # Hebrew / Arabic
            or 0x0900 <= code <= 0x0E7F  # Indic / Thai
            or 0x0370 <= code <= 0x03FF  # Greek
        ):
            other_non_latin += 1
        else:
            latin += 1
    return math.ceil(cjk / 1.3 + other_non_latin / 2.0 + latin / 4.0)


def build_shared_prefix(meta: ProjectMeta, glossary: Glossary) -> str:
    """Build a deterministic, cache-friendly system prefix shared across all batches."""
    direction = get_text_direction(meta.target_lang)
    locale_info = resolve_locale_guides(meta.source_lang, meta.target_lang)
    lines = [
        f"# Visual Novel Localization Contract — {meta.title}",
        f"- Source language: {meta.source_lang}",
        f"- Target language: {meta.target_lang} ({glossary.locale_variant})",
        f"- Text direction: {direction.upper()}",
        f"- Honorifics policy: {glossary.honorifics_policy}",
        f"- Fiction policy: {glossary.fiction_policy}",
        "",
        "## Technical Constraints",
        f"- Target encoding: {meta.encoding}",
        f"- Allow manual newlines: {meta.allow_manual_newlines}",
    ]
    if direction == "rtl":
        lines.append("- RTL layout: preserve logical character order (NFC) and avoid manual reversal.")
    if locale_info["target_guide_exists"]:
        lines.append(
            f"- Follow bundled locale guides: source=`{locale_info['resolved_source_code']}`, "
            f"target=`{locale_info['resolved_target_code']}`."
        )
    if meta.max_line_chars:
        lines.append(f"- Hard max line length: {meta.max_line_chars} characters")
    if meta.warn_line_chars:
        lines.append(f"- Soft warning line length: {meta.warn_line_chars} characters")
    if meta.max_choice_chars:
        lines.append(f"- Max choice/option length: {meta.max_choice_chars} characters")

    if meta.tag_rules:
        lines.append("- Preserve these inline control tags verbatim (count and order):")
        for rule in meta.tag_rules:
            lines.append(f"  - `{rule.name}`: regex `{rule.pattern}`")

    if glossary.style_notes:
        lines.append("")
        lines.append("## Style Notes")
        for note in glossary.style_notes:
            lines.append(f"- {note}")

    lines.extend(
        [
            "",
            "## Output Format",
            "Return a JSON array of objects: `[{\"id\": \"...\", \"translation\": \"...\", \"flag\": false, \"flag_reason\": \"\"}]`.",
            "Set `flag: true` ONLY when a line contains an untranslatable pun, ambiguous gender, or missing visual context.",
        ]
    )
    return "\n".join(lines)


def plan_batches(
    doc: ScriptDocument,
    meta: ProjectMeta,
    glossary: Glossary,
    output_dir: str | Path,
    batch_size: int = 40,
    sliding_window: int = 6,
    queue: str | None = None,
) -> dict[str, Any]:
    """Split pending entries into scene-coherent batches with sliding window & dynamic glossary."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    shared_prefix = build_shared_prefix(meta, glossary)
    (out / "shared_prefix.md").write_text(shared_prefix, encoding="utf-8")

    # Group by (file, scene) while preserving original order
    grouped: list[tuple[str, list[ScriptEntry]]] = []
    scene_map: dict[tuple[str, str], list[ScriptEntry]] = {}
    for entry in doc.entries:
        if queue is not None and entry.queue != queue:
            continue
        key = (entry.file, entry.scene)
        if key not in scene_map:
            scene_map[key] = []
            grouped.append((f"{entry.file}::{entry.scene}", scene_map[key]))
        scene_map[key].append(entry)

    batches_meta: list[dict[str, Any]] = []
    total_pending = 0
    total_input_tokens = 0
    batch_idx = 0

    for scene_label, scene_entries in grouped:
        pending_indices = [
            i for i, e in enumerate(scene_entries) if e.status == "pending"
        ]
        if not pending_indices:
            continue

        for start in range(0, len(pending_indices), batch_size):
            chunk_positions = pending_indices[start : start + batch_size]
            chunk_entries = [scene_entries[i] for i in chunk_positions]
            first_pos = chunk_positions[0]

            # Sliding window context: preceding lines in the same scene
            ctx_slice = scene_entries[max(0, first_pos - sliding_window) : first_pos]
            context_lines = [
                {
                    "id": e.id,
                    "speaker": e.speaker,
                    "original": e.original,
                    "translation": e.translation,
                }
                for e in ctx_slice
            ]

            dyn_glossary = match_batch_glossary(glossary, chunk_entries)
            batch_idx += 1
            batch_id = f"batch_{batch_idx:04d}"

            payload = {
                "batch_id": batch_id,
                "scene": scene_label,
                "context_window": context_lines,
                "dynamic_glossary": {
                    "characters": [c.model_dump() for c in dyn_glossary["characters"]],
                    "terms": [t.model_dump() for t in dyn_glossary["terms"]],
                },
                "items": [
                    {
                        "id": e.id,
                        "speaker": e.speaker,
                        "entry_type": e.entry_type,
                        "original": e.original,
                        "tokens": e.tokens,
                        "max_chars": e.max_chars or meta.max_line_chars,
                    }
                    for e in chunk_entries
                ],
            }

            batch_file = out / f"{batch_id}.json"
            raw_json = json.dumps(payload, indent=2, ensure_ascii=False)
            batch_file.write_text(raw_json, encoding="utf-8")

            tok = estimate_tokens(raw_json)
            total_pending += len(chunk_entries)
            total_input_tokens += tok
            batches_meta.append(
                {
                    "batch_id": batch_id,
                    "file": str(batch_file),
                    "scene": scene_label,
                    "count": len(chunk_entries),
                    "estimated_tokens": tok,
                }
            )

    prefix_tokens = estimate_tokens(shared_prefix)
    summary = {
        "batch_count": len(batches_meta),
        "total_pending_lines": total_pending,
        "shared_prefix_tokens": prefix_tokens,
        "estimated_payload_tokens": total_input_tokens,
        "estimated_total_input_tokens": prefix_tokens + total_input_tokens,
        "batches": batches_meta,
    }
    (out / "batch_plan.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary


def merge_batch_results(
    doc: ScriptDocument,
    results: list[dict[str, Any]],
) -> dict[str, Any]:
    """Merge translated batch JSON items back into `ScriptDocument`."""
    index = {e.id: e for e in doc.entries}
    merged = 0
    flagged = 0
    missing_ids: list[str] = []

    for item in results:
        entry_id = str(item.get("id", ""))
        entry = index.get(entry_id)
        if entry is None:
            missing_ids.append(entry_id)
            continue
        translation = str(item.get("translation", ""))
        entry.translation = translation
        if item.get("flag"):
            entry.status = "flagged"
            entry.notes = str(item.get("flag_reason", "Flagged by translator"))
            flagged += 1
        elif translation.strip():
            entry.status = "translated"
        merged += 1

    return {
        "merged": merged,
        "flagged": flagged,
        "missing_ids": missing_ids,
    }


def refresh_batch_context(
    batch_path: str | Path,
    doc: ScriptDocument,
) -> dict[str, Any]:
    """Hydrate `context_window[*].translation` in an existing batch file from live `ScriptDocument`."""
    path = Path(batch_path)
    if not path.is_file():
        return {"batch_path": str(path), "updated_context_lines": 0, "total_context_lines": 0}

    payload = json.loads(path.read_text(encoding="utf-8"))
    ctx = payload.get("context_window") or []
    if not ctx:
        return {"batch_path": str(path), "updated_context_lines": 0, "total_context_lines": 0}

    translations = {e.id: e.translation for e in doc.entries if e.translation}
    updated = 0
    for ctx_item in ctx:
        cid = str(ctx_item.get("id", ""))
        live_tr = translations.get(cid, "")
        if live_tr and ctx_item.get("translation") != live_tr:
            ctx_item["translation"] = live_tr
            updated += 1

    if updated > 0:
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "batch_path": str(path),
        "updated_context_lines": updated,
        "total_context_lines": len(ctx),
    }


def refresh_next_pending_batch_context(
    work_dir: str | Path,
    doc: ScriptDocument,
    completed_batches: list[str],
) -> dict[str, Any] | None:
    """Refresh `context_window` on the next pending batch in `work/batches/batch_plan.json`."""
    wdir = Path(work_dir)
    plan_path = wdir / "batches" / "batch_plan.json"
    if not plan_path.is_file():
        return None
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    done = set(completed_batches)
    for b in plan.get("batches", []):
        bid = b.get("batch_id")
        if bid and bid not in done:
            bpath = wdir / "batches" / f"{bid}.json"
            info = refresh_batch_context(bpath, doc)
            info["batch_id"] = bid
            return info
    return None
