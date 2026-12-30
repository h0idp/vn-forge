"""Tests for anti-loop guardrails, API circuit breaker, token budget cap, and live context refresh."""

from __future__ import annotations

import json
from pathlib import Path

from vn_forge import mcp_server
from vn_forge.api_worker import NonRetryableAPIError, translate_all_batches_via_api
from vn_forge.batcher import merge_batch_results, plan_batches, refresh_batch_context
from vn_forge.schemas import Glossary, ProjectMeta, ScriptDocument, ScriptEntry


def _make_scene_work(tmp_path: Path, count: int = 5) -> tuple[Path, ScriptDocument]:
    work = tmp_path / "work"
    work.mkdir()
    doc = ScriptDocument(
        project_id="demo",
        engine_id="renpy",
        entries=[
            ScriptEntry(
                id=f"L{i}",
                file="s.rpy",
                scene="scene_a",
                original=f"台詞{i}",
            )
            for i in range(1, count + 1)
        ],
    )
    meta = ProjectMeta(
        project_id="demo",
        title="Demo",
        source_dir=str(tmp_path),
        engine_id="renpy",
        adapter="builtin:renpy",
    )
    glossary = Glossary(project_id="demo")
    (work / "scripts.json").write_text(doc.model_dump_json(indent=2), encoding="utf-8")
    (work / "meta.json").write_text(meta.model_dump_json(indent=2), encoding="utf-8")
    (work / "glossary.json").write_text(glossary.model_dump_json(indent=2), encoding="utf-8")
    plan_batches(doc, meta, glossary, work / "batches", batch_size=1, sliding_window=2)
    return work, doc


def test_api_fatal_error_fast_fails_without_retries(tmp_path: Path) -> None:
    work, doc = _make_scene_work(tmp_path, count=4)
    calls = {"n": 0}

    def fatal_api(**kwargs):
        calls["n"] += 1
        raise NonRetryableAPIError("HTTP 401 Unauthorized", status_code=401)

    res = translate_all_batches_via_api(
        work_dir=work,
        merge_callback=lambda bid, path: {"merged": 0, "flagged": 0},
        max_retries=3,
        retry_backoff_s=0.0,
        translate_fn=fatal_api,
    )
    assert res["ok"] is False
    assert res["stopped_reason"] == "fatal_api_error"
    assert calls["n"] == 1  # Never retried and never touched batches 2..4
    assert res["failed_count"] == 1


def test_api_circuit_breaker_trips_on_consecutive_failures(tmp_path: Path) -> None:
    work, _ = _make_scene_work(tmp_path, count=5)
    calls = {"n": 0}

    def flaky_api(**kwargs):
        calls["n"] += 1
        raise RuntimeError("HTTP 503 Service Unavailable")

    res = translate_all_batches_via_api(
        work_dir=work,
        merge_callback=lambda bid, path: {"merged": 0, "flagged": 0},
        max_retries=2,
        retry_backoff_s=0.0,
        max_consecutive_failures=2,
        translate_fn=flaky_api,
    )
    assert res["ok"] is False
    assert res["stopped_reason"] == "circuit_breaker_tripped"
    assert res["failed_count"] == 2
    assert calls["n"] == 4  # 2 batches * 2 retries each; batches 3..5 never called


def test_api_token_budget_stops_run_and_refreshes_live_context(tmp_path: Path) -> None:
    work, doc = _make_scene_work(tmp_path, count=4)
    seen_contexts: list[list[dict]] = []

    def fake_api(batch_path, shared_prefix_path, output_path, **kwargs):
        payload = json.loads(Path(batch_path).read_text(encoding="utf-8"))
        seen_contexts.append(payload["context_window"])
        out = [
            {"id": it["id"], "translation": f"ES:{it['id']}", "flag": False}
            for it in payload["items"]
        ]
        Path(output_path).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        return {
            "ok": True,
            "model": "mock",
            "count": len(out),
            "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            "items": out,
        }

    def merge_cb(bid: str, path: str) -> dict:
        items = json.loads(Path(path).read_text(encoding="utf-8"))
        return merge_batch_results(doc, items)

    res = translate_all_batches_via_api(
        work_dir=work,
        merge_callback=merge_cb,
        max_token_budget=280,  # Allows 2 batches (150 + 150 = 300 >= 280), stops before batch 3
        retry_backoff_s=0.0,
        before_batch_callback=lambda bpath: refresh_batch_context(bpath, doc),
        translate_fn=fake_api,
    )
    assert res["stopped_reason"] == "token_budget_exceeded"
    assert res["processed_count"] == 2
    assert res["tokens_used"] == 300
    # Batch 2 must have received the LIVE translation of L1 in its context_window
    assert len(seen_contexts) == 2
    assert seen_contexts[1][0]["id"] == "L1"
    assert seen_contexts[1][0]["translation"] == "ES:L1"


def test_agent_mode_merge_refreshes_next_batch_context(tmp_path: Path) -> None:
    work, _ = _make_scene_work(tmp_path, count=2)
    b2_path = work / "batches" / "batch_0002.json"

    # Initially batch_0002 has empty translation in context_window
    before = json.loads(b2_path.read_text(encoding="utf-8"))
    assert before["context_window"][0]["id"] == "L1"
    assert before["context_window"][0]["translation"] == ""

    # Agent writes batch_0001.translated.json and calls merge_translated_batch
    tr1 = work / "batches" / "batch_0001.translated.json"
    tr1.write_text(
        json.dumps([{"id": "L1", "translation": "Hola desde el lote 1.", "flag": False}]),
        encoding="utf-8",
    )
    merge_res = mcp_server.merge_translated_batch(str(work), "batch_0001", str(tr1))
    assert merge_res["merged"] == 1
    assert merge_res["next_batch_context_refreshed"]["batch_id"] == "batch_0002"
    assert merge_res["next_batch_context_refreshed"]["updated_context_lines"] == 1

    # Now batch_0002.json on disk contains the live translation of L1
    after = json.loads(b2_path.read_text(encoding="utf-8"))
    assert after["context_window"][0]["translation"] == "Hola desde el lote 1."


def test_validate_translations_anti_loop_detects_and_auto_flags_stuck_lines(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    doc = ScriptDocument(
        project_id="demo",
        engine_id="renpy",
        entries=[
            ScriptEntry(
                id="L1",
                file="s.rpy",
                scene="s1",
                original="おはよう、{F0}！",
                translation="Buenos días sin etiqueta.",  # Missing {F0} -> tag_mismatch
                status="translated",
            )
        ],
    )
    meta = ProjectMeta(
        project_id="demo",
        title="Demo",
        source_dir=str(tmp_path),
        engine_id="renpy",
        adapter="builtin:renpy",
    )
    (work / "scripts.json").write_text(doc.model_dump_json(indent=2), encoding="utf-8")
    (work / "meta.json").write_text(meta.model_dump_json(indent=2), encoding="utf-8")

    r1 = mcp_server.validate_translations(str(work), strict_untranslated=True, max_repair_attempts=2)
    assert r1["passed"] is False
    assert r1["anti_loop"]["stuck_ids"] == []

    r2 = mcp_server.validate_translations(str(work), strict_untranslated=True, max_repair_attempts=2)
    assert r2["anti_loop"]["stuck_ids"] == []

    # 3rd consecutive failure exceeds max_repair_attempts=2 -> flagged as stuck
    r3 = mcp_server.validate_translations(
        str(work), strict_untranslated=True, max_repair_attempts=2, auto_flag_stuck=True
    )
    assert r3["anti_loop"]["stuck_ids"] == ["L1"]
    assert r3["anti_loop"]["auto_flagged_ids"] == ["L1"]

    updated_doc = ScriptDocument.model_validate_json((work / "scripts.json").read_text(encoding="utf-8"))
    assert updated_doc.entries[0].status == "flagged"
    assert "[anti-loop]" in updated_doc.entries[0].notes

    # Fix the line -> streak clears and QA passes
    updated_doc.entries[0].translation = "¡Buenos días, {F0}!"
    updated_doc.entries[0].status = "translated"
    (work / "scripts.json").write_text(updated_doc.model_dump_json(indent=2), encoding="utf-8")
    r4 = mcp_server.validate_translations(str(work), strict_untranslated=True, max_repair_attempts=2)
    assert r4["passed"] is True
    assert r4["anti_loop"]["stuck_ids"] == []
