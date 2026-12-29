"""Generic JSON / TSV passthrough adapter for external extractors (VNTextPatch, custom scripts)."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

from ..schemas import ScriptDocument, ScriptEntry
from .base import EngineAdapter, ExtractionReport

TOKEN_RE = re.compile(r"\{[^{}]+\}|\[[^\[\]]+\]|\\n")


class JsonPassthroughAdapter(EngineAdapter):
    """Reads/writes standard JSON arrays (`[{"name": ..., "message": ...}]`) or TSV files."""

    adapter_id = "builtin:json_passthrough"

    def extract(
        self,
        source_dir: str | Path,
        project_id: str,
        source_lang: str = "ja",
        target_lang: str = "es-419",
    ) -> tuple[ScriptDocument, ExtractionReport]:
        root = Path(source_dir).resolve()
        report = ExtractionReport(adapter_id=self.adapter_id)
        entries: list[ScriptEntry] = []
        counter = 0

        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            ext = path.suffix.lower()
            rel = path.relative_to(root).as_posix()

            if ext == ".json":
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except Exception as exc:
                    report.warnings.append(f"Skipped invalid JSON {rel}: {exc}")
                    report.files_skipped.append(rel)
                    continue

                if not isinstance(data, list):
                    report.files_skipped.append(rel)
                    continue

                report.files_read.append(rel)
                for idx, item in enumerate(data):
                    if not isinstance(item, dict):
                        continue
                    orig = item.get("message") or item.get("original") or item.get("text")
                    if not isinstance(orig, str) or not orig.strip():
                        continue
                    speaker = item.get("name") or item.get("speaker")
                    counter += 1
                    entries.append(
                        ScriptEntry(
                            id=str(item.get("id") or f"json_{counter:06d}"),
                            file=rel,
                            scene=path.stem,
                            line_index=idx,
                            speaker=str(speaker) if speaker else None,
                            original=orig,
                            translation=str(item.get("translation") or ""),
                            tokens=TOKEN_RE.findall(orig),
                        )
                    )

            elif ext == ".tsv":
                report.files_read.append(rel)
                with path.open("r", encoding="utf-8", newline="") as f:
                    reader = csv.DictReader(f, delimiter="\t")
                    for idx, row in enumerate(reader):
                        orig = row.get("original") or row.get("jp") or row.get("message") or ""
                        if not orig.strip():
                            continue
                        counter += 1
                        entries.append(
                            ScriptEntry(
                                id=row.get("id") or f"tsv_{counter:06d}",
                                file=rel,
                                scene=path.stem,
                                line_index=idx,
                                speaker=row.get("speaker") or row.get("name") or None,
                                original=orig,
                                translation=row.get("translation") or row.get("es") or "",
                                tokens=TOKEN_RE.findall(orig),
                            )
                        )
            else:
                report.files_skipped.append(rel)

        report.entry_count = len(entries)
        doc = ScriptDocument(
            project_id=project_id,
            engine_id="json_passthrough",
            source_lang=source_lang,
            target_lang=target_lang,
            entries=entries,
        )
        return doc, report

    def inject(
        self,
        source_dir: str | Path,
        output_dir: str | Path,
        doc: ScriptDocument,
    ) -> dict[str, Any]:
        src = Path(source_dir).resolve()
        out = Path(output_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)

        by_file: dict[str, dict[int, ScriptEntry]] = {}
        for entry in doc.entries:
            by_file.setdefault(entry.file, {})[entry.line_index] = entry

        files_written = 0
        lines_replaced = 0

        for rel, replacements in by_file.items():
            orig_path = src / rel
            target_path = out / rel
            target_path.parent.mkdir(parents=True, exist_ok=True)

            if orig_path.suffix.lower() == ".json":
                data = json.loads(orig_path.read_text(encoding="utf-8"))
                for idx, entry in replacements.items():
                    if idx < len(data) and isinstance(data[idx], dict):
                        val = entry.translation or entry.original
                        if "message" in data[idx]:
                            data[idx]["message"] = val
                        elif "original" in data[idx]:
                            data[idx]["original"] = val
                        elif "text" in data[idx]:
                            data[idx]["text"] = val
                        lines_replaced += 1
                target_path.write_text(
                    json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
                )
                files_written += 1

            elif orig_path.suffix.lower() == ".tsv":
                with orig_path.open("r", encoding="utf-8", newline="") as f:
                    reader = csv.DictReader(f, delimiter="\t")
                    fieldnames = list(reader.fieldnames or [])
                    rows = list(reader)
                for idx, entry in replacements.items():
                    if idx < len(rows):
                        val = entry.translation or entry.original
                        for col in ("original", "jp", "message"):
                            if col in rows[idx]:
                                rows[idx][col] = val
                                break
                        lines_replaced += 1
                with target_path.open("w", encoding="utf-8", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter="\t")
                    writer.writeheader()
                    writer.writerows(rows)
                files_written += 1

        return {
            "files_written": files_written,
            "lines_replaced": lines_replaced,
            "output_dir": str(out),
        }
