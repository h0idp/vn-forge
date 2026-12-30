"""Deterministic binary & script reverse-engineering helpers for unknown VN engines."""

from __future__ import annotations

import math
import re
import struct
from collections import Counter
from pathlib import Path
from typing import Any

# Common archive / container / media magic signatures
MAGIC_SIGNATURES: list[tuple[bytes, str]] = [
    (b"XP3\r\n \n\x1a\x8b\x67\x01", "KiriKiri XP3 archive"),
    (b"RPA-3.0", "Ren'Py RPA v3 archive"),
    (b"RPA-2.0", "Ren'Py RPA v2 archive"),
    (b"pf8", "Artemis PFS v8 archive"),
    (b"pf6", "Artemis PFS v6 archive"),
    (b"PackFile    ", "BGI / Ethornell ARC archive"),
    (b"BURIKO ARC20", "BGI / Ethornell ARC20 archive"),
    (b"KIF\x00", "CatSystem2 INT archive"),
    (b"MajiroObj", "Majiro bytecode (.mjo)"),
    (b"YPF\x00", "YU-RIS YPF archive"),
    (b"FilePackVer", "QLIE pack archive"),
    (b"PAC\x00", "NeXAS / Softpal PAC archive"),
    (b"DX", "WOLF RPG DX/WOLF archive"),
    (b"UnityFS", "Unity AssetBundle (UnityFS)"),
    (b"PK\x03\x04", "ZIP / APK / DOCX archive"),
    (b"\x28\xb5\x2f\xfd", "Zstandard (zstd) compressed stream"),
    (b"\x1f\x8b", "Gzip compressed stream"),
    (b"\x78\x9c", "zlib default compression"),
    (b"\x78\xda", "zlib best compression"),
    (b"\x04\x22\x4d\x18", "LZ4 frame"),
    (b"MZ", "Windows PE executable / DLL"),
    (b"\x89PNG\r\n\x1a\n", "PNG image"),
    (b"OggS", "Ogg media container"),
    (b"RIFF", "RIFF (WAV/AVI/WebP)"),
    (b"SQLite format 3\x00", "SQLite 3 database"),
]

INTERESTING_APIS = {
    "CreateFontA",
    "CreateFontW",
    "CreateFontIndirectA",
    "CreateFontIndirectW",
    "TextOutA",
    "TextOutW",
    "ExtTextOutA",
    "ExtTextOutW",
    "DrawTextA",
    "DrawTextW",
    "GetGlyphOutlineA",
    "GetGlyphOutlineW",
    "MultiByteToWideChar",
    "WideCharToMultiByte",
    "CreateFileA",
    "CreateFileW",
    "FindFirstFileA",
    "FindFirstFileW",
    "FindNextFileA",
    "FindNextFileW",
    "GetFileAttributesA",
    "GetFileAttributesW",
    "GetACP",
    "GetOEMCP",
    "GetCPInfo",
    "IsDBCSLeadByte",
    "GetUserDefaultLCID",
    "GetSystemDefaultLCID",
    "GetThreadLocale",
    "RegOpenKeyExA",
    "RegOpenKeyExW",
    "CreateWindowExA",
    "CreateWindowExW",
    "SetWindowTextA",
    "SetWindowTextW",
    "MessageBoxA",
    "MessageBoxW",
    "InsertMenuA",
    "InsertMenuW",
    "InsertMenuItemA",
    "InsertMenuItemW",
    "SetMenuItemInfoA",
    "SetMenuItemInfoW",
    "AppendMenuA",
    "AppendMenuW",
    "ModifyMenuA",
    "ModifyMenuW",
    "GetMenuStringA",
    "GetMenuStringW",
    "GetMenuItemInfoA",
    "GetMenuItemInfoW",
    "LoadLibraryA",
    "LoadLibraryW",
    "Direct3DCreate9",
    "DWriteCreateFactory",
}

LOCALE_ANSI_APIS = {
    "CreateFontA",
    "CreateFontIndirectA",
    "TextOutA",
    "ExtTextOutA",
    "DrawTextA",
    "GetGlyphOutlineA",
    "CreateFileA",
    "FindFirstFileA",
    "FindNextFileA",
    "GetFileAttributesA",
    "CreateWindowExA",
    "SetWindowTextA",
    "MessageBoxA",
    "InsertMenuA",
    "InsertMenuItemA",
    "SetMenuItemInfoA",
    "AppendMenuA",
    "ModifyMenuA",
    "GetMenuStringA",
    "GetACP",
    "GetOEMCP",
    "GetCPInfo",
    "IsDBCSLeadByte",
    "GetUserDefaultLCID",
    "GetSystemDefaultLCID",
    "GetThreadLocale",
}

PROXY_FRIENDLY_DLLS = ("version.dll", "winmm.dll", "dsound.dll", "dinput8.dll")


def _shannon_entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = Counter(data)
    total = len(data)
    return -sum((c / total) * math.log2(c / total) for c in counts.values())


def _identify_magic(head: bytes) -> str:
    for sig, label in MAGIC_SIGNATURES:
        if head.startswith(sig):
            return label
    return "unknown"


def _probe_single_byte_xor(sample: bytes) -> dict[str, Any] | None:
    """Score candidate single-byte XOR keys (common bytes, space/newline guesses, 0x84) and pick the best."""
    if len(sample) < 64:
        return None
    chunk = sample[:2048]
    top_bytes = [b for b, _ in Counter(chunk).most_common(5)]
    candidates: set[int] = {0x84}
    for b in top_bytes:
        # Most common plaintext bytes in scripts: NUL (0x00), space (0x20), LF (0x0A), CR (0x0D)
        for target in (0x00, 0x20, 0x0A, 0x0D):
            k = b ^ target
            if k != 0:
                candidates.add(k)

    best_score = -1.0
    best_result: dict[str, Any] | None = None
    for key in sorted(candidates):
        if key == 0:
            continue
        decoded = bytes(b ^ key for b in chunk)
        printable = sum(1 for b in decoded if 0x20 <= b <= 0x7E or b in (9, 10, 13))
        ratio = printable / len(decoded)
        if ratio < 0.75:
            continue
        # Prefer keys that yield realistic prose/script characters (letters, spaces, newlines)
        natural = sum(
            1
            for b in decoded
            if (0x41 <= b <= 0x5A) or (0x61 <= b <= 0x7A) or b in (0x20, 0x0A, 0x0D)
        ) / len(decoded)
        score = ratio + natural * 0.5
        if score > best_score:
            best_score = score
            preview = decoded[:80].decode("ascii", errors="replace")
            best_result = {
                "suspected_xor_key": f"0x{key:02X}",
                "printable_ratio": round(ratio, 3),
                "preview": preview,
            }
    return best_result


def inspect_binary_headers(
    target_path: str | Path,
    max_files: int = 30,
) -> dict[str, Any]:
    """Inspect magic bytes, Shannon entropy, container signatures, and XOR hints."""
    root = Path(target_path).resolve()
    if not root.exists():
        raise FileNotFoundError(f"Path does not exist: {root}")

    files = [root] if root.is_file() else [
        p for p in sorted(root.rglob("*")) if p.is_file()
    ][:max_files]

    results: list[dict[str, Any]] = []
    for path in files:
        rel = path.name if root.is_file() else path.relative_to(root).as_posix()
        size = path.stat().st_size
        with path.open("rb") as f:
            sample = f.read(65536)
        head = sample[:32]
        entropy = round(_shannon_entropy(sample), 3)
        ascii_head = "".join(chr(b) if 0x20 <= b <= 0x7E else "." for b in head)
        item: dict[str, Any] = {
            "file": rel,
            "size": size,
            "magic_hex": head[:16].hex(" "),
            "magic_ascii": ascii_head[:16],
            "signature": _identify_magic(head),
            "entropy_64k": entropy,
            "likely_compressed_or_encrypted": entropy >= 7.5 and size >= 256,
        }
        if item["signature"] == "unknown" and size >= 64:
            xor_hint = _probe_single_byte_xor(sample)
            if xor_hint:
                item["xor_hint"] = xor_hint
        results.append(item)

    return {
        "target": str(root),
        "inspected_count": len(results),
        "files": results,
    }


def _rva_to_offset(rva: int, sections: list[tuple[int, int, int, int]]) -> int | None:
    for vaddr, vsize, raw_ptr, raw_size in sections:
        span = max(vsize, raw_size)
        if vaddr <= rva < vaddr + span:
            off = raw_ptr + (rva - vaddr)
            return off
    return None


def _read_cstr(data: bytes, offset: int) -> str:
    if offset < 0 or offset >= len(data):
        return ""
    end = data.find(b"\x00", offset, min(len(data), offset + 256))
    if end == -1:
        return ""
    return data[offset:end].decode("ascii", errors="replace")


def inspect_pe_imports(exe_path: str | Path) -> dict[str, Any]:
    """Pure-Python PE32/PE32+ header & import table inspector (no external deps)."""
    path = Path(exe_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Executable not found: {path}")

    data = path.read_bytes()
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise ValueError(f"Not a valid MZ/PE executable: {path}")

    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_off + 24 > len(data) or data[pe_off : pe_off + 4] != b"PE\x00\x00":
        raise ValueError(f"Invalid PE signature in: {path}")

    machine, num_sections, _ts, _sym, _nsym, opt_size, _chars = struct.unpack_from(
        "<HHIIIHH", data, pe_off + 4
    )
    opt_off = pe_off + 24
    opt_magic = struct.unpack_from("<H", data, opt_off)[0]
    is_pe64 = opt_magic == 0x20B
    arch = {0x14C: "x86", 0x8664: "x64", 0xAA64: "arm64"}.get(machine, f"0x{machine:04X}")

    dll_chars = struct.unpack_from("<H", data, opt_off + 70)[0]
    aslr = bool(dll_chars & 0x0040)
    nx = bool(dll_chars & 0x0100)

    # Data directory offset (Import Table is index 1)
    dd_off = opt_off + (112 if is_pe64 else 96)
    import_rva, import_size = (0, 0)
    if dd_off + 16 <= opt_off + opt_size:
        import_rva, import_size = struct.unpack_from("<II", data, dd_off + 8)

    sec_off = opt_off + opt_size
    sections: list[tuple[int, int, int, int]] = []
    section_names: list[str] = []
    for i in range(num_sections):
        base = sec_off + i * 40
        if base + 40 > len(data):
            break
        name = data[base : base + 8].rstrip(b"\x00").decode("ascii", errors="replace")
        vsize, vaddr, raw_size, raw_ptr = struct.unpack_from("<IIII", data, base + 8)
        sections.append((vaddr, vsize, raw_ptr, raw_size))
        section_names.append(name)

    imports: dict[str, list[str]] = {}
    highlighted_apis: list[str] = []

    if import_rva and import_size:
        imp_off = _rva_to_offset(import_rva, sections)
        if imp_off is not None:
            cursor = imp_off
            while cursor + 20 <= len(data):
                orig_first_thunk, _t, _f, name_rva, first_thunk = struct.unpack_from(
                    "<IIIII", data, cursor
                )
                cursor += 20
                if name_rva == 0 and first_thunk == 0:
                    break
                name_off = _rva_to_offset(name_rva, sections)
                dll_name = _read_cstr(data, name_off) if name_off is not None else ""
                if not dll_name:
                    continue

                thunk_rva = orig_first_thunk or first_thunk
                thunk_off = _rva_to_offset(thunk_rva, sections)
                funcs: list[str] = []
                if thunk_off is not None:
                    step = 8 if is_pe64 else 4
                    ord_flag = 1 << 63 if is_pe64 else 1 << 31
                    tcur = thunk_off
                    while tcur + step <= len(data) and len(funcs) < 400:
                        val = struct.unpack_from("<Q" if is_pe64 else "<I", data, tcur)[0]
                        tcur += step
                        if val == 0:
                            break
                        if val & ord_flag:
                            continue
                        hint_off = _rva_to_offset(val & 0x7FFFFFFF, sections)
                        if hint_off is not None and hint_off + 2 < len(data):
                            fn = _read_cstr(data, hint_off + 2)
                            if fn:
                                funcs.append(fn)
                                if fn in INTERESTING_APIS and fn not in highlighted_apis:
                                    highlighted_apis.append(fn)
                imports[dll_name] = funcs

    packer_hints = [
        s for s in section_names if s.upper() in ("UPX0", "UPX1", ".ASPACK", ".THEMIDA", ".VMP0", "STXT")
    ]

    return {
        "file": str(path),
        "arch": arch,
        "pe64": is_pe64,
        "aslr": aslr,
        "nx": nx,
        "sections": section_names,
        "packer_hints": packer_hints,
        "imported_dlls": sorted(imports.keys()),
        "dll_count": len(imports),
        "highlighted_text_or_io_apis": sorted(highlighted_apis),
    }


def scan_text_encodings(
    file_path: str | Path,
    min_len: int = 4,
    max_samples: int = 30,
    max_bytes: int = 262144,
) -> dict[str, Any]:
    """Scan a binary or script file for UTF-8, UTF-16LE, and Shift-JIS (CP932) text clusters."""
    path = Path(file_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")

    raw = path.read_bytes()[:max_bytes]

    # 1. BOM hints
    bom = None
    if raw.startswith(b"\xef\xbb\xbf"):
        bom = "utf-8-sig"
    elif raw.startswith(b"\xff\xfe"):
        bom = "utf-16-le"
    elif raw.startswith(b"\xfe\xff"):
        bom = "utf-16-be"

    # 2. Extract candidate string runs per encoding
    def _clean_samples(matches: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for s in matches:
            s2 = s.strip()
            if len(s2) < min_len or s2 in seen:
                continue
            seen.add(s2)
            out.append(s2[:120])
            if len(out) >= max_samples:
                break
        return out

    # UTF-8 text check (especially CJK/Latin strings)
    utf8_text = raw.decode("utf-8", errors="ignore")
    utf8_cjk = re.findall(r"[\u3040-\u30ff\u4e00-\u9fff][\u3000-\u30ff\u4e00-\u9fff\uff00-\uffefA-Za-z0-9!?.,…—\- ]{2,}", utf8_text)

    # CP932 / Shift-JIS check (null/control-delimited chunks decoded strictly)
    cp932_hits: list[str] = []
    for chunk in re.split(b"[\x00-\x08\x0b\x0c\x0e-\x1f]+", raw):
        if len(chunk) < min_len * 2:
            continue
        try:
            dec = chunk.decode("cp932")
        except UnicodeDecodeError:
            continue
        if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", dec):
            cp932_hits.append(dec)

    # UTF-16LE check (Japanese / Latin runs)
    utf16_hits: list[str] = []
    for m in re.finditer(b"(?:[\x20-\x7e]\x00|[\x00-\xff][\x30-\x9f\xff]){4,}", raw):
        try:
            dec = m.group(0).decode("utf-16-le")
        except UnicodeDecodeError:
            continue
        if re.search(r"[\u3040-\u30ff\u4e00-\u9fffA-Za-z]{3,}", dec):
            utf16_hits.append(dec)

    scores = {
        "utf-8": len(utf8_cjk) + (50 if bom == "utf-8-sig" else 0),
        "cp932": len(cp932_hits),
        "utf-16-le": len(utf16_hits) + (50 if bom == "utf-16-le" else 0),
    }
    recommended = max(scores, key=lambda k: scores[k])
    if scores[recommended] == 0:
        recommended = "ascii-or-compressed"

    # Detect likely inline control tags in decoded text
    probe_corpus = "\n".join(utf8_cjk[:50] + cp932_hits[:50] + utf16_hits[:50])
    tag_candidates = {
        "curly_tags": sorted(set(re.findall(r"\{[^{}]{1,20}\}", probe_corpus)))[:10],
        "bracket_tags": sorted(set(re.findall(r"\[[^\[\]]{1,24}\]", probe_corpus)))[:10],
        "angle_tags": sorted(set(re.findall(r"<[^<>]{1,24}>", probe_corpus)))[:10],
        "backslash_codes": sorted(set(re.findall(r"\\[A-Za-z](?:\[\d+\])?", probe_corpus)))[:10],
    }

    return {
        "file": str(path),
        "bytes_scanned": len(raw),
        "bom": bom,
        "recommended_encoding": recommended,
        "encoding_scores": scores,
        "samples": {
            "utf-8": _clean_samples(utf8_cjk),
            "cp932": _clean_samples(cp932_hits),
            "utf-16-le": _clean_samples(utf16_hits),
        },
        "detected_tag_patterns": {k: v for k, v in tag_candidates.items() if v},
    }


def assess_locale_compatibility(source_dir: str | Path) -> dict[str, Any]:
    """Assess whether a VN directory risks requiring Locale Emulator on modern non-Japanese Windows.

    Inspects top-level `.exe` / `.dll` PE imports (read-only) and checks for non-ASCII filenames.
    """
    root = Path(source_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Game directory not found: {root}")

    pe_reports: list[dict[str, Any]] = []
    non_ascii_paths: list[str] = []

    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if any(ord(ch) > 127 for ch in rel):
            if len(non_ascii_paths) < 30:
                non_ascii_paths.append(rel)

    pe_candidates = [
        p
        for p in sorted(root.iterdir())
        if p.is_file() and p.suffix.lower() in (".exe", ".dll")
    ]

    all_ansi_apis: set[str] = set()
    all_wide_apis: set[str] = set()
    proxy_candidates: set[str] = set()
    game_dlls_with_ansi: list[str] = []
    recommended_arch: str | None = None

    for pe_file in pe_candidates[:25]:
        try:
            info = inspect_pe_imports(pe_file)
        except Exception:
            continue
        apis = set(info.get("highlighted_text_or_io_apis", []))
        ansi = sorted(apis & LOCALE_ANSI_APIS)
        wide = sorted(a for a in apis if a.endswith("W"))
        all_ansi_apis.update(ansi)
        all_wide_apis.update(wide)

        dlls_lower = {d.lower() for d in info.get("imported_dlls", [])}
        for cand in PROXY_FRIENDLY_DLLS:
            if cand in dlls_lower:
                proxy_candidates.add(cand)

        if pe_file.suffix.lower() == ".exe" and recommended_arch is None:
            if info["arch"] in ("x86", "x64"):
                recommended_arch = info["arch"]
        if pe_file.suffix.lower() == ".dll" and ansi:
            game_dlls_with_ansi.append(pe_file.name)

        pe_reports.append(
            {
                "file": pe_file.name,
                "arch": info["arch"],
                "ansi_apis": ansi,
                "wide_apis": wide,
                "uses_multibyte": "MultiByteToWideChar" in apis or "WideCharToMultiByte" in apis,
                "imports_version_dll": "version.dll" in dlls_lower,
            }
        )

    has_locale_query = bool(
        all_ansi_apis
        & {"GetACP", "GetOEMCP", "GetCPInfo", "IsDBCSLeadByte", "GetUserDefaultLCID", "GetSystemDefaultLCID"}
    )
    has_ansi_file_or_font = bool(
        all_ansi_apis & {"CreateFileA", "FindFirstFileA", "CreateFontA", "CreateFontIndirectA", "TextOutA"}
    )

    if has_locale_query or (has_ansi_file_or_font and len(all_ansi_apis) >= 3) or (non_ascii_paths and has_ansi_file_or_font):
        risk = "high"
        action = "build_locale_shim"
    elif all_ansi_apis or non_ascii_paths:
        risk = "medium"
        action = "verify_native_launch_or_shim"
    else:
        risk = "low"
        action = "none"

    return {
        "source_dir": str(root),
        "locale_risk": risk,
        "recommended_action": action,
        "recommended_arch": recommended_arch or "x86",
        "recommended_proxy_dll": (
            "version.dll"
            if "version.dll" in proxy_candidates
            else (sorted(proxy_candidates)[0] if proxy_candidates else "version.dll")
        ),
        "detected_proxy_dlls": sorted(proxy_candidates),
        "ansi_apis_found": sorted(all_ansi_apis),
        "wide_apis_found": sorted(all_wide_apis),
        "game_dlls_with_ansi_apis": game_dlls_with_ansi,
        "non_ascii_filenames_count": len(non_ascii_paths),
        "non_ascii_filenames_sample": non_ascii_paths[:10],
        "pe_files_inspected": pe_reports,
        "guidance": (
            "Bundle `version.dll` + `vn_forge_shim.ini` via `build_locale_shim_tool` before "
            "`build_patch_handoff` so players run natively on modern Windows without Locale Emulator."
            if risk in ("high", "medium")
            else "Unicode-clean build detected; verify native launch without Locale Emulator during Phase 4."
        ),
    }
