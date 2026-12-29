"""Built-in pure-Python Ren'Py `.rpy` dialogue & choice extractor/injector."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from ..schemas import ScriptDocument, ScriptEntry
from .base import EngineAdapter, ExtractionReport

# Matches:
#   label foo:
LABEL_RE = re.compile(r"^\s*label\s+([A-Za-z0-9_.]+)\s*:")
#   speaker "dialogue text" (optional trailing comment or with clause)
SPEAKER_DIALOGUE_RE = re.compile(
    r'^(?P<indent>\s*)(?P<speaker>[A-Za-z_][A-Za-z0-9_]*)\s+"(?P<text>(?:[^"\\]|\\.)*)"(?P<tail>\s*(?:#.*|with\s+.*)?)$'
)
#   "narration text"
NARRATION_RE = re.compile(
    r'^(?P<indent>\s*)"(?P<text>(?:[^"\\]|\\.)*)"(?P<tail>\s*(?:#.*|with\s+.*)?)$'
)
#   "choice text":
CHOICE_RE = re.compile(
    r'^(?P<indent>\s*)"(?P<text>(?:[^"\\]|\\.)*)"(?P<tail>\s*(?:if\s+[^:]+)?:(?:\s*#.*)?)$'
)
TOKEN_RE = re.compile(r"\{[^{}]+\}|\[[^\[\]]+\]|\\n")

SKIP_KEYWORDS = {
    "define",
    "default",
    "image",
    "init",
    "python",
    "screen",
    "style",
    "transform",
    "translate",
    "play",
    "queue",
    "stop",
    "voice",
    "scene",
    "show",
    "hide",
    "jump",
    "call",
    "return",
    "if",
    "elif",
    "else",
    "while",
    "for",
    "menu",
    "label",
    "window",
    "nvl",
    "pause",
    "with",
}


def _unescape_rpy(text: str) -> str:
    return text.replace('\\"', '"')


def _escape_rpy(text: str) -> str:
    return text.replace('"', '\\"')


class RenPyAdapter(EngineAdapter):
    """Extracts and re-injects `.rpy` script files while preserving Ren'Py syntax."""

    adapter_id = "builtin:renpy"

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
        counter = 0

        for path in sorted(root.rglob("*.rpy")):
            rel = path.relative_to(root).as_posix()
            # Skip Ren'Py internal tl/ folders unless explicitly targeted
            if "/tl/" in f"/{rel}/":
                report.files_skipped.append(rel)
                continue

            report.files_read.append(rel)
            current_scene = Path(rel).stem
            in_python_block = False
            python_indent = 0

            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            for idx, line in enumerate(lines):
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue

                indent_len = len(line) - len(line.lstrip(" "))
                if in_python_block:
                    if indent_len > python_indent:
                        continue
                    in_python_block = False

                if re.match(r"^\s*(?:init\s+python|python)\b.*:$", line):
                    in_python_block = True
                    python_indent = indent_len
                    continue

                m_label = LABEL_RE.match(line)
                if m_label:
                    current_scene = m_label.group(1)
                    continue

                m_choice = CHOICE_RE.match(line)
                if m_choice:
                    raw = _unescape_rpy(m_choice.group("text"))
                    if raw.strip():
                        counter += 1
                        entries.append(
                            ScriptEntry(
                                id=f"rpy_{counter:06d}",
                                file=rel,
                                scene=current_scene,
                                line_index=idx,
                                speaker=None,
                                entry_type="choice",
                                original=raw,
                                tokens=TOKEN_RE.findall(raw),
                            )
                        )
                    continue

                m_spk = SPEAKER_DIALOGUE_RE.match(line)
                if m_spk:
                    speaker = m_spk.group("speaker")
                    if speaker.lower() in SKIP_KEYWORDS:
                        continue
                    raw = _unescape_rpy(m_spk.group("text"))
                    if raw.strip():
                        counter += 1
                        entries.append(
                            ScriptEntry(
                                id=f"rpy_{counter:06d}",
                                file=rel,
                                scene=current_scene,
                                line_index=idx,
                                speaker=speaker,
                                entry_type="dialogue",
                                original=raw,
                                tokens=TOKEN_RE.findall(raw),
                            )
                        )
                    continue

                m_nar = NARRATION_RE.match(line)
                if m_nar:
                    raw = _unescape_rpy(m_nar.group("text"))
                    if raw.strip():
                        counter += 1
                        entries.append(
                            ScriptEntry(
                                id=f"rpy_{counter:06d}",
                                file=rel,
                                scene=current_scene,
                                line_index=idx,
                                speaker=None,
                                entry_type="narration",
                                original=raw,
                                tokens=TOKEN_RE.findall(raw),
                            )
                        )

        report.entry_count = len(entries)
        doc = ScriptDocument(
            project_id=project_id,
            engine_id="renpy",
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
        src = Path(source_dir).resolve()
        out = Path(output_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)

        by_file: dict[str, dict[int, ScriptEntry]] = {}
        for entry in doc.entries:
            by_file.setdefault(entry.file, {})[entry.line_index] = entry

        files_written = 0
        lines_replaced = 0

        for path in sorted(src.rglob("*.rpy")):
            rel = path.relative_to(src).as_posix()
            target = out / rel
            target.parent.mkdir(parents=True, exist_ok=True)

            if rel not in by_file:
                shutil.copy2(path, target)
                continue

            raw_bytes = path.read_bytes()
            eol = "\r\n" if b"\r\n" in raw_bytes else "\n"
            trailing_newline = raw_bytes.endswith(b"\n")
            lines = raw_bytes.decode("utf-8", errors="replace").splitlines()
            replacements = by_file[rel]

            for idx, entry in replacements.items():
                if idx >= len(lines):
                    continue
                new_text = entry.translation if entry.translation else entry.original
                escaped = _escape_rpy(new_text)
                line = lines[idx]

                if entry.entry_type == "choice":
                    m = CHOICE_RE.match(line)
                    if m:
                        lines[idx] = f'{m.group("indent")}"{escaped}"{m.group("tail")}'
                        lines_replaced += 1
                elif entry.entry_type == "dialogue":
                    m = SPEAKER_DIALOGUE_RE.match(line)
                    if m:
                        lines[idx] = (
                            f'{m.group("indent")}{m.group("speaker")} '
                            f'"{escaped}"{m.group("tail")}'
                        )
                        lines_replaced += 1
                else:
                    m = NARRATION_RE.match(line)
                    if m:
                        lines[idx] = f'{m.group("indent")}"{escaped}"{m.group("tail")}'
                        lines_replaced += 1

            content = eol.join(lines) + (eol if trailing_newline else "")
            target.write_bytes(content.encode("utf-8"))
            files_written += 1

        return {
            "files_written": files_written,
            "lines_replaced": lines_replaced,
            "output_dir": str(out),
        }
