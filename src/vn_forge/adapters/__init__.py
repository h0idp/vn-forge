"""Engine adapters for extracting and re-injecting visual novel scripts."""

from .base import EngineAdapter, ExtractionReport, run_roundtrip_test
from .json_passthrough import JsonPassthroughAdapter
from .kirikiriz_psb import KiriKiriZPsbAdapter
from .renpy import RenPyAdapter
from .rpgmaker import RpgMakerMvMzAdapter
from .external_wrapper import ExternalToolWrapper
from .recipes import check_external_tools, get_engine_recipe

ADAPTERS: dict[str, type[EngineAdapter]] = {
    "builtin:renpy": RenPyAdapter,
    "builtin:json_passthrough": JsonPassthroughAdapter,
    "builtin:kirikiriz_psb": KiriKiriZPsbAdapter,
    "builtin:rpgmaker_mv_mz": RpgMakerMvMzAdapter,
}


def get_adapter(adapter_id: str) -> EngineAdapter:
    cls = ADAPTERS.get(adapter_id)
    if cls is None:
        raise KeyError(
            f"Adapter '{adapter_id}' is not a built-in Python adapter. "
            f"Available built-ins: {sorted(ADAPTERS)}. "
            "For external engines, use ExternalToolWrapper or a quarantined custom adapter."
        )
    return cls()


__all__ = [
    "ADAPTERS",
    "EngineAdapter",
    "ExtractionReport",
    "ExternalToolWrapper",
    "JsonPassthroughAdapter",
    "KiriKiriZPsbAdapter",
    "RenPyAdapter",
    "RpgMakerMvMzAdapter",
    "check_external_tools",
    "get_adapter",
    "get_engine_recipe",
    "run_roundtrip_test",
]
