"""Persistent workflow state management (`work/run-state.json`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .schemas import RunState, utc_now_iso


def _infer_project_id(work_dir: Path) -> str:
    """Resolve canonical project_id from `work/meta.json` or sibling `vn-forge.json`."""
    for candidate in (work_dir / "meta.json", work_dir.parent / "vn-forge.json"):
        if candidate.is_file():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
                pid = str(data.get("project_id", "")).strip()
                if pid:
                    return pid
            except Exception:
                pass
    return work_dir.resolve().name


def load_state(work_dir: str | Path, project_id: str | None = None) -> RunState:
    wdir = Path(work_dir)
    state_path = wdir / "run-state.json"
    if state_path.is_file():
        return RunState.model_validate_json(state_path.read_text(encoding="utf-8"))
    if not project_id:
        project_id = _infer_project_id(wdir)
    return RunState(project_id=project_id)


def save_state(work_dir: str | Path, state: RunState) -> Path:
    state.updated_at = utc_now_iso()
    out = Path(work_dir) / "run-state.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(state.model_dump_json(indent=2), encoding="utf-8")
    return out


def update_stage(
    work_dir: str | Path,
    stage: str,
    note: str = "",
    extra_updates: dict[str, Any] | None = None,
    project_id: str | None = None,
) -> RunState:
    state = load_state(work_dir, project_id=project_id)
    if project_id and state.project_id in ("", "work"):
        state.project_id = project_id
    prev = state.stage
    state.stage = stage  # type: ignore[assignment]
    if extra_updates:
        for key, value in extra_updates.items():
            if hasattr(state, key):
                setattr(state, key, value)
    state.history.append(
        {
            "at": utc_now_iso(),
            "from": prev,
            "to": stage,
            "note": note,
        }
    )
    save_state(work_dir, state)
    return state
