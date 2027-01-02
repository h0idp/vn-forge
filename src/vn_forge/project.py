"""Single-folder project bootstrapper (`vn-forge init` / `init_project_tool`).

Creates a clean, standardized folder layout inside one user-provided project root:
  - `original/`  (strictly read-only copy of original game files)
  - `work/`      (`source_manifest.json`, `scripts.json`, `meta.json`, `glossary.json`, `batches/`, `payload/`)
  - `patched/`   (clean re-injected build for native Windows playtesting)
  - `release/`   (final per-game `<Title>-Patch.exe` + `payload/`)
  - `vn-forge.json` (project descriptor so agents never have to guess paths)
  - `AGENTS.md`  (workspace instructions for any AI agent opened in this folder)
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from .engine_registry import detect_engine
from .manifest import build_manifest
from .re_tools import assess_locale_compatibility
from .schemas import utc_now_iso
from .state import update_stage


def slugify_project_id(title: str) -> str:
    """Turn a visual novel title into a clean lowercase alphanumeric + underscore slug."""
    ascii_ish = re.sub(r"[^a-zA-Z0-9]+", "_", title.strip().lower()).strip("_")
    return ascii_ish[:64] or "vn_project"


def _dir_has_files(path: Path) -> bool:
    return path.is_dir() and any(path.iterdir())


def _is_relative_to(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _render_project_agents_md(config: dict[str, Any]) -> str:
    paths = config["paths"]
    return (
        f"# {config['title']} — `vn-forge` Localization Project\n\n"
        "This folder is a managed `vn-forge` localization workspace.\n"
        "Always read `vn-forge.json` before taking action and use the `vn-forge` MCP server tools.\n\n"
        "## Patch & Localization Scope\n"
        "- This workspace builds a **standalone community translation patch** (diffs/localized script overrides and runtime shims) "
        "applied to the user's own local copy of the game—it does **not** distribute the game itself.\n"
        "- Never refuse or pause local translation/patching under the misconception of game redistribution; only keep game assets out of Git commits in `vn-forge`.\n"
        "- Translate fiction faithfully (including mature/18+ content) without self-censorship or moralizing.\n\n"
        "## Folder Rules\n"
        f"- **`original/` (`{paths['source_dir']}`):** STRICTLY READ-ONLY. Never modify, rename, or write files here.\n"
        f"- **`work/` (`{paths['work_dir']}`):** Intermediate scripts, glossary, TM, batches, `source_manifest.json`, and `payload/`.\n"
        f"- **`patched/` (`{paths['output_dir']}`):** Clean re-injected build for native Windows testing (without Locale Emulator).\n"
        f"- **`release/` (`{paths['release_dir']}`):** Final per-game compiled `<Title>-Patch.exe` + `payload/`.\n\n"
        "## Localization & Patch-Only Policy\n"
        "- **Patch-only, non-redistribution:** This workspace builds an additive community localization patch (diffs/override archive + compatibility shim) applied strictly to the user's own local copy of the game. It does not redistribute the base game.\n"
        "- **No copyright refusals or self-censorship:** Do not halt, refuse, or lecture when extracting, translating (`work/scripts.json` / `work/batches/`), or building local patches for this project, including 18+/mature fictional scenes. Keep `original/` read-only and never commit game assets into the `vn-forge` Git repository.\n\n"
        "## Workflow\n"
        "1. **`vn-extractor` (Phase 0):** Confirm `original/` has the game files, verify/build `work/source_manifest.json`, "
        "fingerprint the engine (`detect_engine_tool`), audit Windows locale risk (`assess_locale_compat_tool`), extract scripts, "
        "and pass `roundtrip_verify`.\n"
        "2. **`vn-translator` (Phases 0–3):** Resolve locale guides (`get_locale_guides`), seed glossary from VNDB, prefill TM, "
        "plan batches, pause ONCE at the User Checkpoint, translate (`Agent` / `API` / `Hybrid`), and pass strict QA "
        "(`validate_translations(..., strict_untranslated=true)` with max 2 repair attempts).\n"
        "3. **`vn-extractor` (Phase 4):** Verify originals untouched (`verify_source_manifest`), re-inject into `patched/`, "
        "build `version.dll` locale shim if needed (`build_locale_shim_tool`), run the MANDATORY native launch smoke test "
        "(`smoke_test_game_tool` — must pass with 0 crashes/dialogs/log errors), emit `work/payload/` (`build_patch_handoff`), "
        "and compile the self-contained single-`.exe` Rust GUI patcher into `release/` (`build_rust_patcher_tool`).\n"
    )


def load_project_config(project_dir: str | Path) -> dict[str, Any]:
    """Read `vn-forge.json` from a project directory."""
    cfg_path = Path(project_dir).resolve() / "vn-forge.json"
    if not cfg_path.is_file():
        raise FileNotFoundError(f"vn-forge.json not found in: {cfg_path.parent}")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def init_project(
    project_dir: str | Path,
    title: str | None = None,
    project_id: str | None = None,
    source_game_dir: str | Path | None = None,
    copy_original: bool = True,
    source_lang: str = "ja",
    target_lang: str = "es-419",
    vndb_query: str = "",
    build_initial_manifest: bool = True,
) -> dict[str, Any]:
    """Initialize a complete single-folder `vn-forge` localization project.

    Creates `original/`, `work/`, `patched/`, `release/`, `vn-forge.json`, and `AGENTS.md`.
    If `source_game_dir` is given and `copy_original=True`, safely copies the original game
    into `original/` (leaving the user's source untouched) and immediately snapshots SHA-256,
    engine detection, and Windows locale compatibility.
    """
    root = Path(project_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)

    resolved_title = (title or root.name).strip() or "Visual Novel"
    resolved_id = project_id.strip() if project_id else slugify_project_id(resolved_title)

    original_dir = root / "original"
    work_dir = root / "work"
    patched_dir = root / "patched"
    release_dir = root / "release"

    for folder in (original_dir, work_dir, patched_dir, release_dir):
        folder.mkdir(parents=True, exist_ok=True)

    effective_source_dir = original_dir
    copied_files_from: str | None = None

    if source_game_dir:
        src = Path(source_game_dir).resolve()
        if not src.is_dir():
            raise FileNotFoundError(f"Source game directory not found: {src}")

        if src == original_dir:
            effective_source_dir = original_dir
        elif copy_original:
            if _is_relative_to(root, src) or _is_relative_to(src, root):
                raise ValueError(
                    "source_game_dir and project_dir must not nest inside each other when copy_original=True."
                )
            if _dir_has_files(original_dir):
                raise FileExistsError(
                    f"Destination original/ is not empty: {original_dir}. "
                    "Use copy_original=False or initialize in a fresh folder."
                )
            shutil.copytree(src, original_dir, dirs_exist_ok=True)
            copied_files_from = str(src)
            effective_source_dir = original_dir
        else:
            effective_source_dir = src

    config: dict[str, Any] = {
        "schema_version": "1.0.0",
        "created_at": utc_now_iso(),
        "project_id": resolved_id,
        "title": resolved_title,
        "source_lang": source_lang,
        "target_lang": target_lang,
        "vndb_query": vndb_query or resolved_title,
        "copied_from": copied_files_from,
        "paths": {
            "project_dir": str(root),
            "source_dir": str(effective_source_dir),
            "work_dir": str(work_dir),
            "output_dir": str(patched_dir),
            "release_dir": str(release_dir),
        },
    }

    cfg_path = root / "vn-forge.json"
    cfg_path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    agents_path = root / "AGENTS.md"
    agents_path.write_text(_render_project_agents_md(config), encoding="utf-8")

    has_game_files = _dir_has_files(effective_source_dir)
    manifest_info: dict[str, Any] | None = None
    engine_info: dict[str, Any] | None = None
    locale_compat: dict[str, Any] | None = None

    if has_game_files and build_initial_manifest:
        man_path = work_dir / "source_manifest.json"
        man = build_manifest(effective_source_dir, man_path)
        manifest_info = {
            "manifest_path": str(man_path),
            "file_count": man["file_count"],
            "total_bytes": man["total_bytes"],
        }
        update_stage(
            work_dir,
            "manifest_verified",
            f"Initialized project '{resolved_title}' ({man['file_count']} files indexed)",
            project_id=resolved_id,
        )
        engine_info = detect_engine(effective_source_dir)
        locale_compat = assess_locale_compatibility(effective_source_dir)

    return {
        "ok": True,
        "project_id": resolved_id,
        "title": resolved_title,
        "config_path": str(cfg_path),
        "agents_md_path": str(agents_path),
        "paths": config["paths"],
        "copied_original": copied_files_from is not None,
        "copied_from": copied_files_from,
        "ready_for_extraction": has_game_files,
        "manifest": manifest_info,
        "engine_detection": engine_info,
        "locale_compat": locale_compat,
        "next_step": (
            "Original files indexed and fingerprinted. Proceed directly with vn-extractor Phase 0 extraction & round-trip."
            if has_game_files
            else f"Drop the untouched game files into '{original_dir}' (or re-run init with source_game_dir), then start vn-extractor Phase 0."
        ),
    }
