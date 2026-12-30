"""Deterministic UI text, coupled-string, textbox-margin & graphical menu asset auditor.

Prevents four common localization blind spots:
1. System UI scripts left untranslated (e.g. KiriKiri `Menus.tjs`, `YesNoDialog.tjs`, `Config.tjs`,
   `MainWindow.tjs`, Ren'Py `screens.rpy`/`gui.rpy`, RPG Maker `System.json`).
2. Coupled UI sentinel strings compared in logic scripts (e.g. `kag.getBookMarkPageName(n) != '(未設定)'`)
   that break save/load slots if only one side is translated or skipped.
3. Graphical menu buttons/screens with abbreviated filenames (`c_back.bmp`, `c_back_P.png`, `gallery_p.png`)
   referenced from UI scripts (`config.ks`, `gallery.ks`, `loadgame.ks`) — grouped with all companion
   hover/pressed/mask layers (`_p`, `_P`, `.MA`) so states are never edited out of sync.
4. Full-width dialogue textboxes (`marginr=0`) combined with overlaid HUD buttons (`skip_bot`, `q_save_bot`)
   that cause translated text to render behind right-side buttons.
"""

from __future__ import annotations

import json
import re
import struct
import zlib
from pathlib import Path
from typing import Any

from .re_tools import inspect_pe_imports

UI_SCRIPT_EXTS = {".tjs", ".ks", ".rpy", ".json", ".ini", ".txt", ".xml", ".lua", ".nut", ".scr"}
UI_IMAGE_EXTS = {".png", ".bmp", ".jpg", ".jpeg", ".tlg", ".webp", ".dds", ".tga", ".cgd", ".texb"}
UI_COMPANION_EXTS = {".ma", ".asd"}

UI_SCRIPT_HINTS = (
    "menu",
    "menus",
    "yesno",
    "dialog",
    "config",
    "option",
    "system",
    "screen",
    "screens",
    "gui",
    "ui",
    "title",
    "save",
    "load",
    "gallery",
    "about",
    "help",
    "history",
    "backlog",
    "mainwindow",
    "first",
    "omake",
    "define",
)

UI_IMAGE_CATEGORIES: list[tuple[str, tuple[str, ...]]] = [
    ("title_screen", ("title", "start", "logo", "exit")),
    ("save_load", ("save", "load", "bookmark", "q_save", "q_load")),
    ("config_options", ("config", "option", "setting", "volume", "voice", "c_back", "csub_back")),
    ("menus_buttons", ("menu", "submenu", "btn", "button", "bot", "sys", "dialog", "yesno", "popup", "window", "me_win")),
    ("gallery_extras", ("gallery", "omake", "extra", "cg", "replay", "scene", "music", "bgm")),
]

HUD_BUTTON_HINTS = ("skip_bot", "q_save", "q_load", "history_bot", "auto_bot", "hide_bot", "me_win2")

WIN32_MENU_APIS = {
    "InsertMenuA",
    "InsertMenuItemA",
    "SetMenuItemInfoA",
    "AppendMenuA",
    "ModifyMenuA",
    "GetMenuStringA",
    "GetMenuItemInfoA",
}

QUOTED_LITERAL_RE = re.compile(r'"([^"\\\r\n]{1,120})"|\'([^\'\\\r\n]{1,120})\'')
COUPLED_COMPARE_RE = re.compile(
    r"(?:==|!=|===|!==)\s*(?:\"([^\"\\\r\n]{1,80})\"|'([^'\\\r\n]{1,80})')"
)
SCRIPT_STORAGE_REF_RE = re.compile(
    r"\b(?:storage|graphic|frame|normal|over|on|off|clickse|enterse|mapimage|mapaction)\s*=\s*[\"']?([A-Za-z0-9_.\-/]+)[\"']?",
    re.IGNORECASE,
)
SCRIPT_IMG_LITERAL_RE = re.compile(
    r"[\"']([A-Za-z0-9_.\-/]+\.(?:png|bmp|jpg|jpeg|webp|tlg|ma))[\"']",
    re.IGNORECASE,
)
KAG_POSITION_RE = re.compile(r"\[position\b([^\]]+)\]", re.IGNORECASE)
NON_ASCII_SCRIPT_RE = re.compile(
    r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af\u0400-\u04ff\u0600-\u06ff\u0900-\u097f]"
)
COMMENT_LINE_RE = re.compile(r"^\s*(?://|;|#|/\*|\*)")
STATE_SUFFIX_RE = re.compile(r"(?:_p|_over|_on|_off|_hover|_active|_down|_click|_mask|_a)$", re.IGNORECASE)


def _decode_script_text(raw: bytes) -> str:
    if raw.startswith(b"\xff\xfe"):
        return raw.decode("utf-16-le", errors="replace")
    if raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16-be", errors="replace")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp932", errors="replace")


def _extract_non_ascii_literals(text: str, max_samples: int = 12) -> tuple[int, list[str], set[str]]:
    """Return `(count, samples, all_unique_literals)` of non-comment quoted non-ASCII literals."""
    count = 0
    samples: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        if COMMENT_LINE_RE.match(line):
            continue
        code_part = re.sub(r"(?<!:)//.*$", "", line)
        for m in QUOTED_LITERAL_RE.finditer(code_part):
            lit = m.group(1) if m.group(1) is not None else m.group(2)
            if not lit or not NON_ASCII_SCRIPT_RE.search(lit):
                continue
            count += 1
            if lit not in seen:
                seen.add(lit)
                if len(samples) < max_samples:
                    samples.append(lit[:80])
    return count, samples, seen


def _extract_compared_non_ascii_literals(text: str) -> set[str]:
    """Return non-ASCII string literals used in `==` / `!=` comparisons in script logic."""
    found: set[str] = set()
    for line in text.splitlines():
        if COMMENT_LINE_RE.match(line):
            continue
        code_part = re.sub(r"(?<!:)//.*$", "", line)
        for m in COUPLED_COMPARE_RE.finditer(code_part):
            lit = m.group(1) if m.group(1) is not None else m.group(2)
            if lit and NON_ASCII_SCRIPT_RE.search(lit):
                found.add(lit)
    return found


def _extract_script_image_refs(text: str) -> set[str]:
    """Extract normalized lowercase stems referenced by `storage=`/`graphic=`/`frame=` or image literals."""
    refs: set[str] = set()
    for line in text.splitlines():
        if COMMENT_LINE_RE.match(line):
            continue
        for m in SCRIPT_STORAGE_REF_RE.finditer(line):
            tok = m.group(1).strip()
            if not tok or tok.startswith(("%", "&")):
                continue
            stem = Path(tok).stem.lower()
            if len(stem) >= 2 and not stem.endswith((".ks", ".tjs", ".wav", ".ogg", ".mpg")):
                refs.add(stem)
        for m in SCRIPT_IMG_LITERAL_RE.finditer(line):
            tok = m.group(1).strip()
            if tok:
                refs.add(Path(tok).stem.lower())
    return refs


def _extract_textbox_layout_hints(rel: str, text: str) -> list[dict[str, Any]]:
    """Detect KiriKiri `[position layer=message...]` definitions with `marginr=0` on wide layers."""
    hints: list[dict[str, Any]] = []
    for li, line in enumerate(text.splitlines(), 1):
        if COMMENT_LINE_RE.match(line):
            continue
        for m in KAG_POSITION_RE.finditer(line):
            attrs = m.group(1)
            if not re.search(r"\blayer\s*=\s*message0\b", attrs, re.IGNORECASE):
                continue
            w_m = re.search(r"\bwidth\s*=\s*(\d+)", attrs, re.IGNORECASE)
            mr_m = re.search(r"\bmarginr\s*=\s*(\d+)", attrs, re.IGNORECASE)
            ml_m = re.search(r"\bmarginl\s*=\s*(\d+)", attrs, re.IGNORECASE)
            if w_m and mr_m:
                width = int(w_m.group(1))
                marginr = int(mr_m.group(1))
                marginl = int(ml_m.group(1)) if ml_m else 0
                if width >= 500 and marginr <= 16:
                    hints.append(
                        {
                            "file": rel,
                            "line": li,
                            "layer": "message0",
                            "width": width,
                            "marginl": marginl,
                            "marginr": marginr,
                            "risk": "zero_or_tiny_right_margin",
                        }
                    )
    return hints


def _normalize_group_stem(rel_path: str) -> str:
    """Normalize `fgimage/c_back_P.png` and `fgimage/c_back.MA` -> `c_back`."""
    tail = rel_path.split(">")[-1]
    stem = Path(tail).stem.lower()
    return STATE_SUFFIX_RE.sub("", stem) or stem


def _categorize_ui_image(rel_path: str) -> str | None:
    tail = rel_path.split(">")[-1].lower()
    name = tail.rsplit("/", 1)[-1]
    stem = name.rsplit(".", 1)[0]
    for category, keywords in UI_IMAGE_CATEGORIES:
        if any(kw in stem for kw in keywords):
            return category
    return None


def _category_from_script_name(script_rel: str) -> str:
    low = script_rel.lower()
    if any(k in low for k in ("config", "option")):
        return "config_options"
    if any(k in low for k in ("gallery", "omake", "cg", "seen", "replay")):
        return "gallery_extras"
    if any(k in low for k in ("save", "load")):
        return "save_load"
    if any(k in low for k in ("title", "first")):
        return "title_screen"
    return "menus_buttons"


def _peek_xp3_entries(xp3_path: Path, max_entries: int = 20000) -> list[str]:
    """Read-only pure-Python XP3 index reader (KiriKiri 2/Z) to discover packed UI assets."""
    try:
        size = xp3_path.stat().st_size
        if size < 32:
            return []
        with xp3_path.open("rb") as f:
            head = f.read(32)
            if not head.startswith(b"XP3\r\n \n\x1a\x8bg\x01"):
                return []
            idx_off = struct.unpack_from("<Q", head, 11)[0]
            if idx_off == 0 or idx_off >= size:
                if size > 40:
                    f.seek(0)
                    head2 = f.read(48)
                    idx_off = struct.unpack_from("<Q", head2, 32)[0]
            if idx_off == 0 or idx_off >= size:
                return []
            f.seek(idx_off)
            flag_b = f.read(1)
            if not flag_b:
                return []
            flag = flag_b[0]
            if flag == 1:
                csize, _usize = struct.unpack("<QQ", f.read(16))
                if csize > 64 * 1024 * 1024:
                    return []
                idx_raw = zlib.decompress(f.read(csize))
            elif flag == 0:
                usize = struct.unpack("<Q", f.read(8))[0]
                if usize > 64 * 1024 * 1024:
                    return []
                idx_raw = f.read(usize)
            else:
                return []
    except Exception:
        return []

    names: list[str] = []
    pos = 0
    while pos + 12 <= len(idx_raw) and len(names) < max_entries:
        tag = idx_raw[pos : pos + 4]
        flen = struct.unpack_from("<Q", idx_raw, pos + 4)[0]
        pos += 12
        if pos + flen > len(idx_raw):
            break
        fbody = idx_raw[pos : pos + flen]
        pos += flen
        if tag != b"File":
            continue
        p2 = 0
        while p2 + 12 <= len(fbody):
            ctag = fbody[p2 : p2 + 4]
            clen = struct.unpack_from("<Q", fbody, p2 + 4)[0]
            p2 += 12
            if p2 + clen > len(fbody):
                break
            cbody = fbody[p2 : p2 + clen]
            p2 += clen
            if ctag == b"info" and len(cbody) >= 22:
                nlen = struct.unpack_from("<H", cbody, 20)[0]
                end = 22 + nlen * 2
                if end <= len(cbody):
                    names.append(cbody[22:end].decode("utf-16-le", errors="replace"))
                break
    return names


def _load_extracted_corpus(work_dir: Path | None) -> tuple[set[str], set[str]]:
    """Return `(extracted_file_stems_lower, extracted_original_strings)` from `work/scripts.json`."""
    if work_dir is None:
        return set(), set()
    scripts_path = work_dir / "scripts.json"
    if not scripts_path.is_file():
        return set(), set()
    try:
        doc = json.loads(scripts_path.read_text(encoding="utf-8"))
    except Exception:
        return set(), set()
    file_tokens: set[str] = set()
    originals: set[str] = set()
    for entry in doc.get("entries", []):
        f = str(entry.get("file", "")).lower()
        if f:
            file_tokens.add(f)
            file_tokens.add(Path(f).stem.lower())
        orig = str(entry.get("original", "")).strip()
        if orig:
            originals.add(orig)
    return file_tokens, originals


def audit_ui_assets(
    scan_dir: str | Path,
    original_dir: str | Path | None = None,
    work_dir: str | Path | None = None,
    max_image_samples: int = 40,
) -> dict[str, Any]:
    """Audit system UI scripts, coupled sentinel strings, textbox margins, Win32 menu APIs, and grouped UI images."""
    sroot = Path(scan_dir).resolve()
    if not sroot.is_dir():
        raise FileNotFoundError(f"Scan directory not found: {sroot}")

    oroot = Path(original_dir).resolve() if original_dir else sroot
    wdir = Path(work_dir).resolve() if work_dir else None
    extracted_files, extracted_originals = _load_extracted_corpus(wdir)

    system_ui_scripts: list[dict[str, Any]] = []
    missing_from_scripts_json: list[dict[str, Any]] = []
    ui_images_by_cat: dict[str, list[str]] = {}
    seen_images: set[str] = set()

    all_assets_by_group: dict[str, list[str]] = {}
    script_ref_categories: dict[str, str] = {}

    literals_by_script: dict[str, set[str]] = {}
    compared_literals_by_script: dict[str, set[str]] = {}
    textbox_layout_hints: list[dict[str, Any]] = []
    hud_buttons_detected: list[str] = []

    def _index_asset(rel: str) -> None:
        norm = rel.replace("\\", "/")
        # Avoid duplicate `archive.xp3>rel` entries when `rel` is already unpacked in `scan_dir`
        if ">" in norm:
            inner = norm.split(">", 1)[1]
            if (sroot / inner).is_file():
                return
        gstem = _normalize_group_stem(norm)
        lst = all_assets_by_group.setdefault(gstem, [])
        if norm not in lst:
            lst.append(norm)
        tail_low = norm.split(">")[-1].lower()
        if any(h in tail_low for h in HUD_BUTTON_HINTS) and norm not in hud_buttons_detected:
            hud_buttons_detected.append(norm)

    def _record_image(rel: str, forced_category: str | None = None) -> None:
        norm = rel.replace("\\", "/")
        if ">" in norm:
            inner = norm.split(">", 1)[1]
            if (sroot / inner).is_file():
                return
        if norm in seen_images:
            return
        cat = forced_category or _categorize_ui_image(norm)
        if cat is None:
            return
        seen_images.add(norm)
        ui_images_by_cat.setdefault(cat, []).append(norm)

    # 1. Walk `scan_dir` for UI scripts, coupled strings, textbox margins, and loose UI images
    for path in sorted(sroot.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(sroot).as_posix()
        ext = path.suffix.lower()

        if ext in UI_IMAGE_EXTS or ext in UI_COMPANION_EXTS:
            _index_asset(rel)
            if ext in UI_IMAGE_EXTS:
                _record_image(rel)
            continue

        if ext not in UI_SCRIPT_EXTS:
            continue
        if path.stat().st_size > 4 * 1024 * 1024:
            continue

        low_rel = rel.lower()
        stem = path.stem.lower()
        is_ui_script = (
            any(h in stem for h in UI_SCRIPT_HINTS)
            or low_rel.startswith(("system/", "ui/", "gui/"))
            or ext == ".tjs"
        )
        if not is_ui_script:
            continue

        raw = path.read_bytes()
        text = _decode_script_text(raw)

        script_cat = _category_from_script_name(rel)
        for ref_stem in _extract_script_image_refs(text):
            gref = STATE_SUFFIX_RE.sub("", ref_stem) or ref_stem
            script_ref_categories.setdefault(gref, script_cat)

        textbox_layout_hints.extend(_extract_textbox_layout_hints(rel, text))

        cmp_lits = _extract_compared_non_ascii_literals(text)
        if cmp_lits:
            compared_literals_by_script[rel] = cmp_lits

        lit_count, samples, all_lits = _extract_non_ascii_literals(text)
        if all_lits:
            literals_by_script[rel] = all_lits
        if lit_count == 0:
            continue

        covered_samples = sum(1 for s in samples if s in extracted_originals)
        in_scripts = (
            (low_rel in extracted_files)
            or (stem in extracted_files)
            or (samples and covered_samples >= max(1, len(samples) // 2))
        )

        record = {
            "path": rel,
            "non_ascii_literal_count": lit_count,
            "samples": samples,
            "appears_extracted": bool(in_scripts) if extracted_originals else None,
        }
        system_ui_scripts.append(record)
        if extracted_originals and not in_scripts:
            missing_from_scripts_json.append(record)

    # 2. Scan `original_dir` for loose images, `.xp3` packed images/scripts, and Win32 menu APIs
    xp3_archives_inspected: list[str] = []
    xp3_system_scripts: list[str] = []
    win32_menu_apis: set[str] = set()

    if oroot.is_dir():
        for p in sorted(oroot.iterdir()):
            if not p.is_file():
                continue
            ext = p.suffix.lower()
            if ext in UI_IMAGE_EXTS or ext in UI_COMPANION_EXTS:
                _index_asset(p.name)
                if ext in UI_IMAGE_EXTS:
                    _record_image(p.name)
            elif ext == ".xp3":
                entries = _peek_xp3_entries(p)
                if entries:
                    xp3_archives_inspected.append(p.name)
                    for item in entries:
                        iext = Path(item).suffix.lower()
                        if iext in UI_IMAGE_EXTS or iext in UI_COMPANION_EXTS:
                            full_ref = f"{p.name}>{item}"
                            _index_asset(full_ref)
                            if iext in UI_IMAGE_EXTS:
                                _record_image(full_ref)
                        elif iext == ".tjs" and any(
                            h in Path(item).stem.lower() for h in ("menu", "yesno", "config", "dialog")
                        ):
                            xp3_system_scripts.append(f"{p.name}>{item}")
            elif ext in (".exe", ".dll"):
                try:
                    pe_info = inspect_pe_imports(p)
                    for api in pe_info.get("highlighted_text_or_io_apis", []):
                        if api in WIN32_MENU_APIS:
                            win32_menu_apis.add(api)
                except Exception:
                    pass

    # 3. Promote script-referenced image groups (e.g. `config.ks` -> `c_back.bmp` + `c_back_P.png` + `c_back.MA`)
    for gstem, cat in script_ref_categories.items():
        for asset in all_assets_by_group.get(gstem, []):
            if Path(asset.split(">")[-1]).suffix.lower() in UI_IMAGE_EXTS:
                _record_image(asset, forced_category=cat)

    ui_image_groups: list[dict[str, Any]] = []
    seen_groups: set[str] = set()
    for cat, items in sorted(ui_images_by_cat.items()):
        for item in items:
            gstem = _normalize_group_stem(item)
            if gstem in seen_groups:
                continue
            seen_groups.add(gstem)
            members = sorted(all_assets_by_group.get(gstem, [item]))
            has_overlay_or_map = any(
                Path(m.split(">")[-1]).suffix.lower() in UI_COMPANION_EXTS
                or bool(STATE_SUFFIX_RE.search(Path(m.split(">")[-1]).stem))
                for m in members
            )
            if len(members) > 1 or has_overlay_or_map:
                ui_image_groups.append(
                    {
                        "group": gstem,
                        "category": cat,
                        "assets": members,
                    }
                )

    # 4. Build coupled UI sentinel string report (strings compared with `==`/`!=` in logic scripts)
    coupled_ui_strings: list[dict[str, Any]] = []
    all_compared: dict[str, list[str]] = {}
    for srel, lits in compared_literals_by_script.items():
        for lit in lits:
            all_compared.setdefault(lit, []).append(srel)
    for lit, cmp_files in sorted(all_compared.items()):
        def_files = sorted(
            srel
            for srel, lits in literals_by_script.items()
            if lit in lits and srel not in cmp_files
        )
        coupled_ui_strings.append(
            {
                "literal": lit,
                "compared_in": sorted(cmp_files),
                "defined_in": def_files,
                "appears_extracted": (lit in extracted_originals) if extracted_originals else None,
            }
        )

    total_ui_images = sum(len(v) for v in ui_images_by_cat.values())
    capped_images = {k: sorted(v)[:max_image_samples] for k, v in sorted(ui_images_by_cat.items())}

    recommendations: list[str] = []
    if missing_from_scripts_json:
        names = ", ".join(m["path"] for m in missing_from_scripts_json[:6])
        recommendations.append(
            f"Extract missing system/UI scripts into work/scripts.json before Phase 1 checkpoint: {names}."
        )
    if coupled_ui_strings:
        sample_lit = coupled_ui_strings[0]["literal"]
        recommendations.append(
            f"Coupled UI sentinel string(s) detected (e.g. {sample_lit!r} compared in logic scripts). "
            "Translate BOTH the definition script and every comparison script in lockstep so save/load logic does not break."
        )
    if textbox_layout_hints and hud_buttons_detected:
        recommendations.append(
            "Full-width dialogue box with `marginr=0` detected alongside overlaid HUD buttons "
            f"({', '.join(Path(b.split('>')[-1]).name for b in hud_buttons_detected[:4])}). "
            "Increase `marginr` (or enforce per-line visual wrapping) so translated dialogue never renders behind HUD buttons."
        )
    if win32_menu_apis:
        recommendations.append(
            "Native Win32 ANSI menu APIs detected ("
            + ", ".join(sorted(win32_menu_apis))
            + "). Build `version.dll` with `hook_menus=true` (default) AND translate menu scripts (e.g. `Menus.tjs`) to avoid mojibake."
        )
    if total_ui_images > 0:
        recommendations.append(
            f"Detected {total_ui_images} graphical UI/menu image candidate(s) across {len(ui_image_groups)} multi-state group(s). "
            "Present these at the Phase 1 checkpoint; if localized, update ALL companion states (`_p.png`/`.MA`) cleanly without stamping flat boxes over original art."
        )
    if not recommendations:
        recommendations.append("No missed UI scripts or unaddressed Win32 menu hazards detected.")

    return {
        "scan_dir": str(sroot),
        "original_dir": str(oroot),
        "system_ui_scripts_count": len(system_ui_scripts),
        "system_ui_scripts": system_ui_scripts,
        "missing_from_scripts_json_count": len(missing_from_scripts_json),
        "missing_from_scripts_json": missing_from_scripts_json,
        "coupled_ui_strings": coupled_ui_strings,
        "textbox_layout_hints": textbox_layout_hints,
        "hud_buttons_detected": hud_buttons_detected[:20],
        "ui_image_candidates_count": total_ui_images,
        "ui_image_candidates_by_category": capped_images,
        "ui_image_groups": ui_image_groups[:max_image_samples],
        "xp3_archives_inspected": xp3_archives_inspected,
        "xp3_system_scripts": xp3_system_scripts,
        "win32_menu_apis_detected": sorted(win32_menu_apis),
        "recommendations": recommendations,
    }
