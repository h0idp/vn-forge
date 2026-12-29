"""Built-in native Python extractor/injector for RPG Maker MV & MZ JSON data."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from ..schemas import ScriptDocument, ScriptEntry
from .base import EngineAdapter, ExtractionReport

# RPG Maker escape codes: \N[1], \C[2], \V[3], \P[1], \G, \{, \}, \|, \., \!
RPGM_TOKEN_RE = re.compile(r"\\[A-Za-z]+\[\d+\]|\\[G$.|!><^{}\\]")


def _find_data_dir(source_dir: Path) -> Path:
    for candidate in (source_dir / "www" / "data", source_dir / "data", source_dir):
        if (candidate / "System.json").is_file() or list(candidate.glob("Map*.json")):
            return candidate
    return source_dir


def _extract_event_list(
    cmd_list: list[dict[str, Any]],
    rel: str,
    scene: str,
    path_prefix: str,
    entries: list[ScriptEntry],
    counter_box: list[int],
) -> None:
    """Extract dialogue (401), choices (102), and scrolling text (405) from a command list."""
    current_speaker: str | None = None
    i = 0
    while i < len(cmd_list):
        cmd = cmd_list[i]
        if not isinstance(cmd, dict):
            i += 1
            continue
        code = cmd.get("code")
        params = cmd.get("parameters") or []

        # 101: Show Text header (MZ stores optional speaker name at params[4])
        if code == 101:
            spk = params[4] if len(params) >= 5 and isinstance(params[4], str) and params[4].strip() else None
            current_speaker = spk
            i += 1
            continue

        # 401: Show Text line (or 405 scrolling text)
        if code in (401, 405) and params and isinstance(params[0], str):
            text = params[0]
            if text.strip():
                counter_box[0] += 1
                entries.append(
                    ScriptEntry(
                        id=f"rpgm_{counter_box[0]:06d}",
                        file=rel,
                        scene=scene,
                        line_index=i,
                        speaker=current_speaker if code == 401 else None,
                        entry_type="dialogue" if (code == 401 and current_speaker) else "narration",
                        original=text,
                        tokens=RPGM_TOKEN_RE.findall(text),
                        metadata={"json_path": f"{path_prefix}:{i}:0", "code": code},
                    )
                )
            i += 1
            continue

        # 102: Show Choices (params[0] is list of choice strings)
        if code == 102 and params and isinstance(params[0], list):
            for c_idx, choice_text in enumerate(params[0]):
                if isinstance(choice_text, str) and choice_text.strip():
                    counter_box[0] += 1
                    entries.append(
                        ScriptEntry(
                            id=f"rpgm_{counter_box[0]:06d}",
                            file=rel,
                            scene=scene,
                            line_index=i,
                            speaker=None,
                            entry_type="choice",
                            original=choice_text,
                            tokens=RPGM_TOKEN_RE.findall(choice_text),
                            metadata={"json_path": f"{path_prefix}:{i}:choice:{c_idx}", "code": 102},
                        )
                    )
            current_speaker = None
            i += 1
            continue

        current_speaker = None
        i += 1


class RpgMakerMvMzAdapter(EngineAdapter):
    """Native extractor/injector for RPG Maker MV and MZ `data/*.json` files."""

    adapter_id = "builtin:rpgmaker_mv_mz"

    def extract(
        self,
        source_dir: str | Path,
        project_id: str,
        source_lang: str = "ja",
        target_lang: str = "es-419",
    ) -> tuple[ScriptDocument, ExtractionReport]:
        root = Path(source_dir).resolve()
        data_dir = _find_data_dir(root)
        report = ExtractionReport(adapter_id=self.adapter_id)
        entries: list[ScriptEntry] = []
        counter_box = [0]

        for path in sorted(data_dir.glob("*.json")):
            rel = path.relative_to(root).as_posix()
            name = path.name

            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
            except Exception as exc:
                report.warnings.append(f"Skipped invalid JSON {rel}: {exc}")
                report.files_skipped.append(rel)
                continue

            if re.fullmatch(r"Map\d+\.json", name) and isinstance(data, dict):
                report.files_read.append(rel)
                if isinstance(data.get("displayName"), str) and data["displayName"].strip():
                    counter_box[0] += 1
                    entries.append(
                        ScriptEntry(
                            id=f"rpgm_{counter_box[0]:06d}",
                            file=rel,
                            scene=path.stem,
                            line_index=0,
                            entry_type="ui",
                            original=data["displayName"],
                            tokens=RPGM_TOKEN_RE.findall(data["displayName"]),
                            metadata={"json_path": "displayName"},
                        )
                    )
                for ev_idx, ev in enumerate(data.get("events") or []):
                    if not isinstance(ev, dict):
                        continue
                    for p_idx, page in enumerate(ev.get("pages") or []):
                        if isinstance(page, dict) and isinstance(page.get("list"), list):
                            _extract_event_list(
                                page["list"],
                                rel,
                                f"{path.stem}_ev{ev.get('id', ev_idx)}_p{p_idx}",
                                f"events:{ev_idx}:pages:{p_idx}:list",
                                entries,
                                counter_box,
                            )

            elif name == "CommonEvents.json" and isinstance(data, list):
                report.files_read.append(rel)
                for ce_idx, ce in enumerate(data):
                    if isinstance(ce, dict) and isinstance(ce.get("list"), list):
                        _extract_event_list(
                            ce["list"],
                            rel,
                            f"CommonEvent_{ce.get('id', ce_idx)}",
                            f"common:{ce_idx}:list",
                            entries,
                            counter_box,
                        )

            elif name == "Actors.json" and isinstance(data, list):
                report.files_read.append(rel)
                for a_idx, actor in enumerate(data):
                    if not isinstance(actor, dict):
                        continue
                    for field in ("name", "nickname", "profile"):
                        val = actor.get(field)
                        if isinstance(val, str) and val.strip():
                            counter_box[0] += 1
                            entries.append(
                                ScriptEntry(
                                    id=f"rpgm_{counter_box[0]:06d}",
                                    file=rel,
                                    scene="Actors",
                                    line_index=a_idx,
                                    entry_type="ui",
                                    original=val,
                                    tokens=RPGM_TOKEN_RE.findall(val),
                                    metadata={"json_path": f"actor:{a_idx}:{field}"},
                                )
                            )

            elif name == "System.json" and isinstance(data, dict):
                report.files_read.append(rel)
                if isinstance(data.get("gameTitle"), str) and data["gameTitle"].strip():
                    counter_box[0] += 1
                    entries.append(
                        ScriptEntry(
                            id=f"rpgm_{counter_box[0]:06d}",
                            file=rel,
                            scene="System",
                            line_index=0,
                            entry_type="ui",
                            original=data["gameTitle"],
                            tokens=RPGM_TOKEN_RE.findall(data["gameTitle"]),
                            metadata={"json_path": "gameTitle"},
                        )
                    )
                terms = data.get("terms") or {}
                messages = terms.get("messages") or {}
                if isinstance(messages, dict):
                    for key, val in messages.items():
                        if isinstance(val, str) and val.strip():
                            counter_box[0] += 1
                            entries.append(
                                ScriptEntry(
                                    id=f"rpgm_{counter_box[0]:06d}",
                                    file=rel,
                                    scene="System_Messages",
                                    line_index=0,
                                    entry_type="system",
                                    original=val,
                                    tokens=RPGM_TOKEN_RE.findall(val),
                                    metadata={"json_path": f"terms:messages:{key}"},
                                )
                            )
            else:
                report.files_skipped.append(rel)

        report.entry_count = len(entries)
        doc = ScriptDocument(
            project_id=project_id,
            engine_id="rpgmaker_mv_mz",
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

        by_file: dict[str, list[ScriptEntry]] = {}
        for entry in doc.entries:
            by_file.setdefault(entry.file, []).append(entry)

        files_written = 0
        lines_replaced = 0

        for rel, file_entries in by_file.items():
            orig_path = src / rel
            target_path = out / rel
            target_path.parent.mkdir(parents=True, exist_ok=True)

            data = json.loads(orig_path.read_text(encoding="utf-8-sig"))

            for entry in file_entries:
                jpath = str(entry.metadata.get("json_path", ""))
                val = entry.translation if entry.translation else entry.original
                parts = jpath.split(":")

                if jpath == "displayName" and isinstance(data, dict):
                    data["displayName"] = val
                    lines_replaced += 1
                elif jpath == "gameTitle" and isinstance(data, dict):
                    data["gameTitle"] = val
                    lines_replaced += 1
                elif len(parts) == 3 and parts[0] == "terms" and parts[1] == "messages":
                    data["terms"]["messages"][parts[2]] = val
                    lines_replaced += 1
                elif len(parts) == 3 and parts[0] == "actor":
                    data[int(parts[1])][parts[2]] = val
                    lines_replaced += 1
                elif len(parts) >= 7 and parts[0] == "events":
                    ev_i, p_i, cmd_i = int(parts[1]), int(parts[3]), int(parts[5])
                    cmd = data["events"][ev_i]["pages"][p_i]["list"][cmd_i]
                    if parts[6] == "choice":
                        cmd["parameters"][0][int(parts[7])] = val
                    else:
                        cmd["parameters"][int(parts[6])] = val
                    lines_replaced += 1
                elif len(parts) >= 5 and parts[0] == "common":
                    ce_i, cmd_i = int(parts[1]), int(parts[3])
                    cmd = data[ce_i]["list"][cmd_i]
                    if parts[4] == "choice":
                        cmd["parameters"][0][int(parts[5])] = val
                    else:
                        cmd["parameters"][int(parts[4])] = val
                    lines_replaced += 1

            target_path.write_text(
                json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            files_written += 1

        # Copy untouched sibling JSONs so output_dir is complete
        data_dir = _find_data_dir(src)
        for path in data_dir.glob("*.json"):
            rel = path.relative_to(src).as_posix()
            if rel not in by_file:
                dst = out / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dst)

        return {
            "files_written": files_written,
            "lines_replaced": lines_replaced,
            "output_dir": str(out),
        }
