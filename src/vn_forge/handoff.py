"""Patch handoff manifest & payload bundle generator for the standalone Rust GUI patcher."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .manifest import sha256_file
from .schemas import utc_now_iso


def _make_xor_diff(orig_bytes: bytes, patched_bytes: bytes) -> bytes:
    """Compute reversible bytewise XOR diff (orig ^ patched, extended with trailing patched bytes)."""
    common = min(len(orig_bytes), len(patched_bytes))
    out = bytearray(len(patched_bytes))
    for i in range(common):
        out[i] = orig_bytes[i] ^ patched_bytes[i]
    if len(patched_bytes) > common:
        out[common:] = patched_bytes[common:]
    return bytes(out)


def build_patch_manifest(
    project_id: str,
    target_lang: str,
    original_dir: str | Path,
    patched_dir: str | Path,
    output_path: str | Path,
    title: str | None = None,
    payload_dir: str | Path | None = None,
    use_xor_diff: bool = True,
) -> dict[str, Any]:
    """Compare original vs patched builds, emit `patch_manifest.json`, and optionally build `payload/`."""
    orig_root = Path(original_dir).resolve()
    patch_root = Path(patched_dir).resolve()
    if not orig_root.is_dir():
        raise FileNotFoundError(f"Original directory not found: {orig_root}")
    if not patch_root.is_dir():
        raise FileNotFoundError(f"Patched directory not found: {patch_root}")

    pdir = Path(payload_dir).resolve() if payload_dir is not None else None
    if pdir is not None:
        (pdir / "files").mkdir(parents=True, exist_ok=True)

    modified_files: list[dict[str, Any]] = []
    added_files: list[dict[str, Any]] = []
    source_integrity: dict[str, str] = {}

    for patched_file in sorted(patch_root.rglob("*")):
        if not patched_file.is_file():
            continue
        rel = patched_file.relative_to(patch_root).as_posix()
        orig_file = orig_root / rel
        patched_hash = sha256_file(patched_file)
        patched_size = patched_file.stat().st_size

        if not orig_file.is_file():
            payload_rel = f"files/{rel}"
            if pdir is not None:
                dst = pdir / payload_rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(patched_file, dst)
            added_files.append(
                {
                    "path": rel,
                    "sha256": patched_hash,
                    "size": patched_size,
                    "strategy": "add",
                    "payload_file": payload_rel,
                }
            )
            continue

        orig_hash = sha256_file(orig_file)
        if orig_hash != patched_hash:
            source_integrity[rel] = orig_hash
            strategy = "xor_diff" if use_xor_diff else "replace"
            payload_rel = f"files/{rel}.xordiff" if use_xor_diff else f"files/{rel}"
            if pdir is not None:
                dst = pdir / payload_rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if use_xor_diff:
                    diff_bytes = _make_xor_diff(orig_file.read_bytes(), patched_file.read_bytes())
                    dst.write_bytes(diff_bytes)
                else:
                    shutil.copy2(patched_file, dst)
            modified_files.append(
                {
                    "path": rel,
                    "original_sha256": orig_hash,
                    "patched_sha256": patched_hash,
                    "original_size": orig_file.stat().st_size,
                    "patched_size": patched_size,
                    "strategy": strategy,
                    "payload_file": payload_rel,
                }
            )

    payload = {
        "schema_version": "1.0.0",
        "generated_at": utc_now_iso(),
        "project_id": project_id,
        "title": title or project_id,
        "target_lang": target_lang,
        "source_integrity": source_integrity,
        "modified_count": len(modified_files),
        "added_count": len(added_files),
        "modified_files": modified_files,
        "added_files": added_files,
    }

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    manifest_text = json.dumps(payload, indent=2, ensure_ascii=False)
    out.write_text(manifest_text, encoding="utf-8")
    if pdir is not None:
        (pdir / "patch_manifest.json").write_text(manifest_text, encoding="utf-8")
    return payload
