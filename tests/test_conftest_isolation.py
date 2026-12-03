"""A sys.path entry or module added by one test is gone before the next test runs, except a
library module, which stays loaded.

The tests run in pairs in file order: the first leaves state behind, the second checks it.
"""

from __future__ import annotations

import sys
import types

_PROBE_DIR = "/nonexistent/genesispy-leak-probe"
_PROBE_MODULE = "leak_probe"


def test_leaves_a_path_entry_and_a_module():
    sys.path.insert(0, _PROBE_DIR)
    probe = types.ModuleType(_PROBE_MODULE)
    probe.__file__ = f"{_PROBE_DIR}/{_PROBE_MODULE}.py"
    sys.modules[_PROBE_MODULE] = probe


def test_next_test_sees_neither():
    assert _PROBE_DIR not in sys.path
    assert _PROBE_MODULE not in sys.modules


def test_first_import_of_a_stdlib_module():
    assert "colorsys" not in sys.modules
    import colorsys  # noqa: F401


def test_stdlib_module_stays_loaded():
    assert "colorsys" in sys.modules
