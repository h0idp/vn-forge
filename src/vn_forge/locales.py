"""Locale resolution, script metadata, and source-residue regexes for any language pair."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

LOCALES_DIR = (
    Path(__file__).resolve().parents[2]
    / "skills"
    / "vn-translator"
    / "references"
    / "locales"
)

BUNDLED_LOCALES: tuple[str, ...] = (
    "ar",
    "de",
    "en",
    "es",
    "fr",
    "hi",
    "it",
    "ja",
    "ko",
    "pl",
    "pt",
    "ru",
    "tr",
    "zh-hans",
    "zh-hant",
)

# Map BCP-47 primary subtags / common variants to bundled guide codes
_ALIAS_MAP: dict[str, str] = {
    "zh": "zh-hans",
    "zh-cn": "zh-hans",
    "zh-sg": "zh-hans",
    "zh-hans": "zh-hans",
    "zh-tw": "zh-hant",
    "zh-hk": "zh-hant",
    "zh-mo": "zh-hant",
    "zh-hant": "zh-hant",
    "pt-br": "pt",
    "pt-pt": "pt",
    "es-es": "es",
    "es-419": "es",
    "es-mx": "es",
    "es-ar": "es",
    "es-do": "es",
    "ja-jp": "ja",
    "ko-kr": "ko",
    "en-us": "en",
    "en-gb": "en",
    "ar-sa": "ar",
    "ar-eg": "ar",
    "hi-in": "hi",
    "ru-ru": "ru",
    "tr-tr": "tr",
    "pl-pl": "pl",
    "de-de": "de",
    "fr-fr": "fr",
    "it-it": "it",
}

RTL_PREFIXES: tuple[str, ...] = ("ar", "he", "iw", "fa", "ur", "ps", "sd", "yi")

# Primary writing-system regexes for residual untranslated source detection
SCRIPT_PATTERNS: dict[str, re.Pattern[str]] = {
    "ja_kana": re.compile(r"[\u3040-\u309f\u30a0-\u30ff]"),
    "cjk": re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]"),
    "han": re.compile(r"[\u4e00-\u9fff]"),
    "hangul": re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]"),
    "cyrillic": re.compile(r"[\u0400-\u04ff]"),
    "arabic": re.compile(r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]"),
    "devanagari": re.compile(r"[\u0900-\u097f]"),
    "hebrew": re.compile(r"[\u0590-\u05ff]"),
    "greek": re.compile(r"[\u0370-\u03ff]"),
    "thai": re.compile(r"[\u0e00-\u0e7f]"),
}

_LANG_SCRIPT_FAMILY: dict[str, str] = {
    "ja": "cjk_ja",
    "zh-hans": "han",
    "zh-hant": "han",
    "zh": "han",
    "ko": "hangul",
    "ar": "arabic",
    "fa": "arabic",
    "ur": "arabic",
    "he": "hebrew",
    "iw": "hebrew",
    "hi": "devanagari",
    "mr": "devanagari",
    "ne": "devanagari",
    "ru": "cyrillic",
    "uk": "cyrillic",
    "bg": "cyrillic",
    "sr": "cyrillic",
    "be": "cyrillic",
    "mk": "cyrillic",
    "el": "greek",
    "th": "thai",
}


def normalize_locale_code(tag: str) -> str:
    """Normalize a BCP-47 locale tag (e.g. `es-419`, `zh-TW`, `ja_JP`) to a bundled guide code."""
    cleaned = tag.strip().lower().replace("_", "-")
    if cleaned in _ALIAS_MAP:
        return _ALIAS_MAP[cleaned]
    if cleaned in BUNDLED_LOCALES:
        return cleaned
    primary = cleaned.split("-", 1)[0]
    if primary in _ALIAS_MAP:
        return _ALIAS_MAP[primary]
    return primary


def get_text_direction(tag: str) -> str:
    """Return `'rtl'` for right-to-left languages or `'ltr'` otherwise."""
    primary = tag.strip().lower().replace("_", "-").split("-", 1)[0]
    return "rtl" if primary in RTL_PREFIXES else "ltr"


def _script_family(tag: str) -> str:
    norm = normalize_locale_code(tag)
    if norm in _LANG_SCRIPT_FAMILY:
        return _LANG_SCRIPT_FAMILY[norm]
    primary = tag.strip().lower().replace("_", "-").split("-", 1)[0]
    return _LANG_SCRIPT_FAMILY.get(primary, "latin")


def get_source_residue_regex(source_lang: str, target_lang: str) -> tuple[str, re.Pattern[str]] | None:
    """Return `(script_name, regex)` for untranslated source-script residue checks.

    Returns `None` when source and target share the same writing system
    (e.g. English -> Spanish, Russian -> Ukrainian). Handles Japanese <-> Chinese
    smartly by checking kana only rather than shared Han ideographs.
    """
    src_fam = _script_family(source_lang)
    tgt_fam = _script_family(target_lang)

    if src_fam == tgt_fam or src_fam == "latin":
        return None
    if src_fam == "cjk_ja":
        if tgt_fam == "han":
            return ("ja_kana", SCRIPT_PATTERNS["ja_kana"])
        if tgt_fam == "hangul":
            return ("cjk", SCRIPT_PATTERNS["cjk"])
        return ("cjk", SCRIPT_PATTERNS["cjk"])
    if src_fam == "han" and tgt_fam == "cjk_ja":
        return None
    if src_fam in SCRIPT_PATTERNS:
        return (src_fam, SCRIPT_PATTERNS[src_fam])
    return None


def resolve_locale_guides(
    source_lang: str,
    target_lang: str,
    locales_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Resolve source notes and target guide/notes paths for any language pair."""
    base = Path(locales_dir) if locales_dir else LOCALES_DIR
    src_code = normalize_locale_code(source_lang)
    tgt_code = normalize_locale_code(target_lang)

    src_path = base / "source" / f"{src_code}.md"
    tgt_guide = base / "target" / tgt_code / "guide.md"
    tgt_notes = base / "target" / tgt_code / "notes.md"
    template_path = base / "target" / "_template.md"

    return {
        "source_lang": source_lang,
        "target_lang": target_lang,
        "resolved_source_code": src_code,
        "resolved_target_code": tgt_code,
        "source_script": _script_family(source_lang),
        "target_script": _script_family(target_lang),
        "target_direction": get_text_direction(target_lang),
        "source_guide_exists": src_path.is_file(),
        "source_guide_path": str(src_path) if src_path.is_file() else None,
        "target_guide_exists": tgt_guide.is_file(),
        "target_guide_path": str(tgt_guide) if tgt_guide.is_file() else None,
        "target_notes_path": str(tgt_notes) if tgt_notes.is_file() else None,
        "target_template_path": str(template_path) if template_path.is_file() else None,
        "bundled_locales": list(BUNDLED_LOCALES),
        "fallback_note": (
            None
            if tgt_guide.is_file()
            else (
                f"No pre-bundled target guide for '{target_lang}'. "
                "Create a project-specific target profile using target_template_path "
                "(sections 1-10: scope, encoding, fonts, layout, register, runtime text, "
                "conventions, lints, drawn-text checks, release checklist)."
            )
        ),
    }
