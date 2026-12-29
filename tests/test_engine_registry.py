"""Tests for engine fingerprinting and quarantine/promotion lifecycle."""

import json
from pathlib import Path

from vn_forge.engine_registry import (
    detect_engine,
    promote_quarantined_adapter,
    register_quarantined_adapter,
)


def test_detect_renpy(tmp_path: Path) -> None:
    (tmp_path / "renpy").mkdir()
    (tmp_path / "renpy" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "game").mkdir()
    (tmp_path / "game" / "script.rpy").write_text('label start:\n    "Hi"\n', encoding="utf-8")

    res = detect_engine(tmp_path)
    assert res["detected"] == "renpy"
    assert res["confidence"] == "high"


def test_detect_kirikiri(tmp_path: Path) -> None:
    (tmp_path / "data.xp3").write_bytes(b"XP3")
    (tmp_path / "krkr.eXe").write_bytes(b"MZ")
    res = detect_engine(tmp_path)
    assert res["detected"] == "kirikiri"
    assert res["confidence"] == "high"


def test_detect_stack_overflow(tmp_path: Path) -> None:
    (tmp_path / "PACK").mkdir()
    (tmp_path / "PACK" / "SCRIPT.cmp").write_bytes(b"CMP")
    (tmp_path / "PACK" / "GRAPHIC.cmp").write_bytes(b"CMP")
    (tmp_path / "MainSystem.dll").write_bytes(b"MZ")
    res = detect_engine(tmp_path)
    assert res["detected"] == "stack_overflow"


def test_detect_unknown(tmp_path: Path) -> None:
    (tmp_path / "mystery.xyz123").write_bytes(b"???")
    res = detect_engine(tmp_path)
    assert res["detected"] == "unknown"


def test_quarantine_and_promote(tmp_path: Path) -> None:
    reg_path = tmp_path / "registry.json"
    reg_path.write_text(json.dumps({"schema_version": "1.0.0", "engines": []}), encoding="utf-8")
    q_dir = tmp_path / "quarantine"
    adapter_file = tmp_path / "custom_eng.py"
    adapter_file.write_text("# dummy adapter\n", encoding="utf-8")

    q_res = register_quarantined_adapter(
        engine_id="custom_demo",
        adapter_script_path=adapter_file,
        metadata={"name": "Custom Demo", "extensions": [".cdm"]},
        quarantine_dir=q_dir,
    )
    assert q_res["status"] == "quarantined"

    # Must block promotion if roundtrip_verified is False
    blocked = promote_quarantined_adapter(
        engine_id="custom_demo",
        roundtrip_verified=False,
        quarantine_dir=q_dir,
        registry_path=reg_path,
    )
    assert blocked["promoted"] is False

    # Allow promotion once verified
    promoted = promote_quarantined_adapter(
        engine_id="custom_demo",
        roundtrip_verified=True,
        quarantine_dir=q_dir,
        registry_path=reg_path,
    )
    assert promoted["promoted"] is True
    updated = json.loads(reg_path.read_text(encoding="utf-8"))
    assert len(updated["engines"]) == 1
    assert updated["engines"][0]["id"] == "custom_demo"
