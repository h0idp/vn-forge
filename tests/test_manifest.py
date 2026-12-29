"""Tests for SHA-256 read-only source manifest builder and verifier."""

from pathlib import Path

from vn_forge.manifest import build_manifest, verify_manifest


def test_build_and_verify_manifest(tmp_path: Path) -> None:
    game_dir = tmp_path / "game"
    (game_dir / "sub").mkdir(parents=True)
    (game_dir / "a.txt").write_text("hello", encoding="utf-8")
    (game_dir / "sub" / "b.txt").write_text("world", encoding="utf-8")
    manifest_path = tmp_path / "source_manifest.json"

    man = build_manifest(game_dir, manifest_path)
    assert man["file_count"] == 2
    assert manifest_path.is_file()

    ok_res = verify_manifest(game_dir, manifest_path)
    assert ok_res["ok"] is True
    assert ok_res["checked_files"] == 2

    # Tamper with file and add extra
    (game_dir / "a.txt").write_text("tampered", encoding="utf-8")
    (game_dir / "extra.txt").write_text("oops", encoding="utf-8")
    (game_dir / "sub" / "b.txt").unlink()

    bad_res = verify_manifest(game_dir, manifest_path)
    assert bad_res["ok"] is False
    assert bad_res["modified"] == ["a.txt"]
    assert bad_res["missing"] == ["sub/b.txt"]
    assert bad_res["extra"] == ["extra.txt"]
