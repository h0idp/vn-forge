"""Base adapter interface and round-trip verification harness."""

from __future__ import annotations

import shutil
import tempfile
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..manifest import sha256_file
from ..schemas import ScriptDocument


@dataclass
class ExtractionReport:
    """Summary of read vs. skipped files during extraction."""

    adapter_id: str
    files_read: list[str] = field(default_factory=list)
    files_skipped: list[str] = field(default_factory=list)
    entry_count: int = 0
    warnings: list[str] = field(default_factory=list)


class EngineAdapter(ABC):
    """Abstract interface implemented by all vn-forge engine adapters."""

    adapter_id: str = "base"

    @abstractmethod
    def extract(
        self,
        source_dir: str | Path,
        project_id: str,
        source_lang: str = "ja",
        target_lang: str = "es-419",
    ) -> tuple[ScriptDocument, ExtractionReport]:
        """Extract translatable lines from `source_dir` without modifying it."""

    @abstractmethod
    def inject(
        self,
        source_dir: str | Path,
        output_dir: str | Path,
        doc: ScriptDocument,
    ) -> dict[str, Any]:
        """Write translated scripts into `output_dir` using `source_dir` as read-only template."""


def run_roundtrip_test(
    adapter: EngineAdapter,
    source_dir: str | Path,
    project_id: str = "roundtrip-check",
) -> dict[str, Any]:
    """Extract unmodified text, re-inject with original text, and verify byte/entry parity.

    This is the mandatory safety gate before translating a single line.
    """
    src = Path(source_dir).resolve()
    doc, report = adapter.extract(src, project_id=project_id)

    # Set translation = original for identity round-trip
    for entry in doc.entries:
        entry.translation = entry.original

    with tempfile.TemporaryDirectory(prefix="vn_forge_rt_") as tmp:
        out_dir = Path(tmp) / "reinjected"
        inject_info = adapter.inject(src, out_dir, doc)
        doc2, report2 = adapter.extract(out_dir, project_id=project_id)

        diffs: list[dict[str, Any]] = []
        if len(doc.entries) != len(doc2.entries):
            diffs.append(
                {
                    "type": "entry_count_mismatch",
                    "before": len(doc.entries),
                    "after": len(doc2.entries),
                }
            )
        else:
            for e1, e2 in zip(doc.entries, doc2.entries):
                if e1.original != e2.original or e1.speaker != e2.speaker:
                    diffs.append(
                        {
                            "type": "entry_mismatch",
                            "id": e1.id,
                            "before": e1.original,
                            "after": e2.original,
                        }
                    )
                    if len(diffs) >= 20:
                        break

        byte_identical_files = 0
        byte_changed_files: list[str] = []
        for rel in report.files_read:
            orig_f = src / rel
            new_f = out_dir / rel
            if orig_f.is_file() and new_f.is_file():
                if sha256_file(orig_f) == sha256_file(new_f):
                    byte_identical_files += 1
                else:
                    byte_changed_files.append(rel)

        return {
            "passed": len(diffs) == 0 and len(doc.entries) > 0,
            "adapter_id": adapter.adapter_id,
            "entries_extracted": len(doc.entries),
            "entries_after_roundtrip": len(doc2.entries),
            "files_read": len(report.files_read),
            "byte_identical_files": byte_identical_files,
            "byte_changed_files": byte_changed_files,
            "diffs": diffs,
            "inject_info": inject_info,
        }
