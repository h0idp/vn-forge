"""Persistent workflow state management (`work/run-state.json`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .schemas import RunState, utc_now_iso


def load_state(work_dir: str | Path, project_id: str | None = None) -> RunState:
    state_path = Path(work_dir) / "run-state.json"
    if state_path.is_file():
        return RunState.model_validate_json(state_path.read_text(encoding="utf-8"))
    if not project_id:
        project_id = Path(work_dir).resolve().name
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
) -> RunState:
    state = load_state(work_dir)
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
