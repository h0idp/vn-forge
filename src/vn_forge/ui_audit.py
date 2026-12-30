"""Deterministic UI text & graphical menu asset auditor (`audit_ui_assets` / `audit_ui_assets_tool`).

Prevents two common localization blind spots:
1. System UI scripts left untranslated (e.g. KiriKiri `Menus.tjs`, `YesNoDialog.tjs`, `Config.tjs`,
   Ren'Py `screens.rpy`/`gui.rpy`, RPG Maker `System.json`).
2. Graphical menu buttons/screens (`title.bmp`, `submenu.bmp`, `config*`, `save*`, `load*`, `gallery*`)
   silently ignored instead of surfaced to the user at the Single User Checkpoint.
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
)

UI_IMAGE_CATEGORIES: list[tuple[str, tuple[str, ...]]] = [
    ("title_screen", ("title", "start", "logo", "exit")),
    ("save_load", ("save", "load", "bookmark", "q_save", "q_load")),
    ("config_options", ("config", "option", "setting", "volume", "voice")),
    ("menus_buttons", ("menu", "submenu", "btn", "button", "sys", "dialog", "yesno", "popup", "window")),
    ("gallery_extras", ("gallery", "omake", "extra", "cg", "replay", "scene", "music", "bgm")),
]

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
NON_ASCII_SCRIPT_RE = re.compile(
    r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af\u0400-\u04ff\u0600-\u06ff\u0900-\u097f]"
)
COMMENT_LINE_RE = re.compile(r"^\s*(?://|;|#|/\*|\*)")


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


def _extract_non_ascii_literals(text: str, max_samples: int = 8) -> tuple[int, list[str]]:
    """Count non-comment quoted string literals containing non-ASCII script characters."""
    count = 0
    samples: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        if COMMENT_LINE_RE.match(line):
            continue
        # Strip inline // comments cautiously (skip URLs)
        code_part = re.sub(r"(?<!:)//.*$", "", line)
        for m in QUOTED_LITERAL_RE.finditer(code_part):
            lit = m.group(1) if m.group(1) is not None else m.group(2)
            if not lit or not NON_ASCII_SCRIPT_RE.search(lit):
                continue
            count += 1
            if lit not in seen and len(samples) < max_samples:
                seen.add(lit)
                samples.append(lit[:80])
    return count, samples


def _categorize_ui_image(rel_path: str) -> str | None:
    low = rel_path.lower()
    name = low.rsplit("/", 1)[-1]
    stem = name.rsplit(".", 1)[0]
    for category, keywords in UI_IMAGE_CATEGORIES:
        if any(kw in stem for kw in keywords):
            return category
    return None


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
                # Some XP3 v2 archives have an extra 0x17 header with index offset at 0x20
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
    """Audit system UI scripts, Win32 menu APIs, and graphical menu image candidates.

    - Scans `scan_dir` (e.g. `work/unpacked/` or `original/`) for system/UI scripts containing
      translatable non-ASCII string literals (like `Menus.tjs`, `YesNoDialog.tjs`, `screens.rpy`).
    - Cross-checks against `work/scripts.json` (if `work_dir` is given) to flag UI scripts that
      were accidentally skipped during extraction.
    - Discovers graphical UI/menu images both on disk and inside KiriKiri `.xp3` archives so the
      translator checkpoint can explicitly ask the user whether to localize menu graphics.
    """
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

    def _record_image(rel: str) -> None:
        norm = rel.replace("\\", "/")
        if norm in seen_images:
            return
        cat = _categorize_ui_image(norm)
        if cat is None:
            return
        seen_images.add(norm)
        ui_images_by_cat.setdefault(cat, []).append(norm)

    # 1. Walk `scan_dir` for UI scripts and loose UI images
    for path in sorted(sroot.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(sroot).as_posix()
        ext = path.suffix.lower()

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
        lit_count, samples = _extract_non_ascii_literals(text)
        if lit_count == 0:
            continue

        # Check coverage against `work/scripts.json` if available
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
            if ext in UI_IMAGE_EXTS:
                _record_image(p.name)
            elif ext == ".xp3":
                entries = _peek_xp3_entries(p)
                if entries:
                    xp3_archives_inspected.append(p.name)
                    for item in entries:
                        iext = Path(item).suffix.lower()
                        if iext in UI_IMAGE_EXTS:
                            _record_image(f"{p.name}>{item}")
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

    total_ui_images = sum(len(v) for v in ui_images_by_cat.values())
    capped_images = {k: sorted(v)[:max_image_samples] for k, v in sorted(ui_images_by_cat.items())}

    recommendations: list[str] = []
    if missing_from_scripts_json:
        names = ", ".join(m["path"] for m in missing_from_scripts_json[:6])
        recommendations.append(
            f"Extract missing system/UI scripts into work/scripts.json before Phase 1 checkpoint: {names}."
        )
    if win32_menu_apis:
        recommendations.append(
            "Native Win32 ANSI menu APIs detected ("
            + ", ".join(sorted(win32_menu_apis))
            + "). Build `version.dll` with `hook_menus=true` (default) AND translate menu scripts (e.g. `Menus.tjs`) to avoid mojibake."
        )
    if total_ui_images > 0:
        recommendations.append(
            f"Detected {total_ui_images} graphical UI/menu image candidate(s). Present these to the user at the Phase 1 checkpoint to confirm whether to keep original menu graphics or localize them."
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
        "ui_image_candidates_count": total_ui_images,
        "ui_image_candidates_by_category": capped_images,
        "xp3_archives_inspected": xp3_archives_inspected,
        "xp3_system_scripts": xp3_system_scripts,
        "win32_menu_apis_detected": sorted(win32_menu_apis),
        "recommendations": recommendations,
    }
