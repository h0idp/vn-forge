"""Automated deterministic QA gates for visual novel translations."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from .schemas import Glossary, ProjectMeta, ScriptDocument
from .locales import get_source_residue_regex

# Hiragana, Katakana, CJK Unified Ideographs
CJK_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]")


def _effective_length(text: str, meta: ProjectMeta) -> int:
    length = len(text)
    for rule in meta.tag_rules:
        if rule.effective_length > 0:
            matches = re.findall(rule.pattern, text)
            for m in matches:
                length += rule.effective_length - len(m)
    return length


def validate_document(
    doc: ScriptDocument,
    meta: ProjectMeta,
    glossary: Glossary | None = None,
    strict_untranslated: bool = False,
) -> dict[str, Any]:
    """Run automated QA gates over a ScriptDocument.

    Checks:
    - Tag / control-code parity (counts match original)
    - Empty translations on translated entries
    - Line & choice length budgets (hard error vs soft warning)
    - Manual newline prohibition (when `meta.allow_manual_newlines` is False)
    - Residual source-script characters (CJK, Hangul, Cyrillic, Arabic, Devanagari, Greek, Hebrew, Thai)
    - Target encoding compatibility (e.g. cp932 / utf-8 / custom charmap)
    - Glossary compliance warnings
    """
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    allowed_chars: set[str] | None = None

    if meta.allowed_charset_file and Path(meta.allowed_charset_file).is_file():
        data = json.loads(Path(meta.allowed_charset_file).read_text(encoding="utf-8"))
        if isinstance(data, list):
            allowed_chars = set(data)
        elif isinstance(data, dict):
            allowed_chars = set(data.keys())

    compiled_rules = [(r.name, re.compile(r.pattern)) for r in meta.tag_rules]
    residue_check = get_source_residue_regex(meta.source_lang, meta.target_lang)

    checked = 0
    for entry in doc.entries:
        if not entry.translation.strip():
            if strict_untranslated or entry.status in ("translated", "reviewed"):
                errors.append(
                    {
                        "id": entry.id,
                        "rule": "empty_translation",
                        "message": "Entry has empty translation.",
                    }
                )
            continue

        checked += 1
        tr = entry.translation

        # 1. Tag / control-code parity
        for rule_name, regex in compiled_rules:
            orig_tags = Counter(regex.findall(entry.original))
            tr_tags = Counter(regex.findall(tr))
            if orig_tags != tr_tags:
                errors.append(
                    {
                        "id": entry.id,
                        "rule": f"tag_mismatch:{rule_name}",
                        "expected": dict(orig_tags),
                        "actual": dict(tr_tags),
                    }
                )

        # 2. Manual newlines
        if not meta.allow_manual_newlines and ("\n" in tr or "\r" in tr or "\t" in tr):
            errors.append(
                {
                    "id": entry.id,
                    "rule": "forbidden_whitespace",
                    "message": "Manual newline or tab not allowed by engine metadata.",
                }
            )

        # 3. Length budget
        eff_len = _effective_length(tr, meta)
        max_len = entry.max_chars or (
            meta.max_choice_chars if entry.entry_type == "choice" else meta.max_line_chars
        )
        if max_len and eff_len > max_len:
            errors.append(
                {
                    "id": entry.id,
                    "rule": "max_length_exceeded",
                    "length": eff_len,
                    "limit": max_len,
                }
            )
        elif meta.warn_line_chars and eff_len > meta.warn_line_chars:
            warnings.append(
                {
                    "id": entry.id,
                    "rule": "warn_length_exceeded",
                    "length": eff_len,
                    "limit": meta.warn_line_chars,
                }
            )

        # 4. Untranslated source-script residue (script-aware across languages)
        if residue_check is not None:
            script_name, script_re = residue_check
            if script_re.search(tr):
                rule_name = "cjk_residue" if script_name == "cjk" else f"source_script_residue:{script_name}"
                errors.append(
                    {
                        "id": entry.id,
                        "rule": rule_name,
                        "message": f"Untranslated {script_name} characters remain in target text.",
                    }
                )

        # 5. Allowed charset / encoding check
        if allowed_chars is not None:
            bad = sorted({ch for ch in tr if ch not in allowed_chars})
            if bad:
                errors.append(
                    {
                        "id": entry.id,
                        "rule": "disallowed_chars",
                        "chars": bad,
                    }
                )
        elif meta.encoding.lower() not in ("utf-8", "utf8", "utf-16", "utf-16-le", "utf-16le"):
            try:
                tr.encode(meta.encoding)
            except UnicodeEncodeError as exc:
                errors.append(
                    {
                        "id": entry.id,
                        "rule": "encoding_error",
                        "encoding": meta.encoding,
                        "message": str(exc),
                    }
                )

        # 6. Glossary term compliance (soft warning)
        if glossary is not None:
            for term in glossary.terms:
                if term.source in entry.original:
                    haystack = tr if term.case_sensitive else tr.lower()
                    needle = term.target if term.case_sensitive else term.target.lower()
                    if needle not in haystack:
                        warnings.append(
                            {
                                "id": entry.id,
                                "rule": "glossary_term_missing",
                                "source": term.source,
                                "expected": term.target,
                            }
                        )

    return {
        "passed": len(errors) == 0,
        "checked_entries": checked,
        "total_entries": len(doc.entries),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors[:100],
        "warnings": warnings[:100],
    }
