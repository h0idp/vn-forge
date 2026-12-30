"""Command-line interface for vn-forge."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .adapters import check_external_tools, get_adapter, get_engine_recipe, run_roundtrip_test
from .engine_registry import detect_engine
from .handoff import build_rust_patcher
from .locale_shim import build_locale_shim
from .locales import resolve_locale_guides
from .manifest import build_manifest, verify_manifest
from .project import init_project
from .re_tools import (
    assess_locale_compatibility,
    inspect_binary_headers,
    inspect_pe_imports,
    scan_text_encodings,
)
from .schemas import ProjectMeta, ScriptDocument
from .smoke_test import smoke_test_game
from .tool_manager import install_common_tools, run_managed_tool
from .ui_audit import audit_ui_assets
from .validator import validate_document


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vn-forge",
        description="Engine-agnostic visual novel localization CLI & MCP pipeline.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize a single-folder vn-forge project (`original/`, `work/`, `patched/`, `release/`).")
    p_init.add_argument("project_dir")
    p_init.add_argument("--title", default=None, help="Game title (defaults to folder name).")
    p_init.add_argument("--project-id", default=None, help="Optional project slug.")
    p_init.add_argument("--source-game-dir", default=None, help="Optional path to untouched game folder to copy into original/.")
    p_init.add_argument("--no-copy", action="store_true", help="Reference --source-game-dir in place instead of copying into original/.")
    p_init.add_argument("--source-lang", default="ja")
    p_init.add_argument("--target-lang", default="es-419")
    p_init.add_argument("--vndb", default="", help="Optional VNDB title or ID (e.g. v1234).")

    p_det = sub.add_parser("detect", help="Fingerprint a visual novel directory.")
    p_det.add_argument("game_dir")

    p_man = sub.add_parser("manifest", help="Build a read-only SHA-256 source manifest.")
    p_man.add_argument("source_dir")
    p_man.add_argument("-o", "--output", required=True)

    p_ver = sub.add_parser("verify-manifest", help="Verify source directory integrity.")
    p_ver.add_argument("source_dir")
    p_ver.add_argument("manifest_path")

    p_rt = sub.add_parser("roundtrip", help="Run identity round-trip test for an adapter.")
    p_rt.add_argument("source_dir")
    p_rt.add_argument("--adapter", default="builtin:renpy")

    p_val = sub.add_parser("validate", help="Run automated QA gates on a workspace.")
    p_val.add_argument("work_dir")
    p_val.add_argument("--strict", action="store_true")

    p_loc = sub.add_parser("locales", help="Resolve source/target localization guides for any language pair.")
    p_loc.add_argument("source_lang")
    p_loc.add_argument("target_lang")

    p_font = sub.add_parser("audit-fonts", help="Audit release font cmap coverage against work/scripts.json.")
    p_font.add_argument("work_dir")
    p_font.add_argument("--font", action="append", required=True, help="Path to TTF/OTF/TTC (append ::FACE_INDEX for TTC).")
    p_font.add_argument("--probe", default="", help="Optional target-script probe string.")
    p_font.add_argument("--report", default="", help="Output JSON report path.")

    p_hdr = sub.add_parser("inspect-headers", help="Inspect magic bytes, entropy, and XOR hints.")
    p_hdr.add_argument("target_path")
    p_hdr.add_argument("--max-files", type=int, default=30)

    p_pe = sub.add_parser("inspect-pe", help="Inspect Windows PE headers and imported Win32 APIs.")
    p_pe.add_argument("exe_path")

    p_enc = sub.add_parser("scan-encodings", help="Scan a binary/script for UTF-8, UTF-16LE, or CP932 text.")
    p_enc.add_argument("file_path")

    p_rec = sub.add_parser("recipe", help="Show extraction/injection recipe for a known engine.")
    p_rec.add_argument("engine_id")

    sub.add_parser("check-tools", help="Check availability of optional external extraction tools.")

    p_inst = sub.add_parser("install-tools", help="Download/install common (or selected) external VN tools into tools/bin/.")
    p_inst.add_argument("--tool", action="append", default=None, help="Specific tool ID from tools/catalog.json (repeatable).")
    p_inst.add_argument("--force", action="store_true", help="Re-download even if already installed.")

    p_run = sub.add_parser("run-tool", help="Run a managed external tool by catalog ID.")
    p_run.add_argument("tool_id")
    p_run.add_argument("tool_args", nargs=argparse.REMAINDER)

    p_bp = sub.add_parser("build-patcher", help="Compile a per-game standalone Rust GUI `.exe` patcher with game name & icon.")
    p_bp.add_argument("work_dir")
    p_bp.add_argument("--out", default=None, help="Output release folder (default: <work_dir>/release).")
    p_bp.add_argument("--title", default=None, help="Game title (default: from work/meta.json).")
    p_bp.add_argument("--icon", default=None, help="Path to game .ico file (auto-detected from source_dir if omitted).")
    p_bp.add_argument("--exe-name", default=None, help="Output executable filename (default: <Title>-Patch.exe).")
    p_bp.add_argument("--version", default="1.0.0.0", help="Patch version (e.g. 1.0.0.0).")
    p_bp.add_argument("--no-embed", action="store_true", help="Do not embed work/payload/ inside the .exe (use external payload/).")
    p_bp.add_argument("--copy-payload", action="store_true", help="Also copy external work/payload/ next to the compiled .exe.")

    p_st = sub.add_parser("smoke-test", help="Launch patched game natively (no Locale Emulator) and scan for crashes/dialogs/logs.")
    p_st.add_argument("patched_dir")
    p_st.add_argument("--work-dir", default=None)
    p_st.add_argument("--exe", default=None, help="Optional executable filename inside patched_dir.")
    p_st.add_argument("--wait", type=float, default=5.0, help="Seconds to observe native startup.")

    p_lc = sub.add_parser("check-locale", help="Assess whether a game directory risks requiring Locale Emulator on modern Windows.")
    p_lc.add_argument("source_dir")

    p_ui = sub.add_parser("audit-ui", help="Audit system UI scripts, Win32 menu APIs, and graphical menu images.")
    p_ui.add_argument("scan_dir", help="Unpacked or game directory to scan for UI scripts and images.")
    p_ui.add_argument("--original", default=None, help="Original game directory (for PE menu API & .xp3 inspection).")
    p_ui.add_argument("--work-dir", default=None, help="Workspace directory (to cross-check work/scripts.json coverage).")

    p_sh = sub.add_parser("build-shim", help="Compile zero-Locale-Emulator proxy DLL (`version.dll`) + `vn_forge_shim.ini` into output_dir.")
    p_sh.add_argument("output_dir")
    p_sh.add_argument("--source-dir", default=None, help="Optional original game directory for auto arch & DLL detection.")
    p_sh.add_argument("--arch", choices=["auto", "x86", "x64"], default="auto")
    p_sh.add_argument("--preset", default="cp932_legacy", help="Shim preset: cp932_legacy, cp932_with_latin_font, cp1252_western, cp1251_cyrillic.")
    p_sh.add_argument("--codepage", type=int, default=None)
    p_sh.add_argument("--lcid", type=int, default=None)
    p_sh.add_argument("--charset", type=int, default=None)
    p_sh.add_argument("--face-name", default="")
    p_sh.add_argument("--private-font", default="")
    p_sh.add_argument("--hook-module", action="append", default=None, help="Extra game DLL name to IAT-hook (repeatable).")

    sub.add_parser("mcp", help="Launch the vn-forge MCP stdio server.")

    args = parser.parse_args(argv)

    if args.command == "init":
        res = init_project(
            project_dir=args.project_dir,
            title=args.title,
            project_id=args.project_id,
            source_game_dir=args.source_game_dir,
            copy_original=not args.no_copy,
            source_lang=args.source_lang,
            target_lang=args.target_lang,
            vndb_query=args.vndb,
        )
        _print_json(res)
    elif args.command == "detect":
        _print_json(detect_engine(args.game_dir))
    elif args.command == "manifest":
        res = build_manifest(args.source_dir, args.output)
        _print_json({"file_count": res["file_count"], "total_bytes": res["total_bytes"]})
    elif args.command == "verify-manifest":
        res = verify_manifest(args.source_dir, args.manifest_path)
        _print_json(res)
        return 0 if res["ok"] else 1
    elif args.command == "roundtrip":
        adapter = get_adapter(args.adapter)
        res = run_roundtrip_test(adapter, args.source_dir)
        _print_json(res)
        return 0 if res["passed"] else 1
    elif args.command == "validate":
        wdir = Path(args.work_dir)
        doc = ScriptDocument.model_validate_json((wdir / "scripts.json").read_text(encoding="utf-8"))
        meta = ProjectMeta.model_validate_json((wdir / "meta.json").read_text(encoding="utf-8"))
        res = validate_document(doc, meta, strict_untranslated=args.strict)
        _print_json(res)
        return 0 if res["passed"] else 1
    elif args.command == "locales":
        _print_json(resolve_locale_guides(args.source_lang, args.target_lang))
    elif args.command == "audit-fonts":
        wdir = Path(args.work_dir)
        out_report = Path(args.report) if args.report else wdir / "font_coverage_report.json"
        audit_script = Path(__file__).resolve().parents[2] / "scripts" / "audit_font_coverage.py"
        cmd = [
            sys.executable,
            str(audit_script),
            "--input",
            str(wdir / "scripts.json"),
            "--field",
            "translation",
            "--report",
            str(out_report),
        ]
        for fp in args.font:
            cmd.extend(["--font", fp])
        if args.probe:
            cmd.extend(["--probe", args.probe])
        return subprocess.run(cmd, check=False).returncode
    elif args.command == "inspect-headers":
        _print_json(inspect_binary_headers(args.target_path, max_files=args.max_files))
    elif args.command == "inspect-pe":
        _print_json(inspect_pe_imports(args.exe_path))
    elif args.command == "scan-encodings":
        _print_json(scan_text_encodings(args.file_path))
    elif args.command == "recipe":
        _print_json(get_engine_recipe(args.engine_id))
    elif args.command == "check-tools":
        _print_json(check_external_tools())
    elif args.command == "install-tools":
        res = install_common_tools(tool_ids=args.tool, force=args.force)
        _print_json(res)
        return 0 if res["ok"] else 1
    elif args.command == "run-tool":
        targs = list(args.tool_args)
        if targs and targs[0] == "--":
            targs = targs[1:]
        res = run_managed_tool(args.tool_id, targs)
        _print_json(res)
        return 0 if res["ok"] else 1
    elif args.command == "build-patcher":
        res = build_rust_patcher(
            work_dir=args.work_dir,
            output_dir=args.out,
            title=args.title,
            icon_path=args.icon,
            exe_name=args.exe_name,
            version=args.version,
            embed_payload=not args.no_embed,
            copy_payload=args.copy_payload or args.no_embed,
        )
        _print_json(res)
        return 0 if res["ok"] else 1
    elif args.command == "smoke-test":
        res = smoke_test_game(
            patched_dir=args.patched_dir,
            exe_name=args.exe,
            wait_s=args.wait,
            work_dir=args.work_dir,
        )
        _print_json(res)
        return 0 if res["ok"] else 1
    elif args.command == "check-locale":
        _print_json(assess_locale_compatibility(args.source_dir))
    elif args.command == "audit-ui":
        _print_json(
            audit_ui_assets(
                scan_dir=args.scan_dir,
                original_dir=args.original,
                work_dir=args.work_dir,
            )
        )
    elif args.command == "build-shim":
        res = build_locale_shim(
            output_dir=args.output_dir,
            source_dir=args.source_dir,
            arch=args.arch,
            preset=args.preset,
            codepage=args.codepage,
            lcid=args.lcid,
            charset=args.charset,
            face_name=args.face_name,
            private_font=args.private_font,
            hook_modules=args.hook_module,
        )
        _print_json(res)
        return 0 if res["ok"] else 1
    elif args.command == "mcp":
        from .mcp_server import main as run_mcp

        run_mcp()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
