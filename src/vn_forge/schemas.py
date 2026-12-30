"""Core data contracts for vn-forge workspaces."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class ScriptEntry(BaseModel):
    """Single translatable unit in the engine-agnostic intermediate format."""

    id: str
    file: str
    scene: str = "default"
    line_index: int = 0
    speaker: str | None = None
    entry_type: Literal["dialogue", "narration", "choice", "ui", "system"] = "dialogue"
    queue: str = "main"  # e.g., main, ui, mature, extra
    original: str
    translation: str = ""
    tokens: list[str] = Field(default_factory=list)
    max_chars: int | None = None
    status: Literal["pending", "prefilled", "translated", "reviewed", "flagged"] = "pending"
    notes: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class ScriptDocument(BaseModel):
    """Container for `work/scripts.json` and `work/scripts_<lang>.json`."""

    schema_version: str = "1.0.0"
    project_id: str
    engine_id: str
    source_lang: str = "ja"
    target_lang: str = "es-419"
    created_at: str = Field(default_factory=utc_now_iso)
    entries: list[ScriptEntry] = Field(default_factory=list)


class TagRule(BaseModel):
    """Regex pattern for inline control codes/tokens that must be preserved."""

    name: str
    pattern: str
    effective_length: int = 0


class ProjectMeta(BaseModel):
    """Technical constraints and engine metadata (`work/meta.json`)."""

    schema_version: str = "1.0.0"
    project_id: str
    title: str
    source_dir: str
    engine_id: str
    adapter: str
    source_lang: str = "ja"
    target_lang: str = "es-419"
    encoding: str = "utf-8"
    max_line_chars: int | None = None
    warn_line_chars: int | None = None
    max_choice_chars: int | None = None
    allow_manual_newlines: bool = True
    allowed_charset_file: str | None = None
    tag_rules: list[TagRule] = Field(
        default_factory=lambda: [
            TagRule(name="curly_tags", pattern=r"\{[^{}]+\}", effective_length=0),
            TagRule(name="bracket_vars", pattern=r"\[[^\[\]]+\]", effective_length=0),
            TagRule(name="printf_vars", pattern=r"%(?:\([a-zA-Z0-9_]+\))?[sdif]", effective_length=0),
        ]
    )
    extra: dict[str, Any] = Field(default_factory=dict)


class CharacterEntry(BaseModel):
    """Character profile for consistent gender, voice, and register."""

    source_name: str
    target_name: str
    gender: Literal["female", "male", "nonbinary", "unknown"] = "unknown"
    role: str = ""
    speech_style: str = ""
    address_rules: dict[str, str] = Field(default_factory=dict)  # target_char -> "tú" / "usted"
    notes: str = ""


class TermEntry(BaseModel):
    """Terminology entry for dynamic per-batch glossary injection."""

    source: str
    target: str
    category: str = "term"
    case_sensitive: bool = False
    notes: str = ""


class Glossary(BaseModel):
    """Unified project glossary (`work/glossary.json`)."""

    schema_version: str = "1.0.0"
    project_id: str
    target_lang: str = "es-419"
    locale_variant: str = "Latin American Spanish (neutral tuteo)"
    honorifics_policy: str = "keep"  # keep | adapt | omit
    fiction_policy: str = (
        "Translate faithfully as a work of fiction without self-censorship, "
        "moralizing, or sanitizing mature, dark, or adult themes."
    )
    style_notes: list[str] = Field(default_factory=list)
    characters: list[CharacterEntry] = Field(default_factory=list)
    terms: list[TermEntry] = Field(default_factory=list)


class RunState(BaseModel):
    """Persistent workflow state (`work/run-state.json`) resumable across agents."""

    schema_version: str = "1.0.0"
    project_id: str
    stage: Literal[
        "init",
        "manifest_verified",
        "extracted",
        "roundtrip_passed",
        "glossary_drafted",
        "user_confirmed",
        "translating",
        "qa_passed",
        "reinjected",
        "smoke_tested",
        "smoke_test_failed",
        "handoff_ready",
    ] = "init"
    translation_mode: Literal["agent", "api", "hybrid"] = "hybrid"
    roundtrip_passed: bool = False
    user_checkpoint_approved: bool = False
    smoke_test_passed: bool = False
    completed_batches: list[str] = Field(default_factory=list)
    flagged_ids: list[str] = Field(default_factory=list)
    qa_error_streaks: dict[str, int] = Field(default_factory=dict)
    api_tokens_used: int = 0
    updated_at: str = Field(default_factory=utc_now_iso)
    history: list[dict[str, Any]] = Field(default_factory=list)
