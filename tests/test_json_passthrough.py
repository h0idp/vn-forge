"""Tests for JSON array & TSV passthrough adapter."""

import json
from pathlib import Path

from vn_forge.adapters import JsonPassthroughAdapter, run_roundtrip_test


def test_json_and_tsv_roundtrip(tmp_path: Path) -> None:
    src = tmp_path / "data"
    src.mkdir()
    (src / "scene01.json").write_text(
        json.dumps(
            [
                {"name": "Madoka", "message": "おはよう。"},
                {"message": "静かな朝だった。"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (src / "ui.tsv").write_text(
        "id\tspeaker\toriginal\nU01\t\tセーブ\nU02\t\tロード\n",
        encoding="utf-8",
    )

    adapter = JsonPassthroughAdapter()
    doc, report = adapter.extract(src, project_id="json-demo")
    assert report.entry_count == 4

    rt = run_roundtrip_test(adapter, src)
    assert rt["passed"] is True

    doc.entries[0].translation = "Buenos días."
    doc.entries[1].translation = "Era una mañana tranquila."
    doc.entries[2].translation = "Guardar"
    doc.entries[3].translation = "Cargar"

    out = tmp_path / "out"
    adapter.inject(src, out, doc)
    reloaded = json.loads((out / "scene01.json").read_text(encoding="utf-8"))
    assert reloaded[0]["message"] == "Buenos días."
    assert "Guardar" in (out / "ui.tsv").read_text(encoding="utf-8")
