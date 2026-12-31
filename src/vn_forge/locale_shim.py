"""Zero-Locale-Emulator Windows proxy DLL (`version.dll`) builder & INI config generator."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Literal

from .manifest import sha256_file
from .re_tools import assess_locale_compatibility

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SHIM_DIR = REPO_ROOT / "shim"

ARCH_TO_RUST_TARGET: dict[str, str] = {
    "x86": "i686-pc-windows-msvc",
    "x64": "x86_64-pc-windows-msvc",
}

PRESETS: dict[str, dict[str, Any]] = {
    "cp932_legacy": {
        "codepage": 932,
        "lcid": 1041,
        "charset": -1,
        "hook_multibyte": True,
        "hook_locale_queries": True,
        "hook_file_paths": True,
        "hook_window_text": True,
        "hook_menus": True,
        "hook_fonts": True,
    },
    "cp932_with_latin_font": {
        "codepage": 932,
        "lcid": 1041,
        "charset": 0,
        "hook_multibyte": True,
        "hook_locale_queries": True,
        "hook_file_paths": True,
        "hook_window_text": True,
        "hook_menus": True,
        "hook_fonts": True,
    },
    "cp1252_western": {
        "codepage": 1252,
        "lcid": 1033,
        "charset": 0,
        "hook_multibyte": True,
        "hook_locale_queries": True,
        "hook_file_paths": True,
        "hook_window_text": True,
        "hook_menus": True,
        "hook_fonts": True,
    },
    "cp1251_cyrillic": {
        "codepage": 1251,
        "lcid": 1049,
        "charset": 204,
        "hook_multibyte": True,
        "hook_locale_queries": True,
        "hook_file_paths": True,
        "hook_window_text": True,
        "hook_menus": True,
        "hook_fonts": True,
    },
}


def render_shim_ini(
    codepage: int = 932,
    lcid: int = 1041,
    charset: int = -1,
    face_name: str = "",
    private_font: str = "",
    hook_modules: list[str] | None = None,
    hook_multibyte: bool = True,
    hook_locale_queries: bool = True,
    hook_file_paths: bool = True,
    hook_window_text: bool = True,
    hook_menus: bool = True,
    hook_fonts: bool = True,
    hook_display: bool = False,
    logical_width: int = 800,
    logical_height: int = 600,
    extra_args: str = "",
) -> str:
    """Render a deterministic `vn_forge_shim.ini` configuration string."""
    b = lambda v: "true" if v else "false"
    mods = ", ".join(m.strip() for m in (hook_modules or []) if m.strip())
    lines = [
        "# vn-forge Zero-Locale-Emulator Compatibility Shim Configuration",
        "[locale]",
        f"codepage={int(codepage)}",
        f"lcid={int(lcid)}",
        "",
        "[font]",
        f"charset={int(charset)}",
        f"face_name={face_name.strip()}",
        f"private_font={private_font.strip()}",
        "",
        "[compat]",
        f"hook_modules={mods}",
        f"hook_multibyte={b(hook_multibyte)}",
        f"hook_locale_queries={b(hook_locale_queries)}",
        f"hook_file_paths={b(hook_file_paths)}",
        f"hook_window_text={b(hook_window_text)}",
        f"hook_menus={b(hook_menus)}",
        f"hook_fonts={b(hook_fonts)}",
        "",
        "[display]",
        f"hook_display={b(hook_display)}",
        f"logical_width={int(logical_width)}",
        f"logical_height={int(logical_height)}",
        f"extra_args={extra_args.strip()}",
        "",
    ]
    return "\n".join(lines)


def write_shim_config(
    output_dir: str | Path,
    preset: str | None = None,
    codepage: int | None = None,
    lcid: int | None = None,
    charset: int | None = None,
    face_name: str = "",
    private_font: str = "",
    hook_modules: list[str] | None = None,
    hook_multibyte: bool | None = None,
    hook_locale_queries: bool | None = None,
    hook_file_paths: bool | None = None,
    hook_window_text: bool | None = None,
    hook_menus: bool | None = None,
    hook_fonts: bool | None = None,
    hook_display: bool = False,
    logical_width: int = 800,
    logical_height: int = 600,
    extra_args: str = "",
) -> Path:
    """Write `vn_forge_shim.ini` inside `output_dir` using an optional preset + overrides."""
    base = dict(PRESETS.get(preset or "cp932_legacy", PRESETS["cp932_legacy"]))
    if codepage is not None:
        base["codepage"] = codepage
    if lcid is not None:
        base["lcid"] = lcid
    if charset is not None:
        base["charset"] = charset
    if hook_multibyte is not None:
        base["hook_multibyte"] = hook_multibyte
    if hook_locale_queries is not None:
        base["hook_locale_queries"] = hook_locale_queries
    if hook_file_paths is not None:
        base["hook_file_paths"] = hook_file_paths
    if hook_window_text is not None:
        base["hook_window_text"] = hook_window_text
    if hook_menus is not None:
        base["hook_menus"] = hook_menus
    if hook_fonts is not None:
        base["hook_fonts"] = hook_fonts

    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    ini_path = out_dir / "vn_forge_shim.ini"
    ini_path.write_text(
        render_shim_ini(
            codepage=base["codepage"],
            lcid=base["lcid"],
            charset=base["charset"],
            face_name=face_name,
            private_font=private_font,
            hook_modules=hook_modules,
            hook_multibyte=base["hook_multibyte"],
            hook_locale_queries=base["hook_locale_queries"],
            hook_file_paths=base["hook_file_paths"],
            hook_window_text=base["hook_window_text"],
            hook_menus=base["hook_menus"],
            hook_fonts=base["hook_fonts"],
            hook_display=hook_display,
            logical_width=logical_width,
            logical_height=logical_height,
            extra_args=extra_args,
        ),
        encoding="utf-8",
    )
    return ini_path


def _ensure_rust_target(target_triple: str) -> tuple[bool, str]:
    rustup = shutil.which("rustup")
    if not rustup:
        return True, ""
    listed = subprocess.run(
        [rustup, "target", "list", "--installed"],
        capture_output=True,
        text=True,
        check=False,
    )
    if target_triple in listed.stdout.splitlines():
        return True, ""
    add = subprocess.run(
        [rustup, "target", "add", target_triple],
        capture_output=True,
        text=True,
        check=False,
    )
    if add.returncode != 0:
        return False, (add.stderr or add.stdout).strip()[-1000:]
    return True, "installed"


def build_locale_shim(
    output_dir: str | Path,
    source_dir: str | Path | None = None,
    arch: Literal["auto", "x86", "x64"] = "auto",
    preset: str = "cp932_legacy",
    codepage: int | None = None,
    lcid: int | None = None,
    charset: int | None = None,
    face_name: str = "",
    private_font: str = "",
    hook_modules: list[str] | None = None,
    hook_multibyte: bool | None = None,
    hook_locale_queries: bool | None = None,
    hook_file_paths: bool | None = None,
    hook_window_text: bool | None = None,
    hook_menus: bool | None = None,
    hook_fonts: bool | None = None,
    hook_display: bool = False,
    logical_width: int = 800,
    logical_height: int = 600,
    extra_args: str = "",
    product_name: str = "vn-forge Locale Compatibility Shim",
    version: str = "1.0.0.0",
    shim_dir: str | Path | None = None,
    timeout_s: int = 300,
) -> dict[str, Any]:
    """Compile the zero-Locale-Emulator proxy DLL (`version.dll`) for x86 or x64 and write `vn_forge_shim.ini`."""
    sdir = Path(shim_dir).resolve() if shim_dir else DEFAULT_SHIM_DIR
    if not (sdir / "Cargo.toml").is_file():
        raise FileNotFoundError(f"Rust locale shim crate not found at: {sdir}")

    if not shutil.which("cargo"):
        return {
            "ok": False,
            "error": "Rust `cargo` was not found in PATH. Install Rust via https://rustup.rs/.",
        }

    resolved_arch: str = arch
    detected_modules: list[str] = list(hook_modules) if hook_modules is not None else []
    if source_dir and (resolved_arch == "auto" or hook_modules is None):
        report = assess_locale_compatibility(source_dir)
        if resolved_arch == "auto":
            resolved_arch = report.get("recommended_arch") or "x86"
        if hook_modules is None and report.get("game_dlls_with_ansi_apis"):
            detected_modules = list(report["game_dlls_with_ansi_apis"])
    elif resolved_arch == "auto":
        resolved_arch = "x86"

    target_triple = ARCH_TO_RUST_TARGET.get(resolved_arch)
    if not target_triple:
        return {
            "ok": False,
            "error": f"Unsupported shim architecture '{resolved_arch}'. Use 'x86' or 'x64'.",
        }

    ok_target, target_err = _ensure_rust_target(target_triple)
    if not ok_target:
        return {
            "ok": False,
            "error": f"Could not install Rust target {target_triple}: {target_err}",
        }

    env = os.environ.copy()
    env["VN_FORGE_SHIM_PRODUCT"] = product_name
    env["VN_FORGE_SHIM_VERSION"] = version

    proc = subprocess.run(
        ["cargo", "build", "--release", "--target", target_triple],
        cwd=str(sdir),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    if proc.returncode != 0:
        return {
            "ok": False,
            "arch": resolved_arch,
            "target": target_triple,
            "returncode": proc.returncode,
            "stdout": proc.stdout[-2000:],
            "stderr": proc.stderr[-3000:],
        }

    built_dll = sdir / "target" / target_triple / "release" / "vn_forge_shim.dll"
    if not built_dll.is_file():
        return {"ok": False, "error": f"Compiled shim DLL not found: {built_dll}"}

    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    dst_dll = out_dir / "version.dll"
    shutil.copy2(built_dll, dst_dll)

    ini_path = write_shim_config(
        output_dir=out_dir,
        preset=preset,
        codepage=codepage,
        lcid=lcid,
        charset=charset,
        face_name=face_name,
        private_font=private_font,
        hook_modules=detected_modules,
        hook_multibyte=hook_multibyte,
        hook_locale_queries=hook_locale_queries,
        hook_file_paths=hook_file_paths,
        hook_window_text=hook_window_text,
        hook_menus=hook_menus,
        hook_fonts=hook_fonts,
        hook_display=hook_display,
        logical_width=logical_width,
        logical_height=logical_height,
        extra_args=extra_args,
    )

    return {
        "ok": True,
        "arch": resolved_arch,
        "target": target_triple,
        "dll_path": str(dst_dll),
        "dll_size_bytes": dst_dll.stat().st_size,
        "dll_sha256": sha256_file(dst_dll),
        "ini_path": str(ini_path),
        "hook_modules": detected_modules,
    }
