"""Tests for multi-language locale resolution, script-aware QA, RTL batching, and font cmap audit."""

from __future__ import annotations

import struct
from pathlib import Path

from vn_forge import mcp_server
from vn_forge.batcher import build_shared_prefix, estimate_tokens
from vn_forge.locales import (
    BUNDLED_LOCALES,
    get_source_residue_regex,
    get_text_direction,
    normalize_locale_code,
    resolve_locale_guides,
)
from vn_forge.schemas import Glossary, ProjectMeta, ScriptDocument, ScriptEntry
from vn_forge.validator import validate_document


def _build_minimal_ttf(codepoints: list[int]) -> bytes:
    """Construct a minimal valid SFNT file containing a Unicode cmap format 4 subtable."""
    cps = sorted(set(c for c in codepoints if 0 <= c <= 0xFFFE))
    # Build contiguous segments
    segments: list[tuple[int, int]] = []
    for cp in cps:
        if segments and cp == segments[-1][1] + 1:
            segments[-1] = (segments[-1][0], cp)
        else:
            segments.append((cp, cp))
    segments.append((0xFFFF, 0xFFFF))

    seg_count = len(segments)
    end_codes = b"".join(struct.pack(">H", s[1]) for s in segments)
    start_codes = b"".join(struct.pack(">H", s[0]) for s in segments)
    # Simple delta mapping: glyph 0 for 0xFFFF, glyph id >= 1 for real codepoints
    deltas = []
    next_gid = 1
    for start, end in segments:
        if start == 0xFFFF:
            deltas.append(1)  # (0xFFFF + 1) & 0xFFFF == 0
        else:
            delta = (next_gid - start) & 0xFFFF
            deltas.append(delta)
            next_gid += (end - start + 1)
    id_deltas = b"".join(struct.pack(">H", d) for d in deltas)
    id_range_offsets = b"\x00\x00" * seg_count

    subtable_len = 16 + seg_count * 8
    search_range = 2 * (1 << (seg_count.bit_length() - 1))
    entry_selector = seg_count.bit_length() - 1
    range_shift = 2 * seg_count - search_range
    cmap_fmt4 = (
        struct.pack(
            ">HHHHHHH",
            4,
            subtable_len,
            0,
            seg_count * 2,
            search_range,
            entry_selector,
            range_shift,
        )
        + end_codes
        + struct.pack(">H", 0)
        + start_codes
        + id_deltas
        + id_range_offsets
    )
    # cmap header: version=0, numTables=1; encodingRecord: platform=3, encoding=1, offset=12
    cmap_table = struct.pack(">HH", 0, 1) + struct.pack(">HHI", 3, 1, 12) + cmap_fmt4

    # SFNT offset table (1 table: cmap) + directory entry
    header_size = 12 + 16
    offset_table = struct.pack(">IHHHH", 0x00010000, 1, 16, 0, 0)
    directory = struct.pack(">4sIII", b"cmap", 0, header_size, len(cmap_table))
    return offset_table + directory + cmap_table


def test_normalize_and_direction() -> None:
    assert normalize_locale_code("es-419") == "es"
    assert normalize_locale_code("es_DO") == "es"
    assert normalize_locale_code("zh-TW") == "zh-hant"
    assert normalize_locale_code("zh-CN") == "zh-hans"
    assert normalize_locale_code("pt-BR") == "pt"
    assert normalize_locale_code("ja_JP") == "ja"
    assert normalize_locale_code("vi-VN") == "vi"

    assert get_text_direction("ar") == "rtl"
    assert get_text_direction("ar-SA") == "rtl"
    assert get_text_direction("he") == "rtl"
    assert get_text_direction("fa-IR") == "rtl"
    assert get_text_direction("es-419") == "ltr"
    assert get_text_direction("ja") == "ltr"


def test_all_15_bundled_locales_exist_on_disk() -> None:
    assert len(BUNDLED_LOCALES) == 15
    for code in BUNDLED_LOCALES:
        info = resolve_locale_guides("ja", code)
        assert info["source_guide_exists"] is True, f"missing source ja guide"
        assert info["target_guide_exists"] is True, f"missing target guide for {code}"
        assert info["target_notes_path"] is not None, f"missing target notes for {code}"
        assert Path(info["target_guide_path"]).is_file()
        assert Path(info["target_notes_path"]).is_file()

        src_info = resolve_locale_guides(code, "en")
        assert src_info["source_guide_exists"] is True, f"missing source guide for {code}"


def test_unbundled_locale_falls_back_to_template() -> None:
    info = resolve_locale_guides("ja", "vi-VN")
    assert info["resolved_target_code"] == "vi"
    assert info["target_guide_exists"] is False
    assert info["target_template_path"] is not None
    assert Path(info["target_template_path"]).is_file()
    assert info["fallback_note"] is not None


def test_source_residue_regex_script_awareness() -> None:
    assert get_source_residue_regex("en", "es-419") is None
    assert get_source_residue_regex("zh-hans", "ja") is None
    assert get_source_residue_regex("ja", "es-419")[0] == "cjk"
    assert get_source_residue_regex("ja", "zh-hans")[0] == "ja_kana"
    assert get_source_residue_regex("ru", "en")[0] == "cyrillic"
    assert get_source_residue_regex("ar", "fr")[0] == "arabic"
    assert get_source_residue_regex("hi", "en")[0] == "devanagari"
    assert get_source_residue_regex("ko", "es")[0] == "hangul"
    assert get_source_residue_regex("el", "en")[0] == "greek"
    assert get_source_residue_regex("th", "en")[0] == "thai"


def test_validator_multi_script_residue() -> None:
    # Russian -> Spanish flags Cyrillic residue
    ru_meta = ProjectMeta(
        project_id="ru-demo",
        title="RU Demo",
        source_dir="/tmp",
        engine_id="renpy",
        adapter="builtin:renpy",
        source_lang="ru",
        target_lang="es-419",
    )
    ru_doc = ScriptDocument(
        project_id="ru-demo",
        engine_id="renpy",
        source_lang="ru",
        target_lang="es-419",
        entries=[
            ScriptEntry(
                id="R1",
                file="s.rpy",
                original="Привет",
                translation="Hola Привет",
                status="translated",
            )
        ],
    )
    ru_res = validate_document(ru_doc, ru_meta)
    assert ru_res["passed"] is False
    assert ru_res["errors"][0]["rule"] == "source_script_residue:cyrillic"

    # Japanese -> Simplified Chinese permits Hanzi, flags Hiragana/Katakana
    zh_meta = ProjectMeta(
        project_id="zh-demo",
        title="ZH Demo",
        source_dir="/tmp",
        engine_id="renpy",
        adapter="builtin:renpy",
        source_lang="ja",
        target_lang="zh-hans",
    )
    zh_doc_ok = ScriptDocument(
        project_id="zh-demo",
        engine_id="renpy",
        source_lang="ja",
        target_lang="zh-hans",
        entries=[
            ScriptEntry(
                id="Z1",
                file="s.rpy",
                original="おはよう、先生。",
                translation="早上好，老师。",
                status="translated",
            )
        ],
    )
    assert validate_document(zh_doc_ok, zh_meta)["passed"] is True

    zh_doc_bad = ScriptDocument(
        project_id="zh-demo",
        engine_id="renpy",
        source_lang="ja",
        target_lang="zh-hans",
        entries=[
            ScriptEntry(
                id="Z2",
                file="s.rpy",
                original="おはよう",
                translation="早上好 おはよう",
                status="translated",
            )
        ],
    )
    zh_bad_res = validate_document(zh_doc_bad, zh_meta)
    assert zh_bad_res["passed"] is False
    assert zh_bad_res["errors"][0]["rule"] == "source_script_residue:ja_kana"

    # English -> Spanish skips script-residue check
    en_meta = ProjectMeta(
        project_id="en-demo",
        title="EN Demo",
        source_dir="/tmp",
        engine_id="renpy",
        adapter="builtin:renpy",
        source_lang="en",
        target_lang="es-419",
    )
    en_doc = ScriptDocument(
        project_id="en-demo",
        engine_id="renpy",
        source_lang="en",
        target_lang="es-419",
        entries=[
            ScriptEntry(
                id="E1",
                file="s.rpy",
                original="Hello",
                translation="Hola",
                status="translated",
            )
        ],
    )
    assert validate_document(en_doc, en_meta)["passed"] is True


def test_batcher_rtl_prefix_and_token_estimation() -> None:
    meta = ProjectMeta(
        project_id="ar-demo",
        title="AR Demo",
        source_dir="/tmp",
        engine_id="renpy",
        adapter="builtin:renpy",
        source_lang="en",
        target_lang="ar",
    )
    glossary = Glossary(project_id="ar-demo", target_lang="ar", locale_variant="MSA")
    prefix = build_shared_prefix(meta, glossary)
    assert "- Text direction: RTL" in prefix
    assert "preserve logical character order (NFC)" in prefix
    assert "target=`ar`" in prefix

    # Arabic/Cyrillic should estimate more tokens per char than plain ASCII Latin
    assert estimate_tokens("مرحبا بالعالم") > estimate_tokens("hello world!!")
    assert estimate_tokens("Привет всем!!") > estimate_tokens("hello world!!")


def test_mcp_locale_guides_and_font_audit_tool(tmp_path: Path) -> None:
    guides = mcp_server.get_locale_guides("ja", "es-419")
    assert guides["resolved_target_code"] == "es"
    assert guides["target_guide_exists"] is True

    work = tmp_path / "work"
    work.mkdir()
    doc = ScriptDocument(
        project_id="font-demo",
        engine_id="renpy",
        source_lang="ja",
        target_lang="es-419",
        entries=[
            ScriptEntry(
                id="F1",
                file="s.rpy",
                original="おはよう",
                translation="¡Hola!",
                status="translated",
            )
        ],
    )
    (work / "scripts.json").write_text(doc.model_dump_json(indent=2), encoding="utf-8")

    # Pass case: font covers H, o, l, a, !, ¡
    good_font = tmp_path / "good.ttf"
    good_font.write_bytes(_build_minimal_ttf([ord(c) for c in "Hola!¡"]))
    res_ok = mcp_server.audit_font_coverage_tool(str(work), [str(good_font)], probe_text="¡")
    assert res_ok["passed"] is True
    assert res_ok["missing_count"] == 0
    assert res_ok["missing_probe_count"] == 0

    # Fail case: font omits '¡'
    bad_font = tmp_path / "bad.ttf"
    bad_font.write_bytes(_build_minimal_ttf([ord(c) for c in "Hola!"]))
    res_bad = mcp_server.audit_font_coverage_tool(str(work), [str(bad_font)], probe_text="¡")
    assert res_bad["passed"] is False
    assert res_bad["missing_count"] == 1
    assert res_bad["missing_probe_count"] == 1
