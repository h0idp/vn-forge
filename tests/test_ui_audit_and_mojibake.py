"""Tests for UI text/graphics auditing, Win32 mojibake detection, shim hook_modules auto-detect, and state project_id."""

from __future__ import annotations

import asyncio
import json
import struct
import zlib
from pathlib import Path

from vn_forge import mcp_server
from vn_forge.handoff import build_patch_manifest
from vn_forge.locale_shim import render_shim_ini, write_shim_config
from vn_forge.project import init_project
from vn_forge.smoke_test import detect_mojibake
from vn_forge.state import load_state
from vn_forge.ui_audit import audit_ui_assets


def _make_minimal_xp3(xp3_path: Path, entries: dict[str, bytes]) -> None:
    sig = b"XP3\r\n \n\x1a\x8bg\x01"
    idx_chunks = bytearray()
    with xp3_path.open("wb") as f:
        f.write(sig)
        f.write(struct.pack("<Q", 0))
        for rel, raw in entries.items():
            comp = zlib.compress(raw)
            off = f.tell()
            f.write(comp)
            adlr = zlib.adler32(raw) & 0xFFFFFFFF
            name16 = rel.encode("utf-16-le")
            info_b = struct.pack("<IQQH", 0, len(raw), len(comp), len(rel)) + name16
            segm_b = struct.pack("<IQQQ", 1, off, len(raw), len(comp))
            adlr_b = struct.pack("<I", adlr)
            fbody = (
                b"info" + struct.pack("<Q", len(info_b)) + info_b
                + b"segm" + struct.pack("<Q", len(segm_b)) + segm_b
                + b"adlr" + struct.pack("<Q", len(adlr_b)) + adlr_b
            )
            idx_chunks.extend(b"File" + struct.pack("<Q", len(fbody)) + fbody)
        idx_off = f.tell()
        comp_idx = zlib.compress(bytes(idx_chunks))
        f.write(b"\x01")
        f.write(struct.pack("<QQ", len(comp_idx), len(idx_chunks)))
        f.write(comp_idx)
        f.seek(len(sig))
        f.write(struct.pack("<Q", idx_off))


def test_detect_mojibake_catches_sjis_as_cp1252_and_allows_clean_spanish() -> None:
    assert detect_mojibake("ƒVƒXƒeƒ€(S)") == "sjis_as_cp1252_mojibake"
    assert detect_mojibake("•¶Žš•\\Ž¦(C)") == "sjis_as_cp1252_mojibake"
    assert detect_mojibake("‰æ–Ê(V)") == "sjis_as_cp1252_mojibake"
    assert detect_mojibake("ƒwƒ‹ƒv(H)") == "sjis_as_cp1252_mojibake"
    assert detect_mojibake("????") == "question_mark_replacement"

    # Clean Spanish / English / Japanese menu captions must NOT trigger false positives
    assert detect_mojibake("Sistema(&S)") is None
    assert detect_mojibake("Visualización(&C)") is None
    assert detect_mojibake("Pantalla(&V)") is None
    assert detect_mojibake("Ayuda(&H)") is None
    assert detect_mojibake("Taimanin Asagi Gaiden ~Chaos Arena Hen~") is None
    assert detect_mojibake("システム(&S)") is None


def test_audit_ui_assets_detects_missing_menus_tjs_and_xp3_images(tmp_path: Path) -> None:
    orig = tmp_path / "original"
    unpacked = tmp_path / "work" / "unpacked"
    work = tmp_path / "work"
    (unpacked / "system").mkdir(parents=True)
    orig.mkdir()

    # Create a Menus.tjs with Japanese menu items NOT extracted into scripts.json
    (unpacked / "system" / "Menus.tjs").write_bytes(
        'menu.add(new KAGMenuItem(this, "システム(&S)", 0));\n'
        'menu.add(new KAGMenuItem(this, "文字表示(&C)", 0));\n'
        'menu.add(new KAGMenuItem(this, "ヘルプ(&H)", 0));\n'.encode("cp932")
    )
    (unpacked / "system" / "YesNoDialog.tjs").write_bytes(
        'yesButton.caption = "はい";\nnoButton.caption = "いいえ";\n'.encode("cp932")
    )

    # Create a real XP3 archive containing graphical menu images
    _make_minimal_xp3(
        orig / "data.xp3",
        {
            "fgimage/title.bmp": b"BM_FAKE",
            "fgimage/submenu_p.png": b"\x89PNG_FAKE",
            "fgimage/save_sub.bmp": b"BM_FAKE",
            "fgimage/gallery.bmp": b"BM_FAKE",
            "bgimage/street.jpg": b"JPG_BG",
        },
    )

    # scripts.json only extracted dialogue, missing Menus.tjs and YesNoDialog.tjs
    (work / "scripts.json").write_text(
        json.dumps(
            {
                "entries": [
                    {"id": "newgame_0001", "file": "newgame.json", "original": "こんにちは", "translation": "Hola"}
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    report = audit_ui_assets(unpacked, original_dir=orig, work_dir=work)
    assert report["system_ui_scripts_count"] == 2
    assert report["missing_from_scripts_json_count"] == 2
    missing_paths = {m["path"] for m in report["missing_from_scripts_json"]}
    assert missing_paths == {"system/Menus.tjs", "system/YesNoDialog.tjs"}
    assert "data.xp3" in report["xp3_archives_inspected"]
    assert report["ui_image_candidates_count"] == 4
    assert "title_screen" in report["ui_image_candidates_by_category"]
    assert "save_load" in report["ui_image_candidates_by_category"]
    assert "menus_buttons" in report["ui_image_candidates_by_category"]
    assert "gallery_extras" in report["ui_image_candidates_by_category"]


def test_handoff_ignores_savedata_and_shim_ini_has_hook_menus(tmp_path: Path) -> None:
    orig = tmp_path / "original"
    patched = tmp_path / "patched"
    orig.mkdir()
    (patched / "savedata").mkdir(parents=True)
    (orig / "game.exe").write_bytes(b"MZ_TEST")
    (patched / "game.exe").write_bytes(b"MZ_TEST")
    (patched / "savedata" / "datasc.ksd").write_bytes(b"SAVE_STATE")
    (patched / "version.dll").write_bytes(b"SHIM")

    manifest = build_patch_manifest(
        project_id="demo",
        target_lang="es-419",
        original_dir=orig,
        patched_dir=patched,
        output_path=tmp_path / "work" / "patch_manifest.json",
        payload_dir=tmp_path / "work" / "payload",
    )
    added = {a["path"] for a in manifest["added_files"]}
    assert added == {"version.dll"}
    assert "savedata/datasc.ksd" not in added
    assert manifest["warnings"] == []

    ini_text = render_shim_ini()
    assert "hook_menus=true" in ini_text
    ini_path = write_shim_config(tmp_path / "ini_out", hook_menus=False)
    assert "hook_menus=false" in ini_path.read_text(encoding="utf-8")


def test_init_project_sets_canonical_project_id_in_run_state(tmp_path: Path) -> None:
    src = tmp_path / "raw_vn"
    (src / "game").mkdir(parents=True)
    (src / "game" / "script.rpy").write_text('label start:\n    "Hi"\n', encoding="utf-8")

    proj = tmp_path / "Taimanin Asagi Gaiden"
    res = init_project(proj, source_game_dir=src)
    assert res["ok"] is True
    st = load_state(proj / "work")
    assert st.project_id == "taimanin_asagi_gaiden"


def test_mcp_exposes_audit_ui_assets_tool() -> None:
    tools = asyncio.run(mcp_server.mcp.list_tools())
    names = {t.name for t in tools}
    assert "audit_ui_assets_tool" in names
    assert len(tools) >= 37
