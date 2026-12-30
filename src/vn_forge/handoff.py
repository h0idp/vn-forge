"""Patch handoff manifest, self-contained payload bundler & per-game Rust GUI patcher builder."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .icon_extract import extract_icon_from_pe, find_primary_game_exe, ico_to_rgba
from .manifest import sha256_file
from .schemas import utc_now_iso

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATCHER_DIR = REPO_ROOT / "patcher"

RUNTIME_LOG_SUFFIXES = (".console.log", ".dmp", ".tmp", ".ksd", ".save")
RUNTIME_LOG_NAMES = {
    "traceback.txt",
    "log.txt",
    "errors.txt",
    "output_log.txt",
    "crash.log",
    "persistent",
    "thumbs.db",
    "desktop.ini",
}
RUNTIME_EPHEMERAL_DIR_PREFIXES = ("savedata/", "saves/", "shader_cache/")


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


def _is_ephemeral_runtime_artifact(rel_posix: str) -> bool:
    low = rel_posix.lower()
    if any(low.startswith(pref) for pref in RUNTIME_EPHEMERAL_DIR_PREFIXES):
        return True
    name = low.rsplit("/", 1)[-1]
    if name in RUNTIME_LOG_NAMES:
        return True
    return any(name.endswith(suf) for suf in RUNTIME_LOG_SUFFIXES)


def find_game_icon(
    source_dir: str | Path,
    extract_to: str | Path | None = None,
) -> Path | None:
    """Locate a game `.ico` inside `source_dir`, or extract the primary PE icon from the game's `.exe`."""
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

    # Fallback: extract RT_GROUP_ICON / RT_ICON directly from the main game executable
    if extract_to is not None:
        primary_exe = find_primary_game_exe(root)
        if primary_exe is not None:
            extracted = extract_icon_from_pe(primary_exe, extract_to)
            if extracted is not None:
                return extracted
        for exe in sorted(root.glob("*.exe")):
            if exe.resolve() == primary_exe:
                continue
            extracted = extract_icon_from_pe(exe, extract_to)
            if extracted is not None:
                return extracted
    return None


def _resolve_original_game_dir(wdir: Path, meta_data: dict[str, Any]) -> Path | None:
    """Resolve the real untouched `original/` directory even when `meta.source_dir` was an intermediate JSON dir."""
    candidates: list[str] = []

    # 1. Sibling `vn-forge.json` (created by `init_project`)
    proj_cfg = wdir.parent / "vn-forge.json"
    if proj_cfg.is_file():
        try:
            cfg = json.loads(proj_cfg.read_text(encoding="utf-8"))
            src = cfg.get("paths", {}).get("source_dir")
            if src:
                candidates.append(src)
        except Exception:
            pass

    # 2. `work/source_manifest.json`
    manifest_src = wdir / "source_manifest.json"
    if manifest_src.is_file():
        try:
            sm = json.loads(manifest_src.read_text(encoding="utf-8"))
            if sm.get("source_dir"):
                candidates.append(sm["source_dir"])
        except Exception:
            pass

    # 3. `meta.json` (`extra.original_game_dir` then `source_dir`)
    extra_orig = (meta_data.get("extra") or {}).get("original_game_dir")
    if extra_orig:
        candidates.append(str(extra_orig))
    if meta_data.get("source_dir"):
        candidates.append(str(meta_data["source_dir"]))

    # Prefer directories that actually contain a `.exe` or `.ico`
    valid_dirs: list[Path] = []
    for c in candidates:
        p = Path(c)
        if p.is_dir():
            valid_dirs.append(p.resolve())
            if any(x.suffix.lower() in (".exe", ".ico") for x in p.iterdir() if x.is_file()):
                return p.resolve()
    return valid_dirs[0] if valid_dirs else None


def _make_xor_diff(orig_bytes: bytes, patched_bytes: bytes) -> bytes:
    """Compute reversible bytewise XOR diff (orig ^ patched, extended with trailing patched bytes)."""
    common = min(len(orig_bytes), len(patched_bytes))
    out = bytearray(len(patched_bytes))
    for i in range(common):
        out[i] = orig_bytes[i] ^ patched_bytes[i]
    if len(patched_bytes) > common:
        out[common:] = patched_bytes[common:]
    return bytes(out)


def _select_anchor_files_for_integrity(orig_root: Path) -> list[Path]:
    """Select key identifying files from `orig_root` so `source_integrity` is never empty."""
    top_files = [p for p in sorted(orig_root.iterdir()) if p.is_file()]
    anchors: list[Path] = []

    primary_exe = find_primary_game_exe(orig_root)
    if primary_exe is not None:
        anchors.append(primary_exe)

    for p in top_files:
        if p.resolve() in {a.resolve() for a in anchors}:
            continue
        if p.suffix.lower() in (".exe", ".dll") and p.stat().st_size <= 50 * 1024 * 1024:
            anchors.append(p)
        if len(anchors) >= 3:
            break

    if not anchors:
        # Non-Windows or script-only layouts: anchor up to 3 small/medium files
        all_files = sorted(
            (p for p in orig_root.rglob("*") if p.is_file()),
            key=lambda p: p.stat().st_size,
        )
        anchors.extend(all_files[:3])
    return anchors


def build_patch_manifest(
    project_id: str,
    target_lang: str,
    original_dir: str | Path,
    patched_dir: str | Path,
    output_path: str | Path,
    title: str | None = None,
    payload_dir: str | Path | None = None,
    use_xor_diff: bool = True,
    ignore_runtime_logs: bool = True,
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
        if (pdir / "files").exists():
            shutil.rmtree(pdir / "files")
        (pdir / "files").mkdir(parents=True, exist_ok=True)

    modified_files: list[dict[str, Any]] = []
    added_files: list[dict[str, Any]] = []
    source_integrity: dict[str, str] = {}
    warnings: list[str] = []

    for patched_file in sorted(patch_root.rglob("*")):
        if not patched_file.is_file():
            continue
        rel = patched_file.relative_to(patch_root).as_posix()
        orig_file = orig_root / rel
        patched_hash = sha256_file(patched_file)
        patched_size = patched_file.stat().st_size

        if not orig_file.is_file():
            if ignore_runtime_logs and _is_ephemeral_runtime_artifact(rel):
                continue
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
                    # Warn when a huge repacked archive shifts offsets and yields a high-entropy diff
                    if len(diff_bytes) >= 20 * 1024 * 1024:
                        sample = diff_bytes[: min(len(diff_bytes), 2 * 1024 * 1024)]
                        nonzero_ratio = sum(1 for b in sample if b != 0) / max(len(sample), 1)
                        if nonzero_ratio > 0.40:
                            warnings.append(
                                f"Large high-entropy XOR diff on '{rel}' ({len(diff_bytes) / (1024*1024):.1f} MB, "
                                f"{nonzero_ratio:.0%} non-zero). Full archive repacking shifted internal offsets and will bloat "
                                "the self-contained patcher .exe. Prefer engine override archives (e.g. KiriKiri patch.xp3 "
                                "after fixing '#' -> '>' in Initialize.tjs) or offset-preserving surgical patching."
                            )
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

    # Always anchor key original game files in `source_integrity` (even for 0-mod / add-only patches)
    # so the standalone patcher strictly verifies the user selected the right game folder.
    for anchor in _select_anchor_files_for_integrity(orig_root):
        rel = anchor.relative_to(orig_root).as_posix()
        if rel not in source_integrity:
            source_integrity[rel] = sha256_file(anchor)

    primary_exe = find_primary_game_exe(orig_root)
    includes_shim = any(
        Path(a["path"]).name.lower() == "version.dll" for a in added_files
    )

    payload = {
        "schema_version": "1.0.0",
        "generated_at": utc_now_iso(),
        "project_id": project_id,
        "title": title or project_id,
        "target_lang": target_lang,
        "languages": [target_lang],
        "game_exe": primary_exe.name if primary_exe is not None else None,
        "includes_locale_shim": includes_shim,
        "source_integrity": source_integrity,
        "modified_count": len(modified_files),
        "added_count": len(added_files),
        "modified_files": modified_files,
        "added_files": added_files,
        "warnings": warnings,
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
    embed_payload: bool = True,
    copy_payload: bool = False,
    timeout_s: int = 600,
) -> dict[str, Any]:
    """Compile a self-contained standalone Rust GUI `.exe` patcher embedding the payload, game name & `.ico` icon."""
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
    game_display_title = (
        resolved_title[:-6].strip()
        if resolved_title.lower().endswith(" patch")
        else resolved_title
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
    else:
        real_orig = _resolve_original_game_dir(wdir, meta_data)
        if real_orig is not None:
            resolved_icon = find_game_icon(real_orig, extract_to=wdir / "game_icon.ico")

    src_payload = wdir / "payload"
    payload_embedded = False
    if embed_payload and (src_payload / "patch_manifest.json").is_file():
        payload_embedded = True

    win_ver = normalize_win_version(version)
    env = os.environ.copy()
    env["VN_FORGE_GAME_TITLE"] = game_display_title
    env["VN_FORGE_PATCH_TITLE"] = patch_display_title
    env["VN_FORGE_PATCH_DESCRIPTION"] = f"{patch_display_title} — Standalone Visual Novel Patcher"
    env["VN_FORGE_PATCH_FILENAME"] = resolved_exe_name
    env["VN_FORGE_PATCH_VERSION"] = win_ver
    if resolved_icon is not None:
        env["VN_FORGE_PATCH_ICON"] = str(resolved_icon)
        rgba_decoded = ico_to_rgba(resolved_icon)
        if rgba_decoded is not None:
            iw, ih, rgba_bytes = rgba_decoded
            rgba_file = wdir / "game_icon.rgba"
            rgba_file.write_bytes(rgba_bytes)
            env["VN_FORGE_PATCH_ICON_RGBA"] = str(rgba_file)
            env["VN_FORGE_PATCH_ICON_W"] = str(iw)
            env["VN_FORGE_PATCH_ICON_H"] = str(ih)
        else:
            for k in ("VN_FORGE_PATCH_ICON_RGBA", "VN_FORGE_PATCH_ICON_W", "VN_FORGE_PATCH_ICON_H"):
                env.pop(k, None)
    else:
        for k in ("VN_FORGE_PATCH_ICON", "VN_FORGE_PATCH_ICON_RGBA", "VN_FORGE_PATCH_ICON_W", "VN_FORGE_PATCH_ICON_H"):
            env.pop(k, None)
    if payload_embedded:
        env["VN_FORGE_EMBED_PAYLOAD_DIR"] = str(src_payload)
    else:
        env.pop("VN_FORGE_EMBED_PAYLOAD_DIR", None)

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
    if copy_payload and src_payload.is_dir():
        dst_payload = out_dir / "payload"
        if dst_payload.exists():
            shutil.rmtree(dst_payload)
        shutil.copytree(src_payload, dst_payload)
        payload_copied = True

    return {
        "ok": True,
        "title": patch_display_title,
        "game_title": game_display_title,
        "version": win_ver,
        "icon_used": str(resolved_icon) if resolved_icon else None,
        "exe_path": str(final_exe),
        "exe_size_bytes": final_exe.stat().st_size,
        "exe_sha256": sha256_file(final_exe),
        "payload_embedded": payload_embedded,
        "payload_copied": payload_copied,
        "output_dir": str(out_dir),
    }
