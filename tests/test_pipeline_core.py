"""Tests for TM, dynamic glossary, batcher, validator, API parser, and handoff."""

import json
from pathlib import Path

from vn_forge.api_worker import _extract_json_array
from vn_forge.batcher import merge_batch_results, plan_batches
from vn_forge.glossary import match_batch_glossary
from vn_forge.handoff import build_patch_manifest
from vn_forge.schemas import (
    CharacterEntry,
    Glossary,
    ProjectMeta,
    ScriptDocument,
    ScriptEntry,
    TagRule,
    TermEntry,
)
from vn_forge.tm import TranslationMemory, prefill_duplicates
from vn_forge.validator import validate_document


def _sample_project() -> tuple[ScriptDocument, ProjectMeta, Glossary]:
    entries = [
        ScriptEntry(
            id="L01",
            file="s1.rpy",
            scene="intro",
            speaker="m",
            original="おはよう、{F0}。",
            tokens=["{F0}"],
            status="translated",
            translation="Buenos días, {F0}.",
        ),
        ScriptEntry(
            id="L02",
            file="s1.rpy",
            scene="intro",
            speaker="m",
            original="生徒会に行こう。",
        ),
        ScriptEntry(
            id="L03",
            file="s1.rpy",
            scene="intro",
            speaker="m",
            original="おはよう、{F0}。",
            tokens=["{F0}"],
        ),
    ]
    doc = ScriptDocument(project_id="demo", engine_id="renpy", entries=entries)
    meta = ProjectMeta(
        project_id="demo",
        title="Demo VN",
        source_dir="/tmp/src",
        engine_id="renpy",
        adapter="builtin:renpy",
        encoding="utf-8",
        max_line_chars=120,
        warn_line_chars=100,
        allow_manual_newlines=False,
        tag_rules=[TagRule(name="player_token", pattern=r"\{F[01]\}", effective_length=6)],
    )
    glossary = Glossary(
        project_id="demo",
        characters=[
            CharacterEntry(source_name="m", target_name="Madoka", gender="female"),
            CharacterEntry(source_name="z", target_name="Unused", gender="male"),
        ],
        terms=[
            TermEntry(source="生徒会", target="consejo estudiantil"),
            TermEntry(source="魔法", target="magia"),
        ],
    )
    return doc, meta, glossary


def test_tm_prefill_and_fuzzy(tmp_path: Path) -> None:
    doc, _, _ = _sample_project()
    tm = TranslationMemory(tmp_path / "tm.json")
    tm.add("セーブしますか？", "¿Deseas guardar?")
    stats = prefill_duplicates(doc, tm)
    assert stats["prefilled"] == 1
    assert doc.entries[2].status == "prefilled"
    assert doc.entries[2].translation == "Buenos días, {F0}."

    fuzzy = tm.lookup_fuzzy("セーブしますか", min_ratio=0.8)
    assert len(fuzzy) == 1
    assert fuzzy[0]["target"] == "¿Deseas guardar?"


def test_dynamic_glossary_and_batch_planning(tmp_path: Path) -> None:
    doc, meta, glossary = _sample_project()
    matched = match_batch_glossary(glossary, [doc.entries[1]])
    assert [c.target_name for c in matched["characters"]] == ["Madoka"]
    assert [t.target for t in matched["terms"]] == ["consejo estudiantil"]

    plan = plan_batches(doc, meta, glossary, tmp_path / "batches", batch_size=10, sliding_window=2)
    assert plan["batch_count"] == 1
    assert plan["total_pending_lines"] == 2
    assert (tmp_path / "batches" / "shared_prefix.md").is_file()

    batch_payload = json.loads((tmp_path / "batches" / "batch_0001.json").read_text(encoding="utf-8"))
    assert len(batch_payload["context_window"]) == 1
    assert batch_payload["context_window"][0]["id"] == "L01"

    merge_res = merge_batch_results(
        doc,
        [
            {"id": "L02", "translation": "Vamos al consejo estudiantil.", "flag": False},
            {"id": "L03", "translation": "Buenos días, {F0}.", "flag": True, "flag_reason": "Check greeting"},
        ],
    )
    assert merge_res["merged"] == 2
    assert merge_res["flagged"] == 1
    assert doc.entries[2].status == "flagged"


def test_validator_catches_errors_and_warnings() -> None:
    doc, meta, glossary = _sample_project()
    doc.entries[0].translation = "Buenos días sin token"  # tag_mismatch
    doc.entries[1].translation = "Vamos a la reunión 生徒会\ncon texto"  # cjk_residue + newline + glossary warning
    doc.entries[2].translation = "X" * 130  # max_length_exceeded + tag_mismatch

    report = validate_document(doc, meta, glossary, strict_untranslated=True)
    assert report["passed"] is False
    rules = {e["rule"] for e in report["errors"]}
    assert "tag_mismatch:player_token" in rules
    assert "cjk_residue" in rules
    assert "forbidden_whitespace" in rules
    assert "max_length_exceeded" in rules
    assert any(w["rule"] == "glossary_term_missing" for w in report["warnings"])


def test_validator_encoding_error() -> None:
    doc, meta, _ = _sample_project()
    meta.encoding = "ascii"
    doc.entries[0].translation = "Café {F0}"
    doc.entries[1].translation = "OK"
    doc.entries[2].translation = "OK {F0}"
    report = validate_document(doc, meta)
    assert any(e["rule"] == "encoding_error" for e in report["errors"])


def test_extract_json_array_fenced() -> None:
    raw = 'Here is the result:\n```json\n[{"id": "1", "translation": "Hola"}]\n```'
    parsed = _extract_json_array(raw)
    assert parsed == [{"id": "1", "translation": "Hola"}]


def test_build_patch_manifest(tmp_path: Path) -> None:
    orig = tmp_path / "orig"
    patched = tmp_path / "patched"
    orig.mkdir()
    patched.mkdir()
    (orig / "same.bin").write_bytes(b"111")
    (patched / "same.bin").write_bytes(b"111")
    (orig / "script.bin").write_bytes(b"jp")
    (patched / "script.bin").write_bytes(b"es")
    (patched / "proxy.dll").write_bytes(b"dll")

    out = tmp_path / "patch_manifest.json"
    res = build_patch_manifest("demo", "es-419", orig, patched, out)
    assert res["modified_count"] == 1
    assert res["added_count"] == 1
    assert res["modified_files"][0]["path"] == "script.bin"
    assert res["added_files"][0]["path"] == "proxy.dll"
