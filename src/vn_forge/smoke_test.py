"""Native Windows launch smoke test (Zero-Locale-Emulator runtime gate).

Launches the patched visual novel executable natively (NO Locale Emulator) for a short window,
detects early crashes, modal error dialogs (Win32 `#32770` / MessageBox / engine error windows),
and newly generated exception logs (KiriKiri `*.console.log`, Ren'Py `traceback.txt`, Unity
`Player.log`, generic `error.txt` / `crash*.log`), then cleans up the child process.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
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
        found.append(
            {
                "hwnd": hex(hwnd),
                "class": cls,
                "title": title,
                "dialog_text": " | ".join(dialog_texts),
                "is_error_dialog": is_error_dialog,
            }
        )
        return True

    user32.EnumWindows(EnumWindowsProc(_cb), 0)
    return found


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

    passed = (not exited_early) and (not error_dialogs) and (not log_errors)

    reasons: list[str] = []
    if exited_early:
        reasons.append(f"Process exited early within {wait_s:.1f}s (exit_code={exit_code})")
    if error_dialogs:
        reasons.append(f"Error dialog popped up: {error_dialogs[0].get('title') or error_dialogs[0].get('dialog_text')}")
    if log_errors:
        reasons.append(f"Runtime exception detected in {log_errors[0]['file']} ({log_errors[0]['code']})")

    return {
        "ok": True,
        "passed": passed,
        "exe": str(target_exe),
        "wait_seconds": wait_s,
        "exited_early": exited_early,
        "exit_code": exit_code,
        "windows_detected": windows_seen,
        "error_dialogs": error_dialogs,
        "updated_logs": updated_logs,
        "log_errors": log_errors,
        "failure_summary": reasons,
        "guidance": (
            "Patched build booted cleanly on native Windows without Locale Emulator."
            if passed
            else "BLOCKED: Fix the runtime crash/exception above before calling build_patch_handoff or build_rust_patcher_tool."
        ),
    }


def smoke_test_game(
    patched_dir: str | Path,
    exe_name: str | None = None,
    wait_s: float = 5.0,
    work_dir: str | Path | None = None,
) -> dict[str, Any]:
    """MCP/CLI entry point for native Windows launch smoke test with persistent `run-state.json` tracking."""
    root = Path(patched_dir).resolve()
    exe_path = (root / exe_name).resolve() if exe_name else None
    res = run_launch_smoke_test(root, exe_path=exe_path, wait_seconds=wait_s)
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
