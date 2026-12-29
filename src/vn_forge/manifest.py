"""Read-only SHA-256 source integrity manifest builder and verifier."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .schemas import utc_now_iso

CHUNK_SIZE = 1024 * 1024


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(CHUNK_SIZE)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def build_manifest(
    source_dir: str | Path,
    output_path: str | Path | None = None,
    ignore_globs: list[str] | None = None,
) -> dict[str, Any]:
    """Scan `source_dir` read-only and compute SHA-256 hashes for every file."""
    root = Path(source_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Source directory does not exist: {root}")

    ignore_globs = ignore_globs or []
    files: dict[str, dict[str, Any]] = {}
    total_bytes = 0

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if any(Path(rel).match(pattern) for pattern in ignore_globs):
            continue
        size = path.stat().st_size
        total_bytes += size
        files[rel] = {
            "sha256": sha256_file(path),
            "size": size,
        }

    manifest = {
        "schema_version": "1.0.0",
        "created_at": utc_now_iso(),
        "source_dir": str(root),
        "file_count": len(files),
        "total_bytes": total_bytes,
        "files": files,
    }

    if output_path is not None:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    return manifest


def verify_manifest(source_dir: str | Path, manifest_path: str | Path) -> dict[str, Any]:
    """Verify that `source_dir` remains untouched against a saved SHA-256 manifest."""
    root = Path(source_dir).resolve()
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    expected: dict[str, dict[str, Any]] = manifest.get("files", {})

    missing: list[str] = []
    modified: list[str] = []
    extra: list[str] = []

    seen: set[str] = set()
    for rel, info in expected.items():
        seen.add(rel)
        target = root / rel
        if not target.is_file():
            missing.append(rel)
            continue
        actual_hash = sha256_file(target)
        if actual_hash != info["sha256"]:
            modified.append(rel)

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if rel not in seen:
            extra.append(rel)

    return {
        "ok": not missing and not modified and not extra,
        "checked_files": len(expected),
        "missing": missing,
        "modified": modified,
        "extra": extra,
    }
