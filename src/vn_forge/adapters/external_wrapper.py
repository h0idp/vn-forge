"""Configurable CLI wrapper for external tools (VNTextPatch, GARbro, etc.).

vn-forge does not bundle third-party binaries. Users configure local tool paths
via environment variables (e.g. VNTEXTPATCH_EXE) or explicit arguments.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


class ExternalToolWrapper:
    """Safe subprocess wrapper around user-installed VN extraction tools."""

    def __init__(self, tool_name: str, executable: str | Path | None = None) -> None:
        self.tool_name = tool_name
        env_key = f"{tool_name.upper().replace('-', '_')}_EXE"
        resolved = executable or os.environ.get(env_key) or shutil.which(tool_name)
        self.executable = str(resolved) if resolved else None

    def is_available(self) -> bool:
        return bool(self.executable and Path(self.executable).exists())

    def run(
        self,
        args: list[str],
        cwd: str | Path | None = None,
        timeout_s: int = 300,
    ) -> dict[str, Any]:
        if not self.is_available():
            return {
                "ok": False,
                "error": (
                    f"External tool '{self.tool_name}' not found. "
                    f"Install it locally and set {self.tool_name.upper().replace('-', '_')}_EXE "
                    "or add it to PATH."
                ),
            }

        proc = subprocess.run(
            [self.executable, *args],  # type: ignore[list-item]
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout[-4000:],
            "stderr": proc.stderr[-4000:],
        }
