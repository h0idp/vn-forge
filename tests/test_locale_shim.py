"""Tests for zero-Locale-Emulator compatibility assessment and proxy DLL shim config/build helpers."""

from __future__ import annotations

import asyncio
import shutil
import sys
from pathlib import Path

from vn_forge import mcp_server
from vn_forge.locale_shim import PRESETS, render_shim_ini, write_shim_config
from vn_forge.re_tools import assess_locale_compatibility


def test_render_and_write_shim_ini_presets(tmp_path: Path) -> None:
    ini_path = write_shim_config(
        output_dir=tmp_path,
        preset="cp932_with_latin_font",
        face_name="Noto Sans",
        private_font="fonts/NotoSans-Regular.ttf",
        hook_modules=["MainSystem.dll", "EngineCore.dll"],
    )
    assert ini_path.is_file()
    text = ini_path.read_text(encoding="utf-8")
    assert "codepage=932" in text
    assert "lcid=1041" in text
    assert "charset=0" in text
    assert "face_name=Noto Sans" in text
    assert "private_font=fonts/NotoSans-Regular.ttf" in text
    assert "hook_modules=MainSystem.dll, EngineCore.dll" in text
    assert "hook_file_paths=true" in text

    rendered = render_shim_ini(codepage=1252, lcid=1033, charset=0, hook_file_paths=False)
    assert "codepage=1252" in rendered
    assert "hook_file_paths=false" in rendered
    assert "cp1252_western" in PRESETS


def test_assess_locale_compatibility_clean_and_non_ascii(tmp_path: Path) -> None:
    clean_dir = tmp_path / "clean_renpy"
    (clean_dir / "game").mkdir(parents=True)
    (clean_dir / "game" / "script.rpy").write_text('label start:\n    "Hi"\n', encoding="utf-8")

    rep_clean = assess_locale_compatibility(clean_dir)
    assert rep_clean["locale_risk"] == "low"
    assert rep_clean["recommended_action"] == "none"

    jp_dir = tmp_path / "jp_named_assets"
    jp_dir.mkdir()
    (jp_dir / "シナリオ.txt").write_text("テスト", encoding="utf-8")
    if sys.platform == "win32":
        shutil.copy2(sys.executable, jp_dir / "game.exe")

    rep_jp = assess_locale_compatibility(jp_dir)
    assert rep_jp["non_ascii_filenames_count"] == 1
    assert rep_jp["locale_risk"] in ("medium", "high")
    if sys.platform == "win32":
        assert rep_jp["recommended_arch"] in ("x86", "x64")
        assert len(rep_jp["pe_files_inspected"]) == 1


def test_mcp_exposes_locale_shim_tools() -> None:
    tools = asyncio.run(mcp_server.mcp.list_tools())
    names = {t.name for t in tools}
    assert "assess_locale_compat_tool" in names
    assert "build_locale_shim_tool" in names
    assert len(tools) >= 34
