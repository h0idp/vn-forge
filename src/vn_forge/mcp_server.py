"""vn-forge MCP Server (MCP SDK v2 MCPServer).

Exposes deterministic visual novel localization tools for AI agents
(Antigravity, Codex, Claude Code, etc.) across extraction, round-trip testing,
VNDB glossary seeding, TM prefill, scene batching, optional API translation,
automated QA validation, re-injection, and Rust patcher handoff.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from .adapters import check_external_tools, get_adapter, get_engine_recipe, run_roundtrip_test
from .api_worker import translate_all_batches_via_api, translate_batch_via_api
from .batcher import (
    merge_batch_results,
    plan_batches,
    refresh_batch_context,
    refresh_next_pending_batch_context,
)
from .contribution import (
    get_contribution_mode,
    prepare_engine_contribution,
    scaffold_engine_adapter,
)
from .engine_registry import (
    detect_engine,
    promote_quarantined_adapter,
    register_quarantined_adapter,
)
from .glossary import load_glossary, save_glossary
from .handoff import build_patch_manifest, build_rust_patcher
from .locale_shim import build_locale_shim
from .locales import resolve_locale_guides
from .manifest import build_manifest, verify_manifest
from .project import init_project
from .re_tools import (
    assess_locale_compatibility,
    inspect_binary_headers,
    inspect_pe_imports,
    scan_text_encodings,
)
from .schemas import Glossary, ProjectMeta, ScriptDocument
from .smoke_test import smoke_test_game
from .state import load_state, save_state, update_stage
from .tm import TranslationMemory, prefill_duplicates
from .tool_manager import install_common_tools, register_external_tool, run_managed_tool
from .ui_audit import audit_ui_assets
from .validator import validate_document
from .vndb import seed_glossary_from_vndb

mcp = MCPServer("vn-forge")


@mcp.tool()
def init_project_tool(
    project_dir: str,
    title: str | None = None,
    project_id: str | None = None,
    source_game_dir: str | None = None,
    copy_original: bool = True,
    source_lang: str = "ja",
    target_lang: str = "es-419",
    vndb_query: str = "",
) -> dict[str, Any]:
    """Initialize a single-folder vn-forge workspace (`original/`, `work/`, `patched/`, `release/`, `vn-forge.json`, `AGENTS.md`).

    If `source_game_dir` is provided and `copy_original=True`, copies the untouched game into `original/`
    and immediately runs SHA-256 manifesting, engine fingerprinting, and Windows locale compatibility assessment.
    """
    return init_project(
        project_dir=project_dir,
        title=title,
        project_id=project_id,
        source_game_dir=source_game_dir,
        copy_original=copy_original,
        source_lang=source_lang,
        target_lang=target_lang,
        vndb_query=vndb_query,
    )


@mcp.tool()
def detect_engine_tool(game_dir: str) -> dict[str, Any]:
    """Fingerprint a visual novel directory against the engine registry."""
    return detect_engine(game_dir)


@mcp.tool()
def build_source_manifest(source_dir: str, work_dir: str) -> dict[str, Any]:
    """Create a read-only SHA-256 integrity manifest (`work/source_manifest.json`)."""
    out = Path(work_dir) / "source_manifest.json"
    manifest = build_manifest(source_dir, out)
    update_stage(work_dir, "manifest_verified", f"Indexed {manifest['file_count']} files")
    return {
        "manifest_path": str(out),
        "file_count": manifest["file_count"],
        "total_bytes": manifest["total_bytes"],
    }


@mcp.tool()
def verify_source_manifest(source_dir: str, work_dir: str) -> dict[str, Any]:
    """Verify that the original game directory has not been modified."""
    manifest_path = Path(work_dir) / "source_manifest.json"
    return verify_manifest(source_dir, manifest_path)


@mcp.tool()
def extract_scripts(
    source_dir: str,
    work_dir: str,
    project_id: str,
    title: str,
    adapter_id: str = "builtin:renpy",
    source_lang: str = "ja",
    target_lang: str = "es-419",
    encoding: str = "utf-8",
    max_line_chars: int | None = None,
) -> dict[str, Any]:
    """Extract scripts into `work/scripts.json` and technical constraints into `work/meta.json`."""
    adapter = get_adapter(adapter_id)
    doc, report = adapter.extract(
        source_dir,
        project_id=project_id,
        source_lang=source_lang,
        target_lang=target_lang,
    )

    wdir = Path(work_dir)
    wdir.mkdir(parents=True, exist_ok=True)

    scripts_path = wdir / "scripts.json"
    scripts_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")

    # Preserve the real untouched original game directory even when extracting via intermediate JSONs
    resolved_src = Path(source_dir).resolve()
    extra_meta: dict[str, Any] = {}
    proj_cfg = wdir.parent / "vn-forge.json"
    if proj_cfg.is_file():
        try:
            cfg_src = json.loads(proj_cfg.read_text(encoding="utf-8")).get("paths", {}).get("source_dir")
            if cfg_src and Path(cfg_src).is_dir():
                extra_meta["original_game_dir"] = str(Path(cfg_src).resolve())
        except Exception:
            pass
    elif (wdir / "source_manifest.json").is_file():
        try:
            man_src = json.loads((wdir / "source_manifest.json").read_text(encoding="utf-8")).get("source_dir")
            if man_src and Path(man_src).is_dir():
                extra_meta["original_game_dir"] = str(Path(man_src).resolve())
        except Exception:
            pass
    if extra_meta.get("original_game_dir") and extra_meta["original_game_dir"] != str(resolved_src):
        extra_meta["extract_input_dir"] = str(resolved_src)

    meta = ProjectMeta(
        project_id=project_id,
        title=title,
        source_dir=extra_meta.get("original_game_dir") or str(resolved_src),
        engine_id=doc.engine_id,
        adapter=adapter_id,
        source_lang=source_lang,
        target_lang=target_lang,
        encoding=encoding,
        max_line_chars=max_line_chars,
        extra=extra_meta,
    )
    meta_path = wdir / "meta.json"
    meta_path.write_text(meta.model_dump_json(indent=2), encoding="utf-8")

    glossary_path = wdir / "glossary.json"
    if not glossary_path.is_file():
        save_glossary(Glossary(project_id=project_id, target_lang=target_lang), glossary_path)

    update_stage(work_dir, "extracted", f"Extracted {report.entry_count} entries via {adapter_id}")

    return {
        "scripts_path": str(scripts_path),
        "meta_path": str(meta_path),
        "files_read": len(report.files_read),
        "files_skipped": len(report.files_skipped),
        "entry_count": report.entry_count,
        "warnings": report.warnings,
    }


@mcp.tool()
def roundtrip_verify(
    source_dir: str,
    work_dir: str,
    adapter_id: str = "builtin:renpy",
) -> dict[str, Any]:
    """Run mandatory identity round-trip test before starting translation."""
    adapter = get_adapter(adapter_id)
    result = run_roundtrip_test(adapter, source_dir)
    if result["passed"]:
        update_stage(
            work_dir,
            "roundtrip_passed",
            f"Round-trip passed ({result['entries_extracted']} entries)",
            extra_updates={"roundtrip_passed": True},
        )
    return result


@mcp.tool()
def seed_glossary_vndb(work_dir: str, vn_query: str) -> dict[str, Any]:
    """Query VNDB Kana API v2 to seed character names, genders, and roles into `work/glossary.json`."""
    glossary_path = Path(work_dir) / "glossary.json"
    if glossary_path.is_file():
        glossary = load_glossary(glossary_path)
    else:
        meta = ProjectMeta.model_validate_json((Path(work_dir) / "meta.json").read_text(encoding="utf-8"))
        glossary = Glossary(project_id=meta.project_id, target_lang=meta.target_lang)

    result = seed_glossary_from_vndb(glossary, vn_query)
    save_glossary(glossary, glossary_path)
    update_stage(work_dir, "glossary_drafted", f"Seeded from VNDB ({result.get('vn_id', 'none')})")
    return result


@mcp.tool()
def prefill_from_tm(work_dir: str) -> dict[str, Any]:
    """Prefill duplicate pending entries from existing translations and local Translation Memory."""
    wdir = Path(work_dir)
    scripts_path = wdir / "scripts.json"
    doc = ScriptDocument.model_validate_json(scripts_path.read_text(encoding="utf-8"))
    tm = TranslationMemory(wdir / "tm.json")
    tm.ingest_document(doc)
    stats = prefill_duplicates(doc, tm)
    scripts_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")
    tm.save()
    return stats


@mcp.tool()
def plan_translation_batches(
    work_dir: str,
    batch_size: int = 40,
    sliding_window: int = 6,
    queue: str | None = None,
) -> dict[str, Any]:
    """Generate scene-coherent batch files, cache-friendly shared prefix, and token estimates."""
    wdir = Path(work_dir)
    doc = ScriptDocument.model_validate_json((wdir / "scripts.json").read_text(encoding="utf-8"))
    meta = ProjectMeta.model_validate_json((wdir / "meta.json").read_text(encoding="utf-8"))
    glossary = load_glossary(wdir / "glossary.json")
    return plan_batches(
        doc,
        meta,
        glossary,
        output_dir=wdir / "batches",
        batch_size=batch_size,
        sliding_window=sliding_window,
        queue=queue,
    )


@mcp.tool()
def merge_translated_batch(
    work_dir: str,
    batch_id: str,
    translated_json_path: str,
) -> dict[str, Any]:
    """Merge a translated JSON array file back into `work/scripts.json` and update TM + run-state."""
    wdir = Path(work_dir)
    scripts_path = wdir / "scripts.json"
    doc = ScriptDocument.model_validate_json(scripts_path.read_text(encoding="utf-8"))
    items = json.loads(Path(translated_json_path).read_text(encoding="utf-8"))
    result = merge_batch_results(doc, items)
    scripts_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")

    tm = TranslationMemory(wdir / "tm.json")
    tm.ingest_document(doc)
    tm.save()

    state = load_state(work_dir)
    if batch_id not in state.completed_batches:
        state.completed_batches.append(batch_id)
    update_stage(
        work_dir,
        "translating",
        f"Merged {batch_id} ({result['merged']} items, {result['flagged']} flagged)",
        extra_updates={"completed_batches": state.completed_batches},
    )
    next_ctx = refresh_next_pending_batch_context(wdir, doc, state.completed_batches)
    if next_ctx is not None:
        result["next_batch_context_refreshed"] = next_ctx
    return result


@mcp.tool()
def translate_batch_api(
    work_dir: str,
    batch_id: str,
    base_url: str | None = None,
    model: str | None = None,
    temperature: float = 0.3,
    auto_merge: bool = True,
) -> dict[str, Any]:
    """Translate a planned batch via an OpenAI-compatible API (DeepSeek, OpenRouter, LM Studio, etc.)."""
    wdir = Path(work_dir)
    batch_path = wdir / "batches" / f"{batch_id}.json"
    prefix_path = wdir / "batches" / "shared_prefix.md"
    out_path = wdir / "batches" / f"{batch_id}.translated.json"

    scripts_path = wdir / "scripts.json"
    if scripts_path.is_file():
        live_doc = ScriptDocument.model_validate_json(scripts_path.read_text(encoding="utf-8"))
        refresh_batch_context(batch_path, live_doc)

    api_res = translate_batch_via_api(
        batch_path=batch_path,
        shared_prefix_path=prefix_path,
        output_path=out_path,
        base_url=base_url,
        model=model,
        temperature=temperature,
    )

    merge_res = None
    if auto_merge:
        merge_res = merge_translated_batch(work_dir, batch_id, str(out_path))

    return {
        "ok": api_res["ok"],
        "batch_id": batch_id,
        "model": api_res["model"],
        "translated_count": api_res["count"],
        "usage": api_res["usage"],
        "output_path": str(out_path),
        "merge": merge_res,
    }


@mcp.tool()
def translate_all_batches_api(
    work_dir: str,
    base_url: str | None = None,
    model: str | None = None,
    temperature: float = 0.3,
    max_retries: int = 3,
    max_batches: int | None = None,
    max_consecutive_failures: int = 3,
    max_token_budget: int | None = None,
) -> dict[str, Any]:
    """Translate all pending batches via API with live context refresh, circuit breaker, and optional token budget."""
    wdir = Path(work_dir)
    state = load_state(work_dir)

    def _refresh_before_send(batch_path: Path) -> None:
        scripts_path = wdir / "scripts.json"
        if scripts_path.is_file():
            live_doc = ScriptDocument.model_validate_json(scripts_path.read_text(encoding="utf-8"))
            refresh_batch_context(batch_path, live_doc)

    res = translate_all_batches_via_api(
        work_dir=work_dir,
        merge_callback=lambda bid, path: merge_translated_batch(work_dir, bid, path),
        completed_batches=state.completed_batches,
        base_url=base_url,
        model=model,
        temperature=temperature,
        max_retries=max_retries,
        max_batches=max_batches,
        max_consecutive_failures=max_consecutive_failures,
        max_token_budget=max_token_budget,
        before_batch_callback=_refresh_before_send,
    )
    if res.get("tokens_used", 0) > 0:
        cur_state = load_state(work_dir)
        cur_state.api_tokens_used += int(res["tokens_used"])
        save_state(work_dir, cur_state)
    return res


@mcp.tool()
def validate_translations(
    work_dir: str,
    strict_untranslated: bool = False,
    max_repair_attempts: int = 2,
    auto_flag_stuck: bool = False,
) -> dict[str, Any]:
    """Run automated QA gates with anti-loop streak tracking so agents do not loop endlessly on unfixable lines."""
    wdir = Path(work_dir)
    scripts_path = wdir / "scripts.json"
    doc = ScriptDocument.model_validate_json(scripts_path.read_text(encoding="utf-8"))
    meta = ProjectMeta.model_validate_json((wdir / "meta.json").read_text(encoding="utf-8"))
    glossary_path = wdir / "glossary.json"
    glossary = load_glossary(glossary_path) if glossary_path.is_file() else None

    report = validate_document(doc, meta, glossary, strict_untranslated=strict_untranslated)

    # Anti-loop streak tracking across consecutive QA validation runs
    state = load_state(work_dir)
    failing_ids: dict[str, list[str]] = {}
    for err in report.get("errors", []):
        eid = str(err.get("id", ""))
        if eid:
            failing_ids.setdefault(eid, []).append(str(err.get("code", "error")))

    new_streaks: dict[str, int] = {}
    stuck_ids: list[str] = []
    for eid in failing_ids:
        streak = state.qa_error_streaks.get(eid, 0) + 1
        new_streaks[eid] = streak
        if streak > max_repair_attempts:
            stuck_ids.append(eid)
    state.qa_error_streaks = new_streaks

    auto_flagged: list[str] = []
    if auto_flag_stuck and stuck_ids:
        stuck_set = set(stuck_ids)
        for entry in doc.entries:
            if entry.id in stuck_set and entry.status != "flagged":
                codes = ", ".join(sorted(set(failing_ids.get(entry.id, []))))
                entry.status = "flagged"
                entry.notes = f"[anti-loop] Persisted QA errors ({codes}) after {max_repair_attempts} repair attempts"
                auto_flagged.append(entry.id)
        if auto_flagged:
            scripts_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")
            state.flagged_ids = sorted(set(state.flagged_ids) | set(auto_flagged))

    save_state(work_dir, state)

    report["anti_loop"] = {
        "max_repair_attempts": max_repair_attempts,
        "stuck_ids": stuck_ids,
        "auto_flagged_ids": auto_flagged,
        "guidance": (
            "STOP retrying stuck_ids to avoid burning tokens. Mark them flagged, export_flagged_lines, "
            "and ask the user or vn-extractor to review engine limits/tag rules."
            if stuck_ids
            else "ok"
        ),
    }

    if report["passed"] and strict_untranslated:
        update_stage(work_dir, "qa_passed", "Strict QA passed with 0 errors")
    return report


@mcp.tool()
def export_flagged_lines(work_dir: str) -> dict[str, Any]:
    """Export only flagged/ambiguous entries into `work/flagged_lines.json` for quick human review."""
    wdir = Path(work_dir)
    doc = ScriptDocument.model_validate_json((wdir / "scripts.json").read_text(encoding="utf-8"))
    flagged = [
        {
            "id": e.id,
            "file": e.file,
            "scene": e.scene,
            "speaker": e.speaker,
            "original": e.original,
            "translation": e.translation,
            "reason": e.notes,
        }
        for e in doc.entries
        if e.status == "flagged"
    ]
    out = wdir / "flagged_lines.json"
    out.write_text(json.dumps(flagged, indent=2, ensure_ascii=False), encoding="utf-8")
    update_stage(
        work_dir,
        load_state(work_dir).stage,
        f"Exported {len(flagged)} flagged lines",
        extra_updates={"flagged_ids": [item["id"] for item in flagged]},
    )
    return {
        "flagged_path": str(out),
        "flagged_count": len(flagged),
    }


@mcp.tool()
def reinject_scripts(
    source_dir: str,
    work_dir: str,
    output_dir: str,
    adapter_id: str | None = None,
) -> dict[str, Any]:
    """Re-inject translated scripts into `output_dir` without modifying `source_dir`."""
    wdir = Path(work_dir)
    doc = ScriptDocument.model_validate_json((wdir / "scripts.json").read_text(encoding="utf-8"))
    meta = ProjectMeta.model_validate_json((wdir / "meta.json").read_text(encoding="utf-8"))
    adapter = get_adapter(adapter_id or meta.adapter)
    info = adapter.inject(source_dir, output_dir, doc)
    update_stage(work_dir, "reinjected", f"Re-injected into {output_dir}")
    return info


@mcp.tool()
def smoke_test_game_tool(
    patched_dir: str,
    work_dir: str | None = None,
    exe_name: str | None = None,
    wait_s: float = 5.0,
    capture_screenshot: bool = True,
) -> dict[str, Any]:
    """MANDATORY Phase 4 gate: launch the patched game natively (NO Locale Emulator), capture a visual QA screenshot (`work/smoke_screenshot.png`), and detect crashes, Win32 error dialogs, menu/title mojibake, and exception logs."""
    return smoke_test_game(
        patched_dir=patched_dir,
        exe_name=exe_name,
        wait_s=wait_s,
        work_dir=work_dir,
        capture_screenshot=capture_screenshot,
    )


@mcp.tool()
def build_patch_handoff(
    work_dir: str,
    original_dir: str,
    patched_dir: str,
    bundle_payload: bool = True,
    use_xor_diff: bool = True,
    require_smoke_test: bool = False,
) -> dict[str, Any]:
    """Generate `work/patch_manifest.json` (and optional `work/payload/` bundle) for the standalone Rust GUI patcher."""
    wdir = Path(work_dir)
    if require_smoke_test and not load_state(work_dir).smoke_test_passed:
        raise RuntimeError(
            "Smoke test has not passed yet. Run `smoke_test_game_tool(patched_dir, work_dir=work_dir)` first."
        )
    meta = ProjectMeta.model_validate_json((wdir / "meta.json").read_text(encoding="utf-8"))
    out = wdir / "patch_manifest.json"
    pdir = (wdir / "payload") if bundle_payload else None
    manifest = build_patch_manifest(
        project_id=meta.project_id,
        target_lang=meta.target_lang,
        original_dir=original_dir,
        patched_dir=patched_dir,
        output_path=out,
        title=meta.title,
        payload_dir=pdir,
        use_xor_diff=use_xor_diff,
    )
    update_stage(work_dir, "handoff_ready", f"Patch manifest ready ({manifest['modified_count']} modified)")
    return {
        "patch_manifest_path": str(out),
        "payload_dir": str(pdir) if pdir else None,
        "modified_count": manifest["modified_count"],
        "added_count": manifest["added_count"],
        "warnings": manifest.get("warnings", []),
    }


@mcp.tool()
def build_rust_patcher_tool(
    work_dir: str,
    output_dir: str | None = None,
    title: str | None = None,
    icon_path: str | None = None,
    exe_name: str | None = None,
    version: str = "1.0.0.0",
    embed_payload: bool = True,
    copy_payload: bool = False,
) -> dict[str, Any]:
    """Compile a self-contained single-`.exe` Rust GUI patcher embedding the payload, game title, PE metadata, and game icon (auto-extracted from `.ico` or the game `.exe`)."""
    return build_rust_patcher(
        work_dir=work_dir,
        output_dir=output_dir,
        title=title,
        icon_path=icon_path,
        exe_name=exe_name,
        version=version,
        embed_payload=embed_payload,
        copy_payload=copy_payload,
    )


@mcp.tool()
def quarantine_adapter(
    engine_id: str,
    adapter_script_path: str,
    metadata_json: str,
) -> dict[str, Any]:
    """Save a newly discovered custom engine adapter into `engines/quarantine/`."""
    return register_quarantined_adapter(
        engine_id=engine_id,
        adapter_script_path=adapter_script_path,
        metadata=json.loads(metadata_json),
    )


@mcp.tool()
def promote_adapter(engine_id: str, roundtrip_verified: bool) -> dict[str, Any]:
    """Promote a round-trip verified quarantined adapter into `engines/registry.json`."""
    return promote_quarantined_adapter(engine_id=engine_id, roundtrip_verified=roundtrip_verified)


@mcp.tool()
def get_run_state(work_dir: str) -> dict[str, Any]:
    """Inspect persistent workflow progress (`work/run-state.json`)."""
    return load_state(work_dir).model_dump()


@mcp.tool()
def set_run_stage(work_dir: str, stage: str, note: str = "", user_checkpoint_approved: bool | None = None) -> dict[str, Any]:
    """Update workflow stage and optional checkpoint approval flag."""
    extras = {}
    if user_checkpoint_approved is not None:
        extras["user_checkpoint_approved"] = user_checkpoint_approved
    return update_stage(work_dir, stage, note=note, extra_updates=extras).model_dump()


@mcp.tool()
def get_locale_guides(source_lang: str, target_lang: str) -> dict[str, Any]:
    """Resolve source notes, target guide/notes, script direction, or `_template.md` fallback for any BCP-47 language pair."""
    return resolve_locale_guides(source_lang, target_lang)


@mcp.tool()
def audit_font_coverage_tool(
    work_dir: str,
    font_paths: list[str],
    probe_text: str = "",
    license_paths: list[str] | None = None,
    report_path: str | None = None,
) -> dict[str, Any]:
    """Run static Unicode cmap coverage check on `work/scripts.json` against release `.ttf`/`.otf`/`.ttc` fonts."""
    wdir = Path(work_dir)
    scripts_file = wdir / "scripts.json"
    out_report = Path(report_path) if report_path else wdir / "font_coverage_report.json"
    audit_script = Path(__file__).resolve().parents[2] / "scripts" / "audit_font_coverage.py"

    cmd = [
        sys.executable,
        str(audit_script),
        "--input",
        str(scripts_file),
        "--field",
        "translation",
        "--report",
        str(out_report),
    ]
    for fp in font_paths:
        cmd.extend(["--font", fp])
    for lp in license_paths or []:
        cmd.extend(["--license", lp])
    if probe_text:
        cmd.extend(["--probe", probe_text])

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if out_report.is_file():
        data = json.loads(out_report.read_text(encoding="utf-8"))
        return {
            "passed": data["passed"],
            "distinct_visible_codepoints": data["distinct_visible_codepoints"],
            "covered_codepoints": data["covered_codepoints"],
            "missing_count": data["missing_count"],
            "missing_sample": data["missing"][:25],
            "missing_probe_count": data["missing_probe_count"],
            "errors": data["errors"],
            "report_path": str(out_report),
        }
    return {
        "passed": False,
        "returncode": proc.returncode,
        "stdout": proc.stdout[-2000:],
        "stderr": proc.stderr[-2000:],
    }


@mcp.tool()
def inspect_binary_headers_tool(target_path: str, max_files: int = 30) -> dict[str, Any]:
    """Inspect magic bytes, Shannon entropy, container signatures, and XOR hints for unknown VN engines."""
    return inspect_binary_headers(target_path, max_files=max_files)


@mcp.tool()
def inspect_pe_imports_tool(exe_path: str) -> dict[str, Any]:
    """Inspect Windows PE32/PE32+ architecture, sections, packer hints, and imported text/font/IO Win32 APIs."""
    return inspect_pe_imports(exe_path)


@mcp.tool()
def scan_text_encodings_tool(file_path: str, min_len: int = 4, max_samples: int = 30) -> dict[str, Any]:
    """Scan a script or binary file for UTF-8, UTF-16LE, and Shift-JIS (CP932) string clusters and control tags."""
    return scan_text_encodings(file_path, min_len=min_len, max_samples=max_samples)


@mcp.tool()
def assess_locale_compat_tool(source_dir: str) -> dict[str, Any]:
    """Assess whether a VN risks requiring Locale Emulator on modern Windows by inspecting PE ANSI/locale imports and filenames."""
    return assess_locale_compatibility(source_dir)


@mcp.tool()
def audit_ui_assets_tool(
    scan_dir: str,
    original_dir: str | None = None,
    work_dir: str | None = None,
    max_image_samples: int = 40,
) -> dict[str, Any]:
    """Audit system UI scripts (e.g. `Menus.tjs`, `YesNoDialog.tjs`, `screens.rpy`), Win32 menu APIs, and graphical menu images (including inside `.xp3` archives) to prevent untranslated menus or mojibake."""
    return audit_ui_assets(
        scan_dir=scan_dir,
        original_dir=original_dir,
        work_dir=work_dir,
        max_image_samples=max_image_samples,
    )


@mcp.tool()
def build_locale_shim_tool(
    output_dir: str,
    source_dir: str | None = None,
    arch: str = "auto",
    preset: str = "cp932_legacy",
    codepage: int | None = None,
    lcid: int | None = None,
    charset: int | None = None,
    face_name: str = "",
    private_font: str = "",
    hook_modules: list[str] | None = None,
    hook_menus: bool | None = None,
    product_name: str = "vn-forge Locale Compatibility Shim",
    version: str = "1.0.0.0",
) -> dict[str, Any]:
    """Compile the zero-Locale-Emulator proxy DLL (`version.dll`) for x86/x64 and write `vn_forge_shim.ini` into `output_dir`."""
    return build_locale_shim(
        output_dir=output_dir,
        source_dir=source_dir,
        arch=arch,  # type: ignore[arg-type]
        preset=preset,
        codepage=codepage,
        lcid=lcid,
        charset=charset,
        face_name=face_name,
        private_font=private_font,
        hook_modules=hook_modules,
        hook_menus=hook_menus,
        product_name=product_name,
        version=version,
    )


@mcp.tool()
def get_engine_recipe_tool(engine_id: str) -> dict[str, Any]:
    """Get ready-to-run external CLI extraction/injection steps and tool availability for a known engine."""
    return get_engine_recipe(engine_id)


@mcp.tool()
def check_external_tools_tool() -> dict[str, Any]:
    """Check which optional external extraction tools (VNTextPatch, GARbro, rpatool, unrpyc, etc.) are installed."""
    return check_external_tools()


@mcp.tool()
def install_external_tools_tool(
    tool_ids: list[str] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Download/install common (or specified) open-source VN extraction tools into local gitignored `tools/bin/`."""
    return install_common_tools(tool_ids=tool_ids, force=force)


@mcp.tool()
def run_external_tool_tool(
    tool_id: str,
    args: list[str],
    cwd: str | None = None,
    timeout_s: int = 300,
) -> dict[str, Any]:
    """Execute a managed external extraction tool safely (auto-resolving `tools/bin/` and Python scripts)."""
    return run_managed_tool(tool_id=tool_id, args=args, cwd=cwd, timeout_s=timeout_s)


@mcp.tool()
def register_external_tool_tool(
    tool_id: str,
    name: str,
    repo: str,
    license_id: str,
    binary: str,
    install_type: str,
    purpose: str,
    engines: list[str],
    asset_pattern: str = "",
    raw_url: str = "",
    zip_url: str = "",
    package: str = "",
    python_script: bool = False,
    install_by_default: bool = False,
) -> dict[str, Any]:
    """Register a newly discovered open-source community tool in `tools/catalog.json` so future runs install it on demand."""
    return register_external_tool(
        tool_id=tool_id,
        name=name,
        repo=repo,
        license_id=license_id,
        binary=binary,
        install_type=install_type,
        purpose=purpose,
        engines=engines,
        asset_pattern=asset_pattern,
        raw_url=raw_url,
        zip_url=zip_url,
        package=package,
        python_script=python_script,
        install_by_default=install_by_default,
    )


@mcp.tool()
def scaffold_engine_adapter_tool(
    engine_id: str,
    engine_name: str,
    extensions: list[str],
    encoding: str = "utf-8",
    files: list[str] | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """Generate a quarantined Python adapter skeleton + technical playbook (`engines/playbooks/<id>.md`)."""
    return scaffold_engine_adapter(
        engine_id=engine_id,
        engine_name=engine_name,
        extensions=extensions,
        encoding=encoding,
        files=files,
        notes=notes,
    )


@mcp.tool()
def get_contribution_mode_tool() -> dict[str, Any]:
    """Detect whether this repo is in maintainer mode (`vnforge.maintainer=true`) or community mode (local auto-commit + opt-in PR to `h0idp/vn-forge`)."""
    return get_contribution_mode()


@mcp.tool()
def prepare_engine_contribution_tool(
    engine_id: str,
    branch_name: str | None = None,
    commit_message: str | None = None,
    create_commit: bool = False,
    push: bool = False,
    auto_mode: bool = False,
    remote: str = "origin",
) -> dict[str, Any]:
    """Prepare, commit, and optionally push a clean, allowlisted Git branch for a newly promoted engine and playbook.

    With `auto_mode=True`: maintainer clones (`vnforge.maintainer=true`) commit & push automatically;
    community clones commit silently on a local branch without pushing and return a PR prompt for the user.
    """
    return prepare_engine_contribution(
        engine_id=engine_id,
        branch_name=branch_name,
        commit_message=commit_message,
        create_commit=create_commit,
        push=push,
        auto_mode=auto_mode,
        remote=remote,
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
