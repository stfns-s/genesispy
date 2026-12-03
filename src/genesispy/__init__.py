"""genesispy — Python port of the Genesis2 Chip Generator."""

from __future__ import annotations

from importlib import import_module
from typing import Any

__version__ = "0.6.6"

# Public names loaded on first use, so importing a submodule does not import the engine.
_LAZY = {
    "expand": "genesispy.api",
    "add_parameter_arguments": "genesispy.cli_common",
    "parameter_kwargs": "genesispy.cli_common",
}


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module 'genesispy' has no attribute {name!r}")
    return getattr(import_module(module), name)


def __dir__() -> list[str]:
    return sorted({*globals(), *_LAZY})
