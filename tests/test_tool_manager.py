"""Tests for managed external tools catalog, registration, local resolution, and execution."""

from __future__ import annotations

import json
from pathlib import Path

from vn_forge.tool_manager import (
    check_all_tools,
    load_tool_catalog,
    register_external_tool,
    resolve_tool_executable,
    run_managed_tool,
)


def test_default_catalog_has_common_tools() -> None:
    data = load_tool_catalog()
    tools = data["tools"]
    for required in ("vntextpatch", "garbro", "rpatool", "unrpyc", "uberwolf", "wolftl", "pylivemaker"):
        assert required in tools
    assert tools["vntextpatch"]["install_by_default"] is True
    assert tools["pylivemaker"]["install_by_default"] is False


def test_register_resolve_and_run_python_tool(tmp_path: Path) -> None:
    catalog_path = tmp_path / "catalog.json"
    bin_dir = tmp_path / "bin"
    catalog_path.write_text(json.dumps({"schema_version": "1.0.0", "tools": {}}), encoding="utf-8")

    reg = register_external_tool(
        tool_id="demo_unpack",
        name="Demo Unpacker",
        repo="example/demo-unpack",
        license_id="MIT",
        binary="demo_unpack.py",
        install_type="github_raw_script",
        raw_url="https://example.invalid/demo_unpack.py",
        purpose="Unpack demo archives",
        engines=["demo_engine"],
        python_script=True,
        catalog_path=catalog_path,
    )
    assert reg["registered"] is True

    # Before binary exists -> unavailable
    status_before = check_all_tools(catalog_path=catalog_path, bin_dir=bin_dir)
    assert status_before["demo_unpack"]["available"] is False

    # Drop synthetic python script inside tools/bin/demo_unpack/
    script_dir = bin_dir / "demo_unpack"
    script_dir.mkdir(parents=True)
    (script_dir / "demo_unpack.py").write_text(
        "import sys\nprint('ARGS:' + ','.join(sys.argv[1:]))\n",
        encoding="utf-8",
    )

    exe, is_py = resolve_tool_executable("demo_unpack", catalog_path=catalog_path, bin_dir=bin_dir)
    assert exe is not None
    assert is_py is True

    res = run_managed_tool(
        "demo_unpack",
        ["extract", "foo.arc"],
        catalog_path=catalog_path,
        bin_dir=bin_dir,
    )
    assert res["ok"] is True
    assert "ARGS:extract,foo.arc" in res["stdout"]
