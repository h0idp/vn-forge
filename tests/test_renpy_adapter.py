"""Tests for built-in Ren'Py adapter extraction, round-trip, and injection."""

from pathlib import Path

from vn_forge.adapters import RenPyAdapter, run_roundtrip_test

SAMPLE_SCRIPT = (
    'define m = Character("Madoka")\n'
    "init python:\n"
    '    secret = "skip me"\n'
    "\n"
    "label intro:\n"
    "    # comment line\n"
    '    "It rained softly."\n'
    '    m "おはよう、[player_name]！" with dissolve\n'
    '    m "She said \\"hello\\" today."\n'
    "    menu:\n"
    '        "Go inside":\n'
    '            m "Come on."\n'
    '        "Wait outside":\n'
    '            m "Suit yourself."\n'
)


def test_renpy_extract_roundtrip_and_inject(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "tl" / "es").mkdir(parents=True)
    (src / "tl" / "es" / "ignored.rpy").write_text('"ignored"\n', encoding="utf-8")
    (src / "script.rpy").write_text(SAMPLE_SCRIPT, encoding="utf-8")

    adapter = RenPyAdapter()
    doc, report = adapter.extract(src, project_id="demo")

    assert report.files_read == ["script.rpy"]
    assert report.files_skipped == ["tl/es/ignored.rpy"]
    assert len(doc.entries) == 7
    assert doc.entries[0].entry_type == "narration"
    assert doc.entries[1].speaker == "m"
    assert "[player_name]" in doc.entries[1].tokens
    assert doc.entries[3].entry_type == "choice"

    rt = run_roundtrip_test(adapter, src)
    assert rt["passed"] is True
    assert rt["byte_identical_files"] == 1

    # Translate and re-inject without touching src
    doc.entries[0].translation = "Llovía suavemente."
    doc.entries[1].translation = "¡Buenos días, [player_name]!"
    out = tmp_path / "out"
    info = adapter.inject(src, out, doc)
    assert info["lines_replaced"] == 7

    injected_text = (out / "script.rpy").read_text(encoding="utf-8")
    assert '"Llovía suavemente."' in injected_text
    assert 'm "¡Buenos días, [player_name]!" with dissolve' in injected_text
    assert 'secret = "skip me"' in injected_text
    assert (src / "script.rpy").read_text(encoding="utf-8") == SAMPLE_SCRIPT
