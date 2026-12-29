"""Visual novel engine fingerprinting, registry loading, and adapter quarantine."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

DEFAULT_REGISTRY_PATH = Path(__file__).resolve().parents[2] / "engines" / "registry.json"
DEFAULT_QUARANTINE_DIR = Path(__file__).resolve().parents[2] / "engines" / "quarantine"


def load_registry(registry_path: str | Path | None = None) -> dict[str, Any]:
    path = Path(registry_path) if registry_path else DEFAULT_REGISTRY_PATH
    return json.loads(path.read_text(encoding="utf-8"))


def detect_engine(
    game_dir: str | Path,
    registry_path: str | Path | None = None,
    max_scan_files: int = 5000,
) -> dict[str, Any]:
    """Fingerprint a game directory against `engines/registry.json`."""
    root = Path(game_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Game directory does not exist: {root}")

    registry = load_registry(registry_path)
    rel_files: set[str] = set()
    rel_files_lower: set[str] = set()
    rel_dirs_lower: set[str] = set()
    ext_counts: dict[str, int] = {}

    scanned = 0
    for path in root.rglob("*"):
        if scanned >= max_scan_files:
            break
        rel = path.relative_to(root).as_posix()
        rel_l = rel.lower()
        if path.is_dir():
            rel_dirs_lower.add(rel_l)
            continue
        scanned += 1
        rel_files.add(rel)
        rel_files_lower.add(rel_l)
        ext = path.suffix.lower()
        if ext:
            ext_counts[ext] = ext_counts.get(ext, 0) + 1

    candidates: list[dict[str, Any]] = []
    for eng in registry.get("engines", []):
        score = 0
        evidence: list[str] = []

        for marker_file in eng.get("files", []):
            mf_l = marker_file.lower()
            if mf_l in rel_files_lower or any(
                f.endswith("/" + mf_l) for f in rel_files_lower
            ):
                score += 50
                evidence.append(f"file:{marker_file}")

        for marker_dir in eng.get("directories", []):
            md_l = marker_dir.lower()
            if md_l in rel_dirs_lower or (
                md_l == root.name.lower()
                and any(e.lower() in ext_counts for e in eng.get("extensions", []))
            ):
                score += 20
                evidence.append(f"dir:{marker_dir}")

        for ext in eng.get("extensions", []):
            ext_l = ext.lower()
            count = ext_counts.get(ext_l, 0)
            if count > 0:
                score += min(30, 10 + count)
                evidence.append(f"ext:{ext_l}({count})")

        if score > 0:
            candidates.append(
                {
                    "id": eng["id"],
                    "name": eng["name"],
                    "family": eng.get("family", ""),
                    "adapter": eng.get("adapter", ""),
                    "encoding": eng.get("encoding", "utf-8"),
                    "external_tools": eng.get("external_tools", []),
                    "notes": eng.get("notes", ""),
                    "score": score,
                    "evidence": evidence,
                }
            )

    candidates.sort(key=lambda item: item["score"], reverse=True)
    top = candidates[0] if candidates else None

    return {
        "game_dir": str(root),
        "scanned_files": scanned,
        "detected": top["id"] if top and top["score"] >= 25 else "unknown",
        "confidence": (
            "high"
            if top and top["score"] >= 60
            else "medium"
            if top and top["score"] >= 25
            else "low"
        ),
        "top_match": top,
        "candidates": candidates[:5],
        "extension_summary": dict(
            sorted(ext_counts.items(), key=lambda kv: kv[1], reverse=True)[:15]
        ),
    }


def register_quarantined_adapter(
    engine_id: str,
    adapter_script_path: str | Path,
    metadata: dict[str, Any],
    quarantine_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Store a newly created adapter in quarantine pending round-trip + review."""
    qdir = Path(quarantine_dir) if quarantine_dir else DEFAULT_QUARANTINE_DIR
    target_dir = qdir / engine_id
    target_dir.mkdir(parents=True, exist_ok=True)

    src = Path(adapter_script_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Adapter script not found: {src}")

    dest_script = target_dir / src.name
    shutil.copy2(src, dest_script)

    meta_payload = {
        "engine_id": engine_id,
        "script": src.name,
        "status": "quarantined",
        "roundtrip_verified": False,
        "metadata": metadata,
    }
    meta_path = target_dir / "adapter_meta.json"
    meta_path.write_text(json.dumps(meta_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "status": "quarantined",
        "engine_id": engine_id,
        "quarantine_path": str(target_dir),
        "meta_path": str(meta_path),
    }


def promote_quarantined_adapter(
    engine_id: str,
    roundtrip_verified: bool,
    quarantine_dir: str | Path | None = None,
    registry_path: str | Path | None = None,
) -> dict[str, Any]:
    """Promote a verified quarantine adapter into `engines/registry.json`."""
    if not roundtrip_verified:
        return {
            "promoted": False,
            "reason": "Cannot promote adapter until round-trip verification passes.",
        }

    qdir = Path(quarantine_dir) if quarantine_dir else DEFAULT_QUARANTINE_DIR
    meta_path = qdir / engine_id / "adapter_meta.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"Quarantine metadata not found for engine '{engine_id}'")

    meta_payload = json.loads(meta_path.read_text(encoding="utf-8"))
    reg_path = Path(registry_path) if registry_path else DEFAULT_REGISTRY_PATH
    registry = load_registry(reg_path)

    entry = dict(meta_payload.get("metadata", {}))
    entry["id"] = engine_id
    entry.setdefault("name", engine_id)
    entry.setdefault("adapter", f"custom:{engine_id}")

    engines = registry.setdefault("engines", [])
    existing_idx = next((i for i, e in enumerate(engines) if e.get("id") == engine_id), None)
    if existing_idx is not None:
        engines[existing_idx] = entry
    else:
        engines.append(entry)

    reg_path.write_text(json.dumps(registry, indent=2, ensure_ascii=False), encoding="utf-8")
    meta_payload["status"] = "promoted"
    meta_payload["roundtrip_verified"] = True
    meta_path.write_text(json.dumps(meta_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "promoted": True,
        "engine_id": engine_id,
        "registry_path": str(reg_path),
    }
