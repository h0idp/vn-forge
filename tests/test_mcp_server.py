"""End-to-end smoke test of MCP server tools (without stdio transport)."""

import json
from pathlib import Path

from vn_forge import mcp_server


def test_mcp_pipeline_end_to_end(tmp_path: Path) -> None:
    src = tmp_path / "game"
    src.mkdir()
    (src / "script.rpy").write_text(
        'define a = Character("Ayako")\nlabel start:\n    a "こんにちは。"\n    "End."\n',
        encoding="utf-8",
    )
    work = tmp_path / "work"
    out = tmp_path / "out"

    # 1. Manifest + detect + extract + roundtrip
    man = mcp_server.build_source_manifest(str(src), str(work))
    assert man["file_count"] == 1

    det = mcp_server.detect_engine_tool(str(src))
    assert det["detected"] == "renpy"

    ext = mcp_server.extract_scripts(str(src), str(work), "demo", "Demo VN", "builtin:renpy")
    assert ext["entry_count"] == 2

    rt = mcp_server.roundtrip_verify(str(src), str(work), "builtin:renpy")
    assert rt["passed"] is True

    # 2. Plan batches + merge mock agent translation + flag one line
    plan = mcp_server.plan_translation_batches(str(work), batch_size=10)
    assert plan["batch_count"] == 1

    tr_file = work / "batches" / "batch_0001.translated.json"
    tr_file.write_text(
        json.dumps(
            [
                {"id": "rpy_000001", "translation": "Hola.", "flag": False},
                {"id": "rpy_000002", "translation": "Fin.", "flag": True, "flag_reason": "Check tone"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    merge = mcp_server.merge_translated_batch(str(work), "batch_0001", str(tr_file))
    assert merge["merged"] == 2
    assert merge["flagged"] == 1

    flagged = mcp_server.export_flagged_lines(str(work))
    assert flagged["flagged_count"] == 1

    # 3. Validate + reinject + verify original + patch handoff
    qa = mcp_server.validate_translations(str(work), strict_untranslated=True)
    assert qa["passed"] is True

    mcp_server.reinject_scripts(str(src), str(work), str(out))
    assert '"Hola."' in (out / "script.rpy").read_text(encoding="utf-8")

    ver = mcp_server.verify_source_manifest(str(src), str(work))
    assert ver["ok"] is True

    handoff = mcp_server.build_patch_handoff(str(work), str(src), str(out))
    assert handoff["modified_count"] == 1
    assert mcp_server.get_run_state(str(work))["stage"] == "handoff_ready"
