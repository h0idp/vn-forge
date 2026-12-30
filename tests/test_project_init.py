"""Tests for single-folder project bootstrapper (`init_project` / `vn-forge init` / `init_project_tool`)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from vn_forge import mcp_server
from vn_forge.cli import main as cli_main
from vn_forge.project import init_project, load_project_config, slugify_project_id


def test_slugify_project_id() -> None:
    assert slugify_project_id("Taimanin Asagi Gaiden ~Chaos Arena Hen~") == "taimanin_asagi_gaiden_chaos_arena_hen"
    assert slugify_project_id("   ") == "vn_project"


def test_init_project_empty_creates_standard_layout(tmp_path: Path) -> None:
    proj = tmp_path / "Taimanin Asagi Gaiden"
    res = init_project(proj, source_lang="ja", target_lang="es-419")

    assert res["ok"] is True
    assert res["ready_for_extraction"] is False
    assert (proj / "original").is_dir()
    assert (proj / "work").is_dir()
    assert (proj / "patched").is_dir()
    assert (proj / "release").is_dir()
    assert (proj / "vn-forge.json").is_file()
    assert (proj / "AGENTS.md").is_file()

    cfg = load_project_config(proj)
    assert cfg["project_id"] == "taimanin_asagi_gaiden"
    assert cfg["source_lang"] == "ja"
    assert cfg["target_lang"] == "es-419"


def test_init_project_copies_source_and_runs_initial_discovery(tmp_path: Path) -> None:
    raw_game = tmp_path / "downloaded_game"
    (raw_game / "game").mkdir(parents=True)
    (raw_game / "game" / "script.rpy").write_text('label start:\n    "こんにちは"\n', encoding="utf-8")

    proj = tmp_path / "My VN Project"
    res = init_project(proj, source_game_dir=raw_game, copy_original=True)

    assert res["ok"] is True
    assert res["copied_original"] is True
    assert res["ready_for_extraction"] is True
    assert (proj / "original" / "game" / "script.rpy").is_file()
    assert (proj / "work" / "source_manifest.json").is_file()
    assert res["manifest"]["file_count"] == 1
    assert res["engine_detection"]["detected"] == "renpy"
    assert res["locale_compat"]["locale_risk"] == "low"

    # Re-running copy into non-empty original/ refuses cleanly to protect originals
    with pytest.raises(FileExistsError):
        init_project(proj, source_game_dir=raw_game, copy_original=True)


def test_init_project_cli_and_mcp_tool(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    proj = tmp_path / "cli_vn"
    rc = cli_main(["init", str(proj), "--title", "Sample VN", "--target-lang", "es-419"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["project_id"] == "sample_vn"

    tools = asyncio.run(mcp_server.mcp.list_tools())
    names = {t.name for t in tools}
    assert "init_project_tool" in names
    assert len(tools) >= 35
