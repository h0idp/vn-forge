"""Native Windows launch smoke test (Zero-Locale-Emulator runtime gate).

Launches the patched visual novel executable natively (NO Locale Emulator) for a short window,
detects early crashes, modal error dialogs (Win32 `#32770` / MessageBox / engine error windows),
and newly generated exception logs (KiriKiri `*.console.log`, Ren'Py `traceback.txt`, Unity
`Player.log`, generic `error.txt` / `crash*.log`), then cleans up the child process.
"""

from __future__ import annotations

import os
import re
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path
from typing import Any

from .icon_extract import find_primary_game_exe
from .state import update_stage

LOG_GLOBS = (
    "*.console.log",
    "*.log",
    "traceback.txt",
    "errors.txt",
    "error.txt",
    "crash*.txt",
)

ERROR_LOG_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("kirikiri_exception", re.compile(r"An exception occured|スクリプトで例外が発生しました|例外が発生しました", re.IGNORECASE)),
    ("kirikiri_archive_sep", re.compile(r"アーカイブの区切り記号が '#' から '>' に変わりました")),
    ("python_traceback", re.compile(r"Traceback \(most recent call last\)|Full traceback:", re.IGNORECASE)),
    ("fatal_error", re.compile(r"Fatal\s+error|Unhandled\s+exception|Access\s+violation|Segmentation\s+fault", re.IGNORECASE)),
    ("missing_file_error", re.compile(r"cannot\s+open\s+file|ファイルが見つかりません|FileNotFoundError", re.IGNORECASE)),
]

DIALOG_ERROR_KEYWORDS = (
    "error",
    "exception",
    "fatal",
    "crash",
    "エラー",
    "例外",
    "失敗",
    "異常",
)

# Signature Shift-JIS bytes misinterpreted as Windows-1252 (CP1252 control/extended punctuation clusters)
SJIS_AS_CP1252_CHARS = set("ƒ•Žš‰–‹‚„…†‡ˆŠŒ˜™œžŸ¶¦¨ª«¬®¯°±²³µ¹º»¼½¾")
QUESTION_GARBLE_RE = re.compile(r"\?{3,}")


def detect_mojibake(text: str) -> str | None:
    """Detect Shift-JIS-as-CP1252 mojibake (e.g. `ƒVƒXƒeƒ€(S)`) or `????` replacement strings."""
    s = text.strip()
    if not s:
        return None
    if QUESTION_GARBLE_RE.search(s):
        return "question_mark_replacement"
    hits = sum(1 for ch in s if ch in SJIS_AS_CP1252_CHARS)
    if hits >= 2:
        return "sjis_as_cp1252_mojibake"
    # Single signature CP1252 mojibake glyph paired with Latin/shortcut marker like `(S)` or non-Spanish char
    if hits == 1 and re.search(r"[ƒ•Žš‰‚„…†‡ˆŠŒ]", s) and re.search(r"\([A-Z]\)|[ÆæÊÎÐØÞß]", s):
        return "sjis_as_cp1252_mojibake"
    return None


def _decode_log_bytes(raw: bytes) -> str:
    if raw.startswith(b"\xff\xfe"):
        return raw.decode("utf-16-le", errors="replace")
    if raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16-be", errors="replace")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", errors="replace")
    # Heuristic: many null bytes at odd positions -> UTF-16LE without BOM
    sample = raw[:256]
    if len(sample) >= 16 and sample[1::2].count(0) > len(sample) // 4:
        return raw.decode("utf-16-le", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp932", errors="replace")


def scan_log_file_for_errors(log_path: str | Path, byte_offset: int = 0) -> list[dict[str, str]]:
    """Scan a log file (from `byte_offset` onward) for engine exceptions or fatal errors."""
    p = Path(log_path)
    if not p.is_file():
        return []
    raw = p.read_bytes()
    # Preserve BOM detection from file start when slicing appended content
    if byte_offset > 0 and byte_offset < len(raw):
        prefix = raw[:2] if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else b""
        chunk = prefix + raw[byte_offset:]
    else:
        chunk = raw

    text = _decode_log_bytes(chunk)
    findings: list[dict[str, str]] = []
    seen_codes: set[str] = set()
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        for code, pat in ERROR_LOG_PATTERNS:
            if code in seen_codes:
                continue
            if pat.search(line):
                seen_codes.add(code)
                ctx_slice = lines[max(0, idx - 1) : min(len(lines), idx + 4)]
                findings.append(
                    {
                        "file": p.name,
                        "code": code,
                        "excerpt": "\n".join(ctx_slice)[:500],
                    }
                )
    return findings


def _snapshot_logs(root: Path) -> dict[Path, tuple[float, int]]:
    snap: dict[Path, tuple[float, int]] = {}
    for pattern in LOG_GLOBS:
        for p in root.glob(pattern):
            if p.is_file():
                st = p.stat()
                snap[p.resolve()] = (st.st_mtime, st.st_size)
    return snap


def _inspect_windows_for_pid(pid: int) -> list[dict[str, Any]]:
    """Enumerate visible top-level windows belonging to `pid` on Windows (pure ctypes)."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[dict[str, Any]] = []

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        win_pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
        if win_pid.value != pid:
            return True
        title_buf = ctypes.create_unicode_buffer(512)
        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title_buf, 512)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        title = title_buf.value.strip()
        cls = cls_buf.value.strip()

        # Also read static child text inside standard #32770 error dialogs
        dialog_texts: list[str] = []
        if cls == "#32770":
            ChildProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

            def _child_cb(chwnd: int, _lp: int) -> bool:
                cbuf = ctypes.create_unicode_buffer(1024)
                user32.GetWindowTextW(chwnd, cbuf, 1024)
                txt = cbuf.value.strip()
                if txt and txt not in dialog_texts and len(dialog_texts) < 6:
                    dialog_texts.append(txt[:300])
                return True

            user32.EnumChildWindows(hwnd, ChildProc(_child_cb), 0)

        combined = f"{title} {' '.join(dialog_texts)}".lower()
        is_error_dialog = cls == "#32770" or any(kw in combined for kw in DIALOG_ERROR_KEYWORDS)

        # Read top-level Win32 menu bar captions (if any) to catch menu mojibake (e.g. KiriKiri Menus.tjs)
        menu_items: list[str] = []
        user32.GetMenu.restype = wintypes.HMENU
        user32.GetMenu.argtypes = [wintypes.HWND]
        hmenu = user32.GetMenu(hwnd)
        if hmenu:
            user32.GetMenuItemCount.argtypes = [wintypes.HMENU]
            user32.GetMenuStringW.argtypes = [
                wintypes.HMENU,
                wintypes.UINT,
                wintypes.LPWSTR,
                ctypes.c_int,
                wintypes.UINT,
            ]
            cnt = user32.GetMenuItemCount(hmenu)
            if 0 < cnt <= 32:
                for idx in range(cnt):
                    mbuf = ctypes.create_unicode_buffer(256)
                    n = user32.GetMenuStringW(hmenu, idx, mbuf, 256, 0x0400)  # MF_BYPOSITION
                    if n > 0:
                        cap = mbuf.value.strip()
                        if cap:
                            menu_items.append(cap)

        found.append(
            {
                "hwnd": hex(hwnd),
                "class": cls,
                "title": title,
                "dialog_text": " | ".join(dialog_texts),
                "is_error_dialog": is_error_dialog,
                "menu_items": menu_items,
            }
        )
        return True

    user32.EnumWindows(EnumWindowsProc(_cb), 0)
    return found


def _encode_png_rgba(width: int, height: int, rgba: bytes) -> bytes:
    """Minimal pure-Python RGBA -> PNG encoder (zero external image dependencies)."""
    def _chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    stride = width * 4
    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)
        start = y * stride
        raw_rows.extend(rgba[start : start + stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _capture_window_png(hwnd: int, out_path: Path) -> bool:
    """Capture a visible Win32 window to PNG via PrintWindow/BitBlt (pure ctypes, Windows only)."""
    if sys.platform != "win32" or hwnd <= 0:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32

        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if width <= 16 or height <= 16 or width > 4096 or height > 4096:
            return False

        hdc_win = user32.GetWindowDC(hwnd)
        if not hdc_win:
            return False
        hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
        hbmp = gdi32.CreateCompatibleBitmap(hdc_win, width, height)
        old_obj = gdi32.SelectObject(hdc_mem, hbmp)

        try:
            ok = user32.PrintWindow(hwnd, hdc_mem, 2)
            if not ok:
                ok = user32.PrintWindow(hwnd, hdc_mem, 0)
            if not ok:
                gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_win, 0, 0, 0x00CC0020)

            class BITMAPINFOHEADER(ctypes.Structure):
                _fields_ = [
                    ("biSize", wintypes.DWORD),
                    ("biWidth", wintypes.LONG),
                    ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD),
                ]

            bmi = BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.biWidth = width
            bmi.biHeight = -height
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            bmi.biCompression = 0

            buf = ctypes.create_string_buffer(width * height * 4)
            lines = gdi32.GetDIBits(hdc_mem, hbmp, 0, height, buf, ctypes.byref(bmi), 0)
            if lines <= 0:
                return False

            bgra = buf.raw
            rgba = bytearray(len(bgra))
            rgba[0::4] = bgra[2::4]
            rgba[1::4] = bgra[1::4]
            rgba[2::4] = bgra[0::4]
            rgba[3::4] = b"\xff" * (width * height)

            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(_encode_png_rgba(width, height, bytes(rgba)))
            return True
        finally:
            gdi32.SelectObject(hdc_mem, old_obj)
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(hwnd, hdc_win)
    except Exception:
        return False


def _terminate_process_tree(proc: subprocess.Popen[Any]) -> None:
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
    else:
        proc.terminate()
    try:
        proc.wait(timeout=4)
    except subprocess.TimeoutExpired:
        proc.kill()


def run_launch_smoke_test(
    patched_dir: str | Path,
    exe_path: str | Path | None = None,
    wait_seconds: float = 5.0,
    screenshot_path: str | Path | None = None,
) -> dict[str, Any]:
    """Launch the patched game natively (without Locale Emulator) and verify it boots cleanly."""
    root = Path(patched_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Patched directory not found: {root}")

    target_exe = Path(exe_path).resolve() if exe_path else find_primary_game_exe(root)
    if target_exe is None or not target_exe.is_file():
        return {
            "ok": False,
            "passed": False,
            "error": f"No runnable game executable found in: {root}",
        }

    if sys.platform != "win32":
        return {
            "ok": True,
            "passed": False,
            "skipped": True,
            "exe": str(target_exe),
            "guidance": "Native Windows launch smoke test requires Windows; verify manually on Windows 10/11 without Locale Emulator.",
        }

    before_logs = _snapshot_logs(root)
    wait_s = max(1.0, min(float(wait_seconds), 30.0))

    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = subprocess.Popen(
        [str(target_exe)],
        cwd=str(root),
        env=os.environ.copy(),
        creationflags=creationflags,
    )

    exited_early = False
    exit_code: int | None = None
    windows_seen: list[dict[str, Any]] = []
    error_dialogs: list[dict[str, Any]] = []
    saved_screenshot: str | None = None

    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        rc = proc.poll()
        if rc is not None:
            exited_early = True
            exit_code = rc
            break
        wins = _inspect_windows_for_pid(proc.pid)
        if wins:
            windows_seen = wins
            errs = [w for w in wins if w["is_error_dialog"]]
            if errs:
                error_dialogs = errs
                break
        time.sleep(0.35)

    if screenshot_path is not None and not exited_early and windows_seen:
        primary_win = next((w for w in windows_seen if not w["is_error_dialog"]), windows_seen[0])
        try:
            hwnd_int = int(primary_win["hwnd"], 16)
            shot_out = Path(screenshot_path).resolve()
            if _capture_window_png(hwnd_int, shot_out):
                saved_screenshot = str(shot_out)
        except Exception:
            pass

    _terminate_process_tree(proc)
    time.sleep(0.25)

    after_logs = _snapshot_logs(root)
    updated_logs: list[str] = []
    log_errors: list[dict[str, str]] = []

    for log_path, (mtime, size) in after_logs.items():
        prev = before_logs.get(log_path)
        if prev is None or mtime > prev[0] or size != prev[1]:
            updated_logs.append(log_path.name)
            prev_size = prev[1] if (prev is not None and size > prev[1]) else 0
            log_errors.extend(scan_log_file_for_errors(log_path, byte_offset=prev_size))

    # Scan visible window titles and Win32 menu bar items for Shift-JIS/CP1252 mojibake
    mojibake_findings: list[dict[str, str]] = []
    all_menu_items: list[str] = []
    for w in windows_seen:
        wtitle = w.get("title", "")
        m_title = detect_mojibake(wtitle)
        if m_title:
            mojibake_findings.append({"source": "window_title", "kind": m_title, "text": wtitle})
        for mitem in w.get("menu_items", []):
            all_menu_items.append(mitem)
            m_menu = detect_mojibake(mitem)
            if m_menu:
                mojibake_findings.append({"source": "win32_menu", "kind": m_menu, "text": mitem})

    passed = (
        (not exited_early)
        and (not error_dialogs)
        and (not log_errors)
        and (not mojibake_findings)
    )

    reasons: list[str] = []
    if exited_early:
        reasons.append(f"Process exited early within {wait_s:.1f}s (exit_code={exit_code})")
    if error_dialogs:
        reasons.append(f"Error dialog popped up: {error_dialogs[0].get('title') or error_dialogs[0].get('dialog_text')}")
    if log_errors:
        reasons.append(f"Runtime exception detected in {log_errors[0]['file']} ({log_errors[0]['code']})")
    if mojibake_findings:
        reasons.append(
            f"Mojibake detected in {mojibake_findings[0]['source']}: {mojibake_findings[0]['text']!r}"
        )

    return {
        "ok": True,
        "passed": passed,
        "exe": str(target_exe),
        "wait_seconds": wait_s,
        "exited_early": exited_early,
        "exit_code": exit_code,
        "windows_detected": windows_seen,
        "menu_items": all_menu_items,
        "mojibake_findings": mojibake_findings,
        "screenshot_path": saved_screenshot,
        "error_dialogs": error_dialogs,
        "updated_logs": updated_logs,
        "log_errors": log_errors,
        "failure_summary": reasons,
        "guidance": (
            "Patched build booted cleanly on native Windows without Locale Emulator."
            if passed
            else "BLOCKED: Fix the runtime crash, exception, or menu/title mojibake above (check `version.dll` `hook_menus=true` and translate system UI scripts like `Menus.tjs`) before packaging."
        ),
    }


def smoke_test_game(
    patched_dir: str | Path,
    exe_name: str | None = None,
    wait_s: float = 5.0,
    work_dir: str | Path | None = None,
    capture_screenshot: bool = True,
) -> dict[str, Any]:
    """MCP/CLI entry point for native Windows launch smoke test with persistent `run-state.json` tracking."""
    root = Path(patched_dir).resolve()
    exe_path = (root / exe_name).resolve() if exe_name else None
    shot_path = (Path(work_dir).resolve() / "smoke_screenshot.png") if (work_dir and capture_screenshot) else None
    res = run_launch_smoke_test(root, exe_path=exe_path, wait_seconds=wait_s, screenshot_path=shot_path)
    passed = bool(res.get("passed"))
    res["ok"] = passed

    if work_dir:
        exe_label = Path(res["exe"]).name if res.get("exe") else (exe_name or "unknown.exe")
        if passed:
            update_stage(
                work_dir,
                "smoke_tested",
                f"Native launch smoke test passed for {exe_label}",
                extra_updates={"smoke_test_passed": True},
            )
        else:
            update_stage(
                work_dir,
                "smoke_test_failed",
                f"Native launch smoke test FAILED for {exe_label}: {'; '.join(res.get('failure_summary', []))}",
                extra_updates={"smoke_test_passed": False},
            )
    return res
