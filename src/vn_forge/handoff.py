"""Patch handoff manifest & payload bundle generator for the standalone Rust GUI patcher."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .manifest import sha256_file
from .schemas import utc_now_iso

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATCHER_DIR = REPO_ROOT / "patcher"


def sanitize_exe_stem(title: str) -> str:
    """Turn a game title into a clean Windows-safe executable filename stem."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", title).strip()
    cleaned = re.sub(r"\s+", "-", cleaned)
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip(".- ")
    return cleaned or "vn-forge"


def normalize_win_version(version: str) -> str:
    """Normalize semantic version (e.g. `1.0.0`) to 4-part Windows PE version (`1.0.0.0`)."""
    nums = re.findall(r"\d+", version)[:4]
    while len(nums) < 4:
        nums.append("0")
    return ".".join(nums)


def find_game_icon(source_dir: str | Path) -> Path | None:
    """Search `source_dir` (read-only) for a game `.ico` file, preferring top-level icons."""
    root = Path(source_dir)
    if not root.is_dir():
        return None
    preferred_names = ("icon.ico", "game.ico", "app.ico")
    top_icos = [p for p in sorted(root.iterdir()) if p.is_file() and p.suffix.lower() == ".ico"]
    for name in preferred_names:
        for p in top_icos:
            if p.name.lower() == name:
                return p.resolve()
    if top_icos:
        return top_icos[0].resolve()
    for p in sorted(root.rglob("*.ico")):
        if p.is_file():
            return p.resolve()
    return None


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


def build_rust_patcher(
    work_dir: str | Path,
    output_dir: str | Path | None = None,
    title: str | None = None,
    icon_path: str | Path | None = None,
    exe_name: str | None = None,
    version: str = "1.0.0.0",
    patcher_dir: str | Path | None = None,
    copy_payload: bool = True,
    timeout_s: int = 600,
) -> dict[str, Any]:
    """Compile a customized standalone Rust GUI `.exe` patcher with the game's name & icon."""
    wdir = Path(work_dir).resolve()
    pdir = Path(patcher_dir).resolve() if patcher_dir else DEFAULT_PATCHER_DIR
    if not (pdir / "Cargo.toml").is_file():
        raise FileNotFoundError(f"Rust patcher crate not found at: {pdir}")

    if not shutil.which("cargo"):
        return {
            "ok": False,
            "error": "Rust `cargo` was not found in PATH. Install Rust via https://rustup.rs/.",
        }

    meta_path = wdir / "meta.json"
    manifest_path = wdir / "patch_manifest.json"
    meta_data = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    manifest_data = (
        json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    )

    resolved_title = (
        title
        or manifest_data.get("title")
        or meta_data.get("title")
        or manifest_data.get("project_id")
        or meta_data.get("project_id")
        or "vn-forge Patch"
    )
    patch_display_title = (
        resolved_title if resolved_title.lower().endswith("patch") else f"{resolved_title} Patch"
    )
    resolved_exe_name = exe_name or f"{sanitize_exe_stem(resolved_title)}-Patch.exe"
    if not resolved_exe_name.lower().endswith(".exe"):
        resolved_exe_name += ".exe"

    resolved_icon: Path | None = None
    if icon_path:
        cand = Path(icon_path).resolve()
        if not cand.is_file():
            raise FileNotFoundError(f"Icon file not found: {cand}")
        resolved_icon = cand
    elif meta_data.get("source_dir"):
        resolved_icon = find_game_icon(meta_data["source_dir"])

    win_ver = normalize_win_version(version)
    env = os.environ.copy()
    env["VN_FORGE_PATCH_TITLE"] = patch_display_title
    env["VN_FORGE_PATCH_DESCRIPTION"] = f"{patch_display_title} — Standalone Visual Novel Patcher"
    env["VN_FORGE_PATCH_FILENAME"] = resolved_exe_name
    env["VN_FORGE_PATCH_VERSION"] = win_ver
    if resolved_icon is not None:
        env["VN_FORGE_PATCH_ICON"] = str(resolved_icon)
    else:
        env.pop("VN_FORGE_PATCH_ICON", None)

    proc = subprocess.run(
        ["cargo", "build", "--release"],
        cwd=str(pdir),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    if proc.returncode != 0:
        return {
            "ok": False,
            "returncode": proc.returncode,
            "stdout": proc.stdout[-3000:],
            "stderr": proc.stderr[-3000:],
        }

    built_exe = pdir / "target" / "release" / "vn-forge-patcher.exe"
    if not built_exe.is_file():
        return {
            "ok": False,
            "error": f"Expected compiled binary not found: {built_exe}",
        }

    out_dir = Path(output_dir).resolve() if output_dir else (wdir / "release")
    out_dir.mkdir(parents=True, exist_ok=True)
    final_exe = out_dir / resolved_exe_name
    shutil.copy2(built_exe, final_exe)

    payload_copied = False
    src_payload = wdir / "payload"
    if copy_payload and src_payload.is_dir():
        dst_payload = out_dir / "payload"
        if dst_payload.exists():
            shutil.rmtree(dst_payload)
        shutil.copytree(src_payload, dst_payload)
        payload_copied = True

    return {
        "ok": True,
        "title": patch_display_title,
        "version": win_ver,
        "icon_used": str(resolved_icon) if resolved_icon else None,
        "exe_path": str(final_exe),
        "exe_size_bytes": final_exe.stat().st_size,
        "exe_sha256": sha256_file(final_exe),
        "payload_copied": payload_copied,
        "output_dir": str(out_dir),
    }
