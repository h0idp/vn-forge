"""Managed external tool catalog, on-demand downloader/installer, and safe runner.

Keeps third-party binaries out of Git (`tools/bin/` is gitignored) while letting
users and AI agents install and invoke common VN extraction tools in one step,
and register newly discovered open-source tools into `tools/catalog.json`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CATALOG_PATH = REPO_ROOT / "tools" / "catalog.json"
DEFAULT_BIN_DIR = REPO_ROOT / "tools" / "bin"

USER_AGENT = "vn-forge/0.1.0"


def load_tool_catalog(catalog_path: str | Path | None = None) -> dict[str, Any]:
    path = Path(catalog_path) if catalog_path else DEFAULT_CATALOG_PATH
    if not path.is_file():
        return {"schema_version": "1.0.0", "tools": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_tool_catalog(data: dict[str, Any], catalog_path: str | Path | None = None) -> Path:
    path = Path(catalog_path) if catalog_path else DEFAULT_CATALOG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _find_binary_in_dir(tool_dir: Path, candidates: list[str]) -> Path | None:
    if not tool_dir.is_dir():
        return None
    cand_lower = [c.lower() for c in candidates]
    # Direct children first, then recursive search
    for c in candidates:
        direct = tool_dir / c
        if direct.is_file():
            return direct
    for p in sorted(tool_dir.rglob("*")):
        if p.is_file() and p.name.lower() in cand_lower:
            return p
    return None


def resolve_tool_executable(
    tool_id: str,
    catalog_path: str | Path | None = None,
    bin_dir: str | Path | None = None,
) -> tuple[str | None, bool]:
    """Return `(resolved_path, is_python_script)` for `tool_id`."""
    catalog = load_tool_catalog(catalog_path).get("tools", {})
    info = catalog.get(tool_id, {})
    is_py = bool(info.get("python_script", False))

    env_key = info.get("env") or f"{tool_id.upper().replace('-', '_')}_EXE"
    env_val = os.environ.get(env_key)
    if env_val and Path(env_val).is_file():
        return str(Path(env_val).resolve()), is_py or env_val.lower().endswith(".py")

    candidates = list(info.get("binary_candidates") or [])
    if info.get("binary") and info["binary"] not in candidates:
        candidates.insert(0, info["binary"])
    if not candidates:
        candidates = [tool_id, f"{tool_id}.exe", f"{tool_id}.py"]

    bdir = Path(bin_dir) if bin_dir else DEFAULT_BIN_DIR
    found_local = _find_binary_in_dir(bdir / tool_id, candidates)
    if found_local is not None:
        return str(found_local.resolve()), is_py or found_local.suffix.lower() == ".py"

    for name in candidates:
        which = shutil.which(name)
        if which:
            return str(Path(which).resolve()), is_py or which.lower().endswith(".py")

    return None, is_py


def check_all_tools(
    catalog_path: str | Path | None = None,
    bin_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Return availability, resolved path, and metadata for every tool in `tools/catalog.json`."""
    catalog = load_tool_catalog(catalog_path).get("tools", {})
    status: dict[str, Any] = {}
    for tool_id, info in catalog.items():
        exe, is_py = resolve_tool_executable(tool_id, catalog_path=catalog_path, bin_dir=bin_dir)
        status[tool_id] = {
            "available": exe is not None,
            "resolved_path": exe,
            "python_script": is_py,
            "env_var": info.get("env", f"{tool_id.upper()}_EXE"),
            "binary": info.get("binary", tool_id),
            "license": info.get("license", "unknown"),
            "repo": info.get("repo", ""),
            "install_type": info.get("install_type", "manual"),
            "install_by_default": bool(info.get("install_by_default", False)),
            "engines": info.get("engines", []),
            "purpose": info.get("purpose", ""),
        }
    return status


def _http_get_json(url: str, timeout_s: int = 30) -> Any:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _download_file(url: str, dest: Path, timeout_s: int = 180) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out)
    return dest


def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            member_path = (dest_resolved / member.filename).resolve()
            if not str(member_path).startswith(str(dest_resolved)):
                raise RuntimeError(f"Blocked unsafe zip path: {member.filename}")
        zf.extractall(dest_resolved)


def _select_github_asset(repo: str, asset_pattern: str) -> tuple[str, str, str]:
    """Return `(tag_name, asset_name, download_url)` from latest GitHub release."""
    releases = _http_get_json(f"https://api.github.com/repos/{repo}/releases?per_page=5")
    if not releases:
        raise RuntimeError(f"No GitHub releases found for {repo}")
    regex = re.compile(asset_pattern, re.IGNORECASE)
    for rel in releases:
        tag = rel.get("tag_name", "unknown")
        for asset in rel.get("assets", []):
            name = asset.get("name", "")
            if regex.search(name):
                return tag, name, asset["browser_download_url"]
    raise RuntimeError(f"No release asset matching '{asset_pattern}' in {repo}")


def install_tool(
    tool_id: str,
    catalog_path: str | Path | None = None,
    bin_dir: str | Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Download/install a single managed external tool into `tools/bin/<tool_id>/`."""
    catalog = load_tool_catalog(catalog_path).get("tools", {})
    if tool_id not in catalog:
        return {"ok": False, "tool_id": tool_id, "error": f"Unknown tool '{tool_id}' in catalog."}

    info = catalog[tool_id]
    bdir = Path(bin_dir) if bin_dir else DEFAULT_BIN_DIR
    tool_dir = bdir / tool_id

    existing, _ = resolve_tool_executable(tool_id, catalog_path=catalog_path, bin_dir=bdir)
    if existing and not force:
        return {
            "ok": True,
            "tool_id": tool_id,
            "status": "already_installed",
            "resolved_path": existing,
        }

    install_type = info.get("install_type", "manual")
    if force and tool_dir.exists():
        shutil.rmtree(tool_dir, ignore_errors=True)
    tool_dir.mkdir(parents=True, exist_ok=True)

    meta: dict[str, Any] = {"tool_id": tool_id, "install_type": install_type, "repo": info.get("repo", "")}

    try:
        if install_type == "github_release_zip":
            tag, asset_name, url = _select_github_asset(info["repo"], info["asset_pattern"])
            tmp_zip = tool_dir / asset_name
            _download_file(url, tmp_zip)
            _safe_extract_zip(tmp_zip, tool_dir)
            tmp_zip.unlink(missing_ok=True)
            meta.update({"release_tag": tag, "asset": asset_name, "url": url})

        elif install_type == "github_release_file":
            tag, asset_name, url = _select_github_asset(info["repo"], info["asset_pattern"])
            target_file = tool_dir / info.get("binary", asset_name)
            _download_file(url, target_file)
            meta.update({"release_tag": tag, "asset": asset_name, "url": url})

        elif install_type == "github_raw_script":
            url = info["raw_url"]
            target_file = tool_dir / info.get("binary", f"{tool_id}.py")
            _download_file(url, target_file)
            meta.update({"url": url})

        elif install_type == "github_repo_zip":
            url = info["zip_url"]
            tmp_zip = tool_dir / f"{tool_id}.zip"
            _download_file(url, tmp_zip)
            _safe_extract_zip(tmp_zip, tool_dir)
            tmp_zip.unlink(missing_ok=True)
            meta.update({"url": url})

        elif install_type == "uv_tool":
            pkg = info.get("package", tool_id)
            proc = subprocess.run(
                ["uv", "tool", "install", "--force", pkg],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                return {
                    "ok": False,
                    "tool_id": tool_id,
                    "error": (proc.stderr or proc.stdout).strip()[-1000:],
                }
            meta.update({"package": pkg})
        else:
            return {
                "ok": False,
                "tool_id": tool_id,
                "error": f"Unsupported install_type '{install_type}' for '{tool_id}'.",
            }
    except Exception as exc:
        return {"ok": False, "tool_id": tool_id, "error": str(exc)}

    (tool_dir / "install_meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    resolved, is_py = resolve_tool_executable(tool_id, catalog_path=catalog_path, bin_dir=bdir)
    return {
        "ok": resolved is not None,
        "tool_id": tool_id,
        "status": "installed" if resolved else "downloaded_binary_not_found",
        "resolved_path": resolved,
        "python_script": is_py,
        "meta": meta,
    }


def install_common_tools(
    tool_ids: list[str] | None = None,
    catalog_path: str | Path | None = None,
    bin_dir: str | Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Install all default tools (or the requested `tool_ids`) into `tools/bin/`."""
    catalog = load_tool_catalog(catalog_path).get("tools", {})
    targets = (
        list(tool_ids)
        if tool_ids
        else [tid for tid, info in catalog.items() if info.get("install_by_default")]
    )
    results: dict[str, Any] = {}
    ok_count = 0
    for tid in targets:
        res = install_tool(tid, catalog_path=catalog_path, bin_dir=bin_dir, force=force)
        results[tid] = res
        if res.get("ok"):
            ok_count += 1
    return {
        "ok": ok_count == len(targets),
        "installed_or_ready": ok_count,
        "requested": len(targets),
        "results": results,
    }


def run_managed_tool(
    tool_id: str,
    args: list[str],
    cwd: str | Path | None = None,
    timeout_s: int = 300,
    catalog_path: str | Path | None = None,
    bin_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Execute a managed external tool safely (automatically wraps Python scripts)."""
    exe, is_py = resolve_tool_executable(tool_id, catalog_path=catalog_path, bin_dir=bin_dir)
    if not exe:
        return {
            "ok": False,
            "error": (
                f"External tool '{tool_id}' is not installed. "
                f"Run install_external_tools_tool(['{tool_id}']) or `vn-forge install-tools --tool {tool_id}`."
            ),
        }

    cmd = [sys.executable, exe, *args] if is_py else [exe, *args]
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    return {
        "ok": proc.returncode == 0,
        "tool_id": tool_id,
        "command": cmd,
        "returncode": proc.returncode,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-4000:],
    }


def register_external_tool(
    tool_id: str,
    name: str,
    repo: str,
    license_id: str,
    binary: str,
    install_type: str,
    purpose: str,
    engines: list[str],
    asset_pattern: str = "",
    raw_url: str = "",
    zip_url: str = "",
    package: str = "",
    python_script: bool = False,
    install_by_default: bool = False,
    catalog_path: str | Path | None = None,
) -> dict[str, Any]:
    """Register a newly discovered open-source community tool in `tools/catalog.json`."""
    if not re.fullmatch(r"[a-z0-9_]+", tool_id):
        raise ValueError("tool_id must be lowercase alphanumeric + underscores.")

    data = load_tool_catalog(catalog_path)
    tools = data.setdefault("tools", {})
    entry: dict[str, Any] = {
        "name": name,
        "repo": repo,
        "license": license_id,
        "env": f"{tool_id.upper()}_EXE",
        "binary": binary,
        "binary_candidates": [binary],
        "install_type": install_type,
        "python_script": python_script,
        "install_by_default": install_by_default,
        "engines": engines,
        "purpose": purpose,
    }
    if asset_pattern:
        entry["asset_pattern"] = asset_pattern
    if raw_url:
        entry["raw_url"] = raw_url
    if zip_url:
        entry["zip_url"] = zip_url
    if package:
        entry["package"] = package

    tools[tool_id] = entry
    saved = save_tool_catalog(data, catalog_path)
    return {
        "registered": True,
        "tool_id": tool_id,
        "catalog_path": str(saved),
        "entry": entry,
    }
