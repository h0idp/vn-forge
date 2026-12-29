"""Command-line interface for vn-forge."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .adapters import check_external_tools, get_adapter, get_engine_recipe, run_roundtrip_test
from .engine_registry import detect_engine
from .locales import resolve_locale_guides
from .manifest import build_manifest, verify_manifest
from .re_tools import inspect_binary_headers, inspect_pe_imports, scan_text_encodings
from .schemas import ProjectMeta, ScriptDocument
from .validator import validate_document


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vn-forge",
        description="Engine-agnostic visual novel localization CLI & MCP pipeline.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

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

    sub.add_parser("mcp", help="Launch the vn-forge MCP stdio server.")

    args = parser.parse_args(argv)

    if args.command == "detect":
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
    elif args.command == "mcp":
        from .mcp_server import main as run_mcp

        run_mcp()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
