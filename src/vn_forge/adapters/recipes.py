"""Data-driven external CLI recipes for popular VN engines (loaded from `engines/recipes.json`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..tool_manager import check_all_tools

DEFAULT_RECIPES_PATH = Path(__file__).resolve().parents[3] / "engines" / "recipes.json"


def load_recipes(recipes_path: str | Path | None = None) -> dict[str, dict[str, Any]]:
    path = Path(recipes_path) if recipes_path else DEFAULT_RECIPES_PATH
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return dict(data.get("recipes", {}))


def check_external_tools() -> dict[str, Any]:
    """Check which managed external extraction tools are currently available on this machine."""
    return check_all_tools()


def get_engine_recipe(
    engine_id: str,
    recipes_path: str | Path | None = None,
) -> dict[str, Any]:
    """Return concrete extraction/injection recipe steps and tool availability for `engine_id`."""
    recipes = load_recipes(recipes_path)
    recipe = recipes.get(engine_id)
    if recipe is None:
        return {
            "engine_id": engine_id,
            "has_recipe": False,
            "guidance": (
                "No pre-built external recipe for this engine yet. "
                "Use vn-reverse-engineer: first research existing open-source community tools "
                "(register_external_tool_tool + install_external_tools_tool), or reverse-engineer "
                "a custom adapter (inspect_binary_headers_tool, inspect_pe_imports_tool, "
                "scan_text_encodings_tool, scaffold_engine_adapter_tool), verify round-trip, "
                "promote, and commit via prepare_engine_contribution_tool."
            ),
        }
    tool_status = check_external_tools()
    return {
        "engine_id": engine_id,
        "has_recipe": True,
        "recipe": recipe,
        "required_tools_status": {t: tool_status.get(t) for t in recipe.get("tools", [])},
    }
