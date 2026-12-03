"""In-process API: expand a template and return its text."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
from argparse import ArgumentTypeError
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import fields
from importlib.machinery import EXTENSION_SUFFIXES
from pathlib import Path
from typing import Any, Iterator

from genesispy import cache, reporting
from genesispy.cli_common import _comment_arg, _output_comment_arg
from genesispy.extensions import ExtensionSpec, match_suffix, name_suffix
from genesispy.manager import Manager, absolute_path
from genesispy.reporting import GenesisPyError, ParseError, UnusedError
from genesispy.run_config import (
    OUTPUT_ONLY, WIDEN_FORMS, RunConfig, check_module_name, normalise,
)
from genesispy.template import emitter, runtime

_LOCK = threading.Lock()
_FIELDS = {f.name: f for f in fields(RunConfig)}


# The type label of every setting expand() accepts, in RunConfig field order.
SETTING_TYPES: dict[str, str] = {
    "parameter": "list of str",
    "params_global": "bool",
    "defaults": "list of path",
    "defaults_entry": "str",
    "strict_unused": "kinds",
    "ignore_unused": "kinds",
    "verilog_default_widen_form": "str",
    "json_cfg": "path",
    "cfg": "list of path",
    "cfg_path": "list of path",
    "src_path": "list of path",
    "inc_path": "list of path",
    "py_path": "list of path",
    "py_import": "list of str",
    "raw_dir": "path",
    "no_module_cache": "bool",
    "extensions": "list of spec",
    "source_comment": "str",
    "output_comment": "comment",
    "param_footer": "bool",
    "j2": "bool",
    "unq_style": "str",
    "debug": "int",
    "parameter_values": "mapping",
}
_CONVERTERS = {"source_comment": _comment_arg, "output_comment": _output_comment_arg}
# The settings whose option takes argparse choices that nothing after the parser checks.
_CHOICES = {"verilog_default_widen_form": WIDEN_FORMS}


def _type_of(value: Any) -> str:
    """The name of ``value``'s type with its article, as in "an int"."""
    name = type(value).__name__
    return f"an {name}" if name[0].lower() in "aeiou" else f"a {name}"


def _require(key: str, value: Any, types: Any, what: str) -> None:
    # bool is a subclass of int, and an int setting must not take one.
    if not isinstance(value, types) or (types is int and isinstance(value, bool)):
        raise TypeError(f"{key} takes {what}, not {_type_of(value)}")


def _scalar(types: Any, what: str) -> Any:
    def check(key: str, value: Any) -> Any:
        _require(key, value, types, what)
        return os.fspath(value) if isinstance(value, os.PathLike) else value
    return check


def _list_of(kinds: Any, types: Any, what: str, *, paths: bool = False) -> Any:
    def check(key: str, value: Any) -> Any:
        _require(key, value, kinds, "a list")
        for entry in value:
            if not isinstance(entry, types):
                raise TypeError(f"{key}: entry {entry!r} is not a {what}")
        if paths:
            return [os.fspath(entry) for entry in value]
        return value
    return check


def _comment(key: str, value: Any) -> Any:
    if isinstance(value, tuple) and len(value) == 2 and all(isinstance(v, str) for v in value):
        if not all(half.strip() for half in value):
            raise GenesisPyError(f"{key} {value!r}: both OPEN and CLOSE must be "
                                 "non-empty")
        return value
    _require(key, value, str, "a str or an (open, close) tuple of str")
    return value


def _mapping(key: str, value: Any) -> dict:
    _require(key, value, Mapping, "a mapping")
    for name in value:
        if not isinstance(name, str):
            raise TypeError(f"{key}: key {name!r} is not a str")
        if "=" in name:
            raise TypeError(f"{key}: key {name!r} contains '='. "
                            "Give the value in the mapping, not in the key")
    return dict(value)


_CHECKS = {
    "bool": _scalar(bool, "a bool"),
    "int": _scalar(int, "an int"),
    "str": _scalar(str, "a str"),
    "path": _scalar((str, os.PathLike), "a str or os.PathLike"),
    "list of str": _list_of((list, tuple), str, "str"),
    "list of path": _list_of((list, tuple), (str, os.PathLike), "str or os.PathLike",
                             paths=True),
    "kinds": _list_of((list, tuple, set, frozenset), str, "str"),
    "list of spec": _list_of((list, tuple), (str, ExtensionSpec), "str or an ExtensionSpec"),
    "comment": _comment,
    "mapping": _mapping,
}


def _config(settings: dict[str, Any], *, reject: frozenset[str]) -> RunConfig:
    """Build a RunConfig from keyword settings. None means not given.

    Raises TypeError for a bad name or type, GenesisPyError for a bad comment, choice or
    py_import value.
    """
    cfg = RunConfig()
    for key, value in settings.items():
        if key not in _FIELDS:
            raise TypeError(f"unknown setting {key!r}")
        if key in reject:
            raise TypeError(f"setting {key!r} is not supported by expand()")
        if value is None:
            continue
        value = _CHECKS[SETTING_TYPES[key]](key, value)
        if key in _CONVERTERS and isinstance(value, str):
            try:
                value = _CONVERTERS[key](value)
            except ArgumentTypeError as exc:
                # The converter's message names the command's option.
                text = str(exc).removeprefix(f"--{key.replace('_', '-')} ")
                raise GenesisPyError(f"{key} {text}") from exc
        if key in _CHOICES and value not in _CHOICES[key]:
            legal = ", ".join(repr(c) for c in _CHOICES[key])
            raise GenesisPyError(f"{key}: {value!r} is not one of {legal}")
        if key == "py_import":
            # The command lets importlib reject a blank name, with a traceback.
            for entry in value:
                if not entry.strip():
                    raise GenesisPyError(f"{key}: entry {entry!r} is empty")
        setattr(cfg, key, value)
    return cfg


def _found_in(module: Any, dirs: set[Path]) -> bool:
    """True when a top-level module or package lies directly in one of ``dirs`` (real paths)."""
    if hasattr(module, "__path__"):
        homes = [os.path.dirname(p) for p in module.__path__]
    else:
        file = getattr(module, "__file__", None)
        homes = [os.path.dirname(file)] if file else []
    return any(Path(os.path.realpath(h)) in dirs for h in homes)


def _is_extension(module: Any) -> bool:
    file = getattr(module, "__file__", None) or ""
    return file.endswith(tuple(EXTENSION_SUFFIXES))


def _remove_new_modules(saved_modules: set[str], own_dirs: list[str]) -> None:
    """Remove the modules imported since the session started from the call's own directories."""
    dirs = {Path(os.path.realpath(d)) for d in own_dirs if d}
    by_top: dict[str, list[str]] = {}
    for name in set(sys.modules) - saved_modules:
        by_top.setdefault(name.partition(".")[0], []).append(name)
    for top, names in by_top.items():
        # genesispy's own modules are never a call's helpers, wherever they were found.
        if top == "genesispy" or not _found_in(sys.modules.get(top), dirs):
            continue
        # Python cannot load an extension module twice in one process.
        if any(_is_extension(sys.modules.get(n)) for n in names):
            continue
        for name in names:
            sys.modules.pop(name, None)


@contextmanager
def _session(cfg: RunConfig) -> Iterator[Manager]:
    """Run one call with the process globals reset, and restore them after.

    Raises GenesisPyError when another call or a command run is active. Template errors leave
    with a note holding the traceback in template terms. A relative sys.path entry is resolved
    at the end of the call, which misses a template that changes the working directory after its
    import.
    """
    if not _LOCK.acquire(blocking=False):
        raise GenesisPyError("genesispy: an API call is already running in this process")
    try:
        if cache.RUN_ACTIVE or cache.ELABORATING:
            raise GenesisPyError("genesispy: a command run is active in this process")
        # A relative entry in sys.path is cached per string and would keep the first call's
        # directory after a chdir.
        cfg.py_path = [os.path.abspath(d) if d else d for d in cfg.py_path]
        saved_path = list(sys.path)
        own_dirs = [d for d in cfg.py_path if d not in saved_path] + [cfg.raw_dir]
        saved_modules = set(sys.modules)
        saved_bytecode = sys.dont_write_bytecode
        try:
            # A .pyc is checked on source size and whole-second mtime, which can miss an edit.
            sys.dont_write_bytecode = True
            cache.clear_all()
            try:
                normalise(cfg)
            except ValueError as exc:
                raise GenesisPyError(str(exc)) from exc
            try:
                yield Manager(cfg)
            except GenesisPyError as exc:
                if isinstance(exc, UnusedError):
                    for level, msg in exc.items:
                        if level == "warning":
                            reporting.warning(msg)
                raise
            except SyntaxError as exc:
                lines = runtime.LINE_MAP.get(exc.filename, {})
                if exc.lineno in lines:
                    src, line = lines[exc.lineno]
                    raise ParseError(exc.msg, location=f"{src}:{line}") from exc
                exc.add_note(runtime.remap_traceback(exc))
                raise
            except Exception as exc:
                exc.add_note(runtime.remap_traceback(exc))
                raise
        finally:
            try:
                cache.clear_all()
            finally:
                # A relative entry names another directory after each chdir, so it is the
                # call's own even when the caller already held it.
                added = [d for d in sys.path if isinstance(d, str)
                         and (d not in saved_path or not os.path.isabs(d))]
                own_dirs += [os.path.abspath(d) for d in added]
                # The finder cached under a relative entry holds the absolute directory it was
                # created in.
                for d in added:
                    if not os.path.isabs(d):
                        sys.path_importer_cache.pop(d, None)
                try:
                    sys.path[:] = saved_path
                finally:
                    try:
                        _remove_new_modules(saved_modules, own_dirs)
                    finally:
                        sys.dont_write_bytecode = saved_bytecode
    finally:
        _LOCK.release()


def expand(path: str | os.PathLike, name: str | None = None, **settings: Any) -> str:
    """Expand one template in-process and return the text of its top module.

    Settings are the RunConfig fields except the output-only ones and
    input, top and top_name. Writes no file in the working directory.
    """
    cfg = _config(settings, reject=OUTPUT_ONLY | {"input", "top", "top_name"})
    if isinstance(path, os.PathLike):
        path = os.fspath(path)
    _require("path", path, str, "a str or os.PathLike")
    if name is not None:
        if not isinstance(name, str):
            raise TypeError(f"name takes a str, not {_type_of(name)}")
        try:
            check_module_name("name", name)
        except ValueError as exc:
            raise GenesisPyError(str(exc)) from exc
    # A path that exists as given wins over a same-named file on the search path.
    cfg.input = [absolute_path(path) if os.path.exists(path) else path]
    cfg.top_name = name
    cfg.log = None
    if settings.get("params_global") is None:
        cfg.params_global = True
    # The command reads an empty --raw-dir as genesis_raw in the working directory.
    if cfg.raw_dir == "":
        raise GenesisPyError("raw_dir: empty path")
    raw = None
    if cfg.raw_dir is None:
        raw = tempfile.TemporaryDirectory(prefix="genesispy_")
        cfg.raw_dir = raw.name
    try:
        with _session(cfg) as mgr:
            if match_suffix(path, mgr.extension_map) is None:
                ext = os.path.splitext(path)[1].lower()
                if ext:
                    out = ext[:-2] if ext.endswith("py") and len(ext) > 3 else ext
                    mgr.extensions.register(ext, out, listed=False)
            mgr.top = emitter.module_name_from_path(path, name_suffix(path, mgr.extension_map))
            mgr.top_name = name or mgr.top
            mgr.parse_files()
            mgr.elaborate()
            return mgr._top_inst.get_output_text()
    finally:
        if raw is not None:
            raw.cleanup()
