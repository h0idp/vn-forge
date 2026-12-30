"""Self-growing engine scaffolding, playbook generation, and safe Git contribution helpers."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from .engine_registry import DEFAULT_QUARANTINE_DIR, DEFAULT_REGISTRY_PATH, load_registry

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PLAYBOOKS_DIR = REPO_ROOT / "engines" / "playbooks"

FORBIDDEN_STAGE_PATTERNS = (
    "work/",
    "tools/bin/",
    ".env",
    ".rpa",
    ".xp3",
    ".arc",
    ".cmp",
    ".pfs",
    ".int",
    ".pck",
    ".bin",
    ".img",
    ".iso",
    ".exe",
    ".dll",
)

ADAPTER_TEMPLATE = '''"""Quarantined vn-forge adapter for {engine_name} (`{engine_id}`).

Promote to `src/vn_forge/adapters/` only after:
1. Passing `run_roundtrip_test()` with zero diffs.
2. Confirming zero hardcoded game paths, titles, or single-game hacks.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vn_forge.adapters.base import EngineAdapter, ExtractionReport
from vn_forge.schemas import ScriptDocument, ScriptEntry


class {class_name}(EngineAdapter):
    """Parameterized extractor/injector for {engine_name}."""

    adapter_id = "custom:{engine_id}"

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

        # TODO: Parse files matching {extensions} using encoding `{encoding}`
        # Never modify `source_dir`. Populate `report.files_read` and `report.files_skipped`.
        for path in sorted(root.rglob("*")):
            if path.is_file():
                report.files_skipped.append(path.relative_to(root).as_posix())

        report.entry_count = len(entries)
        doc = ScriptDocument(
            project_id=project_id,
            engine_id="{engine_id}",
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
        out = Path(output_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)
        # TODO: Re-inject `doc.entries` into `output_dir` using `source_dir` as read-only template.
        return {{"files_written": 0, "lines_replaced": 0, "output_dir": str(out)}}
'''

PLAYBOOK_TEMPLATE = """# Engine Playbook: {engine_name} (`{engine_id}`)

## 1. Identification & Fingerprint
- **Engine ID:** `{engine_id}`
- **Extensions:** {extensions_md}
- **Marker files:** {files_md}
- **Default encoding:** `{encoding}`
- **Magic bytes / headers:** *(fill in from `inspect_binary_headers`)*

## 2. Archive & Script Structure
- Describe container format, compression/XOR layer (if any), and where scenario scripts, choices, and UI strings live.
- Note any hidden conditional branches (`<IF>`, replay tables, system strings).

## 3. Inline Control Tags & Limits
- Control tag regexes for `work/meta.json` (`tag_rules`):
  - *(list tokens and effective expanded widths)*
- Textbox character limits (dialogue vs. choice buttons).

## 4. Fonts, Encoding & Runtime Notes
- Document whether the engine supports Unicode natively or requires legacy code pages / custom charmaps / Win32 proxy DLLs.
- Document `Q.SAVE`/`Q.LOAD` and non-ASCII path behavior.

## 5. Round-Trip Verification
- Document how `run_roundtrip_test` was verified on a clean copy before promoting to `engines/registry.json`.

## 6. Notes
{notes}
"""


def _to_class_name(engine_id: str) -> str:
    parts = re.split(r"[^A-Za-z0-9]+", engine_id)
    return "".join(p.capitalize() for p in parts if p) + "Adapter"


def scaffold_engine_adapter(
    engine_id: str,
    engine_name: str,
    extensions: list[str],
    encoding: str = "utf-8",
    files: list[str] | None = None,
    notes: str = "",
    quarantine_dir: str | Path | None = None,
    playbooks_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Generate a quarantined Python adapter skeleton + technical engine playbook."""
    if not re.fullmatch(r"[a-z0-9_]+", engine_id):
        raise ValueError("engine_id must be lowercase alphanumeric + underscores (e.g. 'my_engine').")

    qdir = Path(quarantine_dir) if quarantine_dir else DEFAULT_QUARANTINE_DIR
    pdir = Path(playbooks_dir) if playbooks_dir else DEFAULT_PLAYBOOKS_DIR
    target_q = qdir / engine_id
    target_q.mkdir(parents=True, exist_ok=True)
    pdir.mkdir(parents=True, exist_ok=True)

    adapter_path = target_q / "adapter.py"
    adapter_path.write_text(
        ADAPTER_TEMPLATE.format(
            engine_id=engine_id,
            engine_name=engine_name,
            class_name=_to_class_name(engine_id),
            extensions=extensions,
            encoding=encoding,
        ),
        encoding="utf-8",
        newline="\n",
    )

    meta_payload = {
        "engine_id": engine_id,
        "script": "adapter.py",
        "status": "quarantined",
        "roundtrip_verified": False,
        "metadata": {
            "id": engine_id,
            "name": engine_name,
            "family": "community-contributed",
            "adapter": f"custom:{engine_id}",
            "extensions": extensions,
            "files": files or [],
            "encoding": encoding,
            "external_tools": [],
            "notes": notes or f"See engines/playbooks/{engine_id}.md",
        },
    }
    meta_path = target_q / "adapter_meta.json"
    meta_path.write_text(json.dumps(meta_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    playbook_path = pdir / f"{engine_id}.md"
    playbook_path.write_text(
        PLAYBOOK_TEMPLATE.format(
            engine_id=engine_id,
            engine_name=engine_name,
            extensions_md=", ".join(f"`{e}`" for e in extensions) or "*(none)*",
            files_md=", ".join(f"`{f}`" for f in (files or [])) or "*(none)*",
            encoding=encoding,
            notes=notes or "*(Add engine-specific notes here)*",
        ),
        encoding="utf-8",
        newline="\n",
    )

    return {
        "engine_id": engine_id,
        "adapter_path": str(adapter_path),
        "meta_path": str(meta_path),
        "playbook_path": str(playbook_path),
        "next_steps": [
            f"Implement extract() and inject() in {adapter_path}",
            f"Fill out engine documentation in {playbook_path}",
            "Verify round-trip with run_roundtrip_test()",
            f"Call promote_adapter('{engine_id}', roundtrip_verified=True)",
            f"Call prepare_engine_contribution_tool('{engine_id}') to create a clean branch/commit",
        ],
    }


def _is_forbidden_path(rel_path: str) -> bool:
    low = rel_path.lower().replace("\\", "/")
    return any(low.startswith(p) or low.endswith(p) for p in FORBIDDEN_STAGE_PATTERNS)


def prepare_engine_contribution(
    engine_id: str,
    repo_dir: str | Path | None = None,
    branch_name: str | None = None,
    commit_message: str | None = None,
    create_commit: bool = False,
) -> dict[str, Any]:
    """Validate and optionally commit a newly promoted engine + playbook on a clean Git branch.

    Strictly allowlists only engine registry, playbook, adapter, and test files—never
    stages `work/`, copyrighted game files, or secrets.
    """
    root = Path(repo_dir).resolve() if repo_dir else REPO_ROOT
    registry = load_registry(root / "engines" / "registry.json")
    promoted = any(e.get("id") == engine_id for e in registry.get("engines", []))
    playbook = root / "engines" / "playbooks" / f"{engine_id}.md"

    issues: list[str] = []
    if not promoted:
        issues.append(f"Engine '{engine_id}' is not promoted in engines/registry.json yet.")
    if not playbook.is_file():
        issues.append(f"Missing technical playbook: engines/playbooks/{engine_id}.md")

    candidate_paths = [
        "engines/registry.json",
        "engines/recipes.json",
        "tools/catalog.json",
        f"engines/playbooks/{engine_id}.md",
        f"src/vn_forge/adapters/{engine_id}.py",
        f"engines/quarantine/{engine_id}/adapter.py",
        f"engines/quarantine/{engine_id}/adapter_meta.json",
        f"tests/test_{engine_id}.py",
    ]
    existing_allowlisted = [
        rel for rel in candidate_paths if (root / rel).is_file() and not _is_forbidden_path(rel)
    ]

    if issues:
        return {
            "ready": False,
            "engine_id": engine_id,
            "issues": issues,
            "allowlisted_files": existing_allowlisted,
        }

    branch = branch_name or f"feat/engine-{engine_id}"
    msg = commit_message or f"feat(engines): add {engine_id} adapter and playbook"

    if not create_commit:
        return {
            "ready": True,
            "committed": False,
            "engine_id": engine_id,
            "branch": branch,
            "commit_message": msg,
            "allowlisted_files": existing_allowlisted,
            "suggested_commands": [
                f"git checkout -b {branch}",
                "git add " + " ".join(existing_allowlisted),
                f'git commit -m "{msg}"',
                f"git push -u origin {branch}",
                f'gh pr create --title "{msg}" --body "Adds round-trip verified support and playbook for {engine_id}."',
            ],
        }

    # Execute safe branch + allowlisted add + commit
    def _git(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            check=False,
        )

    co = _git(["checkout", "-B", branch])
    if co.returncode != 0:
        return {"ready": False, "committed": False, "error": co.stderr.strip()}

    add = _git(["add", "--", *existing_allowlisted])
    if add.returncode != 0:
        return {"ready": False, "committed": False, "error": add.stderr.strip()}

    # Double-check staged files against forbidden list
    staged = _git(["diff", "--cached", "--name-only"]).stdout.splitlines()
    bad_staged = [f for f in staged if _is_forbidden_path(f)]
    if bad_staged:
        _git(["reset", "HEAD", "--", *bad_staged])
        return {
            "ready": False,
            "committed": False,
            "error": f"Blocked forbidden files from commit: {bad_staged}",
        }

    cm = _git(["commit", "-m", msg])
    if cm.returncode != 0:
        return {
            "ready": False,
            "committed": False,
            "error": (cm.stderr or cm.stdout).strip(),
        }

    return {
        "ready": True,
        "committed": True,
        "engine_id": engine_id,
        "branch": branch,
        "commit_message": msg,
        "committed_files": staged,
        "next_commands": [
            f"git push -u origin {branch}",
            f'gh pr create --title "{msg}" --body "Adds round-trip verified support and playbook for {engine_id}."',
        ],
    }
