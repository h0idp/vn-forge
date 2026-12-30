"""Tests for PE icon extraction, source_integrity anchoring, runtime log ignoring, and smoke test scanner."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from vn_forge import mcp_server
from vn_forge.handoff import build_patch_manifest, find_game_icon
from vn_forge.icon_extract import extract_icon_bytes_from_pe, find_primary_game_exe
from vn_forge.smoke_test import scan_log_file_for_errors, smoke_test_game


def test_build_patch_manifest_anchors_source_integrity_and_ignores_runtime_logs(tmp_path: Path) -> None:
    orig = tmp_path / "original"
    patched = tmp_path / "patched"
    orig.mkdir()
    patched.mkdir()

    # Add-only patch (0 modified files, like KiriKiri patch.xp3 + version.dll)
    (orig / "game.exe").write_bytes(b"MZ_FAKE_GAME_BINARY_DATA")
    (orig / "data.xp3").write_bytes(b"XP3_DATA")
    (patched / "game.exe").write_bytes(b"MZ_FAKE_GAME_BINARY_DATA")
    (patched / "data.xp3").write_bytes(b"XP3_DATA")
    (patched / "patch.xp3").write_bytes(b"PATCHED_XP3_CONTENT")
    (patched / "version.dll").write_bytes(b"SHIM_DLL")
    # Ephemeral runtime log created during smoke test MUST NOT be bundled into added_files
    (patched / "game.exe.console.log").write_text("log noise", encoding="utf-8")
    (patched / "traceback.txt").write_text("trace noise", encoding="utf-8")

    manifest = build_patch_manifest(
        project_id="demo_krkr",
        target_lang="es-419",
        original_dir=orig,
        patched_dir=patched,
        output_path=tmp_path / "work" / "patch_manifest.json",
        payload_dir=tmp_path / "work" / "payload",
    )

    assert manifest["modified_count"] == 0
    assert manifest["added_count"] == 2
    added_paths = {a["path"] for a in manifest["added_files"]}
    assert added_paths == {"patch.xp3", "version.dll"}
    assert "game.exe.console.log" not in added_paths
    assert "traceback.txt" not in added_paths
    # source_integrity MUST NOT be empty even with 0 modified files!
    assert "game.exe" in manifest["source_integrity"]
    assert len(manifest["source_integrity"]["game.exe"]) == 64


def test_scan_log_file_detects_utf16le_kirikiri_exception(tmp_path: Path) -> None:
    log_path = tmp_path / "game.exe.console.log"
    content = (
        "22:35:45 (info) Loading startup script : startup.tjs\r\n"
        "22:35:45 ==== An exception occured at initialize.tjs(22)[(function) useArchiveIfExists] ====\r\n"
        "22:35:45 スクリプトで例外が発生しました\r\n"
        "パス名の最後には '>' または '/' を指定してください (吉里吉里２ 2.19 beta 14 よりアーカイブの区切り記号が '#' から '>' に変わりました)\r\n"
    )
    log_path.write_bytes(b"\xff\xfe" + content.encode("utf-16-le"))

    findings = scan_log_file_for_errors(log_path)
    codes = {f["code"] for f in findings}
    assert "kirikiri_exception" in codes
    assert "kirikiri_archive_sep" in codes


def test_find_primary_game_exe_skips_helpers(tmp_path: Path) -> None:
    (tmp_path / "unins000.exe").write_bytes(b"x" * 5000)
    (tmp_path / "setup.exe").write_bytes(b"x" * 5000)
    (tmp_path / "MyVN.exe").write_bytes(b"x" * 1000)
    assert find_primary_game_exe(tmp_path) == (tmp_path / "MyVN.exe").resolve()


def test_extract_icon_from_windows_system_exe(tmp_path: Path) -> None:
    if sys.platform != "win32":
        return
    notepad = Path(r"C:\Windows\notepad.exe")
    target = notepad if notepad.is_file() else Path(sys.executable)
    ico_bytes = extract_icon_bytes_from_pe(target)
    if ico_bytes is not None:
        assert ico_bytes[:4] == b"\x00\x00\x01\x00"  # Valid ICO header
        game_dir = tmp_path / "game"
        game_dir.mkdir()
        (game_dir / "game.exe").write_bytes(target.read_bytes())
        found = find_game_icon(game_dir, extract_to=tmp_path / "out.ico")
        assert found is not None and found.is_file()


def test_smoke_test_reports_missing_exe_and_mcp_registration(tmp_path: Path) -> None:
    empty = tmp_path / "empty_patched"
    empty.mkdir()
    res = smoke_test_game(empty)
    assert res["ok"] is False

    tools = asyncio.run(mcp_server.mcp.list_tools())
    names = {t.name for t in tools}
    assert "smoke_test_game_tool" in names
    assert len(tools) >= 36


def test_extract_scripts_preserves_original_game_dir_from_vn_forge_json(tmp_path: Path) -> None:
    proj = tmp_path / "MyVN"
    orig = proj / "original"
    work = proj / "work"
    vntext = work / "vntext_json"
    orig.mkdir(parents=True)
    vntext.mkdir(parents=True)
    (orig / "game.exe").write_bytes(b"MZ")
    (vntext / "s1.json").write_text(json.dumps([{"message": "こんにちは"}]), encoding="utf-8")
    (proj / "vn-forge.json").write_text(
        json.dumps({"paths": {"source_dir": str(orig)}}), encoding="utf-8"
    )

    mcp_server.extract_scripts(
        source_dir=str(vntext),
        work_dir=str(work),
        project_id="my_vn",
        title="MyVN",
        adapter_id="builtin:json_passthrough",
    )
    meta = json.loads((work / "meta.json").read_text(encoding="utf-8"))
    assert Path(meta["source_dir"]) == orig.resolve()
    assert Path(meta["extra"]["original_game_dir"]) == orig.resolve()
    assert Path(meta["extra"]["extract_input_dir"]) == vntext.resolve()
