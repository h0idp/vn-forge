"""Parameterized external CLI recipes for popular VN engines (no bundled binaries)."""

from __future__ import annotations

from typing import Any

from .external_wrapper import ExternalToolWrapper

EXTERNAL_TOOLS_CATALOG: dict[str, dict[str, str]] = {
    "vntextpatch": {
        "env": "VNTEXTPATCH_EXE",
        "binary": "VNTextPatch.exe",
        "purpose": "Extract/re-inject scripts across KiriKiri, Artemis, BGI, CatSystem2, Siglus, RealLive, Majiro, Softpal, NScripter, YU-RIS, QLIE, NeXAS.",
    },
    "garbro": {
        "env": "GARBRO_EXE",
        "binary": "GARbro.Console.exe",
        "purpose": "Unpack Japanese VN archives (.xp3, .pfs, .arc, .int, .ypf, .pack, .pac).",
    },
    "rpatool": {
        "env": "RPATOOL_EXE",
        "binary": "rpatool",
        "purpose": "Unpack/repack Ren'Py .rpa archives.",
    },
    "unrpyc": {
        "env": "UNRPYC_EXE",
        "binary": "unrpyc",
        "purpose": "Decompile Ren'Py .rpyc files into .rpy for builtin:renpy.",
    },
    "pylivemaker": {
        "env": "PYLIVEMAKER_EXE",
        "binary": "lmlsb",
        "purpose": "Extract/re-inject LiveMaker .lsb scripts.",
    },
    "uberwolf": {
        "env": "UBERWOLF_EXE",
        "binary": "UberWolfCli.exe",
        "purpose": "Unpack WOLF RPG Editor .wolf archives.",
    },
    "wolftl": {
        "env": "WOLFTL_EXE",
        "binary": "WolfTL.exe",
        "purpose": "Extract/re-inject WOLF RPG Editor strings.",
    },
}

ENGINE_RECIPES: dict[str, dict[str, Any]] = {
    "renpy": {
        "builtin_adapter": "builtin:renpy",
        "packed_steps": [
            "If game/ contains .rpa archives: rpatool -x game/archive.rpa -o work/unpacked/",
            "If only .rpyc files exist: unrpyc work/unpacked/game/",
            "Run extract_scripts(..., adapter_id='builtin:renpy') against work/unpacked/ (or source_dir if .rpy exists).",
        ],
        "tools": ["rpatool", "unrpyc"],
    },
    "rpgmaker_mv_mz": {
        "builtin_adapter": "builtin:rpgmaker_mv_mz",
        "packed_steps": [
            "Run extract_scripts(..., adapter_id='builtin:rpgmaker_mv_mz') directly against source_dir.",
        ],
        "tools": [],
    },
    "kirikiri": {
        "builtin_adapter": "builtin:json_passthrough",
        "extract_steps": [
            "Unpack data.xp3 into work/unpacked/ using GARbro.Console.exe (use scripts/locate_garbro.ps1 on Windows).",
            "Run VNTextPatch.exe extractlocal work/unpacked/ work/vntext_json/ --format=json",
            "Run extract_scripts(source_dir='work/vntext_json', adapter_id='builtin:json_passthrough')",
        ],
        "inject_steps": [
            "Run reinject_scripts(source_dir='work/vntext_json', output_dir='work/vntext_json_tr')",
            "Run VNTextPatch.exe insertlocal work/unpacked/ work/vntext_json_tr/ work/reinjected/",
        ],
        "tools": ["garbro", "vntextpatch"],
    },
    "artemis": {
        "builtin_adapter": "builtin:json_passthrough",
        "extract_steps": [
            "Unpack root.pfs / *.pfs into work/unpacked/ using GARbro.Console.exe.",
            "Run VNTextPatch.exe extractlocal work/unpacked/ work/vntext_json/ --format=json",
            "Run extract_scripts(source_dir='work/vntext_json', adapter_id='builtin:json_passthrough')",
        ],
        "inject_steps": [
            "Run reinject_scripts(source_dir='work/vntext_json', output_dir='work/vntext_json_tr')",
            "Run VNTextPatch.exe insertlocal work/unpacked/ work/vntext_json_tr/ work/reinjected/",
        ],
        "tools": ["garbro", "vntextpatch"],
    },
    "bgi_ethornell": {
        "builtin_adapter": "builtin:json_passthrough",
        "extract_steps": [
            "Unpack *.arc script pack into work/unpacked/ using GARbro.Console.exe.",
            "Run VNTextPatch.exe extractlocal work/unpacked/ work/vntext_json/ --format=json",
            "Run extract_scripts(source_dir='work/vntext_json', adapter_id='builtin:json_passthrough')",
        ],
        "inject_steps": [
            "Run reinject_scripts(source_dir='work/vntext_json', output_dir='work/vntext_json_tr')",
            "Run VNTextPatch.exe insertlocal work/unpacked/ work/vntext_json_tr/ work/reinjected/",
        ],
        "tools": ["garbro", "vntextpatch"],
    },
    "catsystem2": {
        "builtin_adapter": "builtin:json_passthrough",
        "extract_steps": [
            "Unpack scene.int into work/unpacked/ using GARbro.Console.exe.",
            "Run VNTextPatch.exe extractlocal work/unpacked/ work/vntext_json/ --format=json",
            "Run extract_scripts(source_dir='work/vntext_json', adapter_id='builtin:json_passthrough')",
        ],
        "inject_steps": [
            "Run reinject_scripts(source_dir='work/vntext_json', output_dir='work/vntext_json_tr')",
            "Run VNTextPatch.exe insertlocal work/unpacked/ work/vntext_json_tr/ work/reinjected/",
        ],
        "tools": ["garbro", "vntextpatch"],
    },
    "siglus": {
        "builtin_adapter": "builtin:json_passthrough",
        "extract_steps": [
            "Extract Scene.pck strings with VNTextPatch.exe extractlocal -> work/vntext_json/.",
            "Run extract_scripts(source_dir='work/vntext_json', adapter_id='builtin:json_passthrough').",
        ],
        "inject_steps": [
            "Run reinject_scripts -> work/vntext_json_tr/ and rebuild Scene.pck with VNTextPatch.exe insertlocal.",
        ],
        "tools": ["vntextpatch"],
    },
    "livemaker": {
        "builtin_adapter": "builtin:json_passthrough",
        "extract_steps": [
            "Run lmlsb extractcsv / pylivemaker against *.lsb scripts into work/unpacked/.",
            "Convert or load TSV via builtin:json_passthrough.",
        ],
        "inject_steps": [
            "Run lmlsb insertcsv to rebuild translated *.lsb scripts into work/reinjected/.",
        ],
        "tools": ["pylivemaker"],
    },
    "wolfrpg": {
        "builtin_adapter": "builtin:json_passthrough",
        "extract_steps": [
            "Unpack Data.wolf with UberWolfCli.exe into work/unpacked/.",
            "Run WolfTL.exe to dump JSON/text tables and ingest with builtin:json_passthrough.",
        ],
        "inject_steps": [
            "Re-inject translated tables via WolfTL.exe into work/reinjected/.",
        ],
        "tools": ["uberwolf", "wolftl"],
    },
}


def check_external_tools() -> dict[str, Any]:
    """Check which optional external extraction tools are currently available on this machine."""
    status: dict[str, Any] = {}
    for key, info in EXTERNAL_TOOLS_CATALOG.items():
        wrapper = ExternalToolWrapper(key)
        status[key] = {
            "available": wrapper.is_available(),
            "resolved_path": wrapper.executable,
            "env_var": info["env"],
            "binary": info["binary"],
            "purpose": info["purpose"],
        }
    return status


def get_engine_recipe(engine_id: str) -> dict[str, Any]:
    """Return concrete extraction/injection recipe steps and tool availability for `engine_id`."""
    recipe = ENGINE_RECIPES.get(engine_id)
    if recipe is None:
        return {
            "engine_id": engine_id,
            "has_recipe": False,
            "guidance": (
                "No pre-built external recipe for this engine yet. "
                "Use vn-reverse-engineer (inspect_binary_headers, inspect_pe_imports, "
                "scan_text_encodings, scaffold_engine_adapter) to investigate, build a "
                "quarantined adapter + playbook, pass round-trip, and contribute it back."
            ),
        }
    tool_status = check_external_tools()
    return {
        "engine_id": engine_id,
        "has_recipe": True,
        "recipe": recipe,
        "required_tools_status": {t: tool_status.get(t) for t in recipe.get("tools", [])},
    }
