"""Session-scoped pytest setup.

Prepends ``<repo>/bin`` to ``PATH`` so demo Makefiles that invoke
``genesispy`` / ``gvpy`` resolve to the in-tree launchers without
requiring ``pip install -e .``.
"""

from __future__ import annotations

import os
import site
import sys
import sysconfig
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "bin"

if BIN_DIR.is_dir():
    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    if str(BIN_DIR) not in path_parts:
        os.environ["PATH"] = str(BIN_DIR) + os.pathsep + os.environ.get("PATH", "")


_KEPT_MODULE_PREFIXES = ("genesispy", "_pytest", "pytest")
_LIBRARY_DIRS = tuple(
    {
        Path(d).resolve()
        for d in (
            *(sysconfig.get_paths()[k] for k in ("stdlib", "platstdlib", "purelib", "platlib")),
            *site.getsitepackages(),
            site.getusersitepackages(),
        )
    }
)


def _keep_added_module(name: str) -> bool:
    if name.startswith(_KEPT_MODULE_PREFIXES):
        return True
    module_file = getattr(sys.modules[name], "__file__", None)
    if module_file is None:
        return True
    resolved = Path(module_file).resolve()
    return any(resolved.is_relative_to(d) for d in _LIBRARY_DIRS)


@pytest.fixture(autouse=True)
def _restore_import_state():
    """Undo a test's ``sys.path`` entries and the modules it imported from anywhere else.
    Genesispy, pytest, standard-library, site-packages and file-less modules stay loaded, since
    a module already loaded may hold a reference to them."""
    saved_path_obj = sys.path
    saved_path = list(sys.path)
    saved_modules = set(sys.modules)
    yield
    added_entries = set(sys.path) - set(saved_path)
    sys.path = saved_path_obj
    sys.path[:] = saved_path
    for entry in added_entries:
        sys.path_importer_cache.pop(entry, None)
    for name in set(sys.modules) - saved_modules:
        if not _keep_added_module(name):
            del sys.modules[name]


@pytest.fixture(autouse=True)
def _reset_caches():
    """Every process-global (module cache, outfile cache, counters, the log
    tee) starts clean for each test; a module left over from an earlier test
    would otherwise appear in a later ``--stdout`` dump, and a Manager's
    ``--log`` default would leave stray log files."""
    from genesispy import cache

    cache.clear_all()
    cache.RUN_ACTIVE = False
    yield
    cache.clear_all()
    cache.RUN_ACTIVE = False


@pytest.fixture(autouse=True)
def _reset_cli_deprecation_warnings():
    """Clear the one-time-per-flag deprecation guard before each test so
    deprecation warnings in tests don't leak across tests in the same
    process."""
    from genesispy.cli import _reset_deprecation_warnings

    _reset_deprecation_warnings()
    yield
    _reset_deprecation_warnings()

