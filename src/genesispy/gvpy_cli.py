"""gvpy-compatible CLI built on the genesispy template engine.

A thin driver that lets users run a gvpy/gvp-style flat preprocessor
workflow on top of the genesispy parser and runtime: ``//;``-prefixed
Python lines, backtick interpolation, ``include()``/``pinclude()``,
``--parameter`` flat parameters, output to stdout.

Differences from the standalone ``gvpy.py`` in ../gvpy:

* No PRELUDE: bare-name helpers (``parameter``, ``emit``, ``generate``,
  ``instantiate``, ``synonym``, ``mname``, ...) come from genesispy's
  emitter/runtime aliases.
* ``generate(...)`` is the real genesispy ``unique_inst`` (richer than
  gvpy's record-only stub). Pass ``--gvpy-strict`` for the legacy
  record-only behaviour.
* ``parameter('NAME', default)`` consults the same ``--parameter`` flat
  dict as gvpy, via ``ConfigHandler.configure``. ``--defparam`` is kept
  as a hidden alias for backward compatibility.
* ``pinclude(path)`` execs raw Python in the current namespace.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Iterable

from genesispy import __version__, cache, user_config
from genesispy import reporting
from genesispy.cli_common import (
    PARAM_FOOTER_NOTE,
    _add_deprecated_alias,
    _comment_arg,
    _DeprecatedNoopAction,
    _output_comment_arg,
)
from genesispy.config_handler import ConfigHandler
from genesispy.manager import absolute_path, find_file, resolve_cfg_path
from genesispy.output_writer import _write_if_changed
from genesispy.run_config import fill_missing
from genesispy.reporting import ConfigError, GenesisPyError, ParameterError
from genesispy.extensions import (
    DEFAULT_EXTENSION_MAP, ExtensionRegistry, match_suffix, parse_extension_spec,
)
from genesispy.template import emitter
from genesispy.template.aliases import MODULE_GLOBALS_SOURCE, alias_prelude_source
from genesispy.template.parser import parse_vpy
from genesispy.unique_module import UniqueModule


def pp(num, fmt: str = "%02d") -> str:
    """Printf-style integer formatter (gvpy-only ergonomic helper).

    Bound as a bare name in every gvpy-generated ``execute()`` and in
    ``pinclude()`` namespaces so gvpy templates can write
    ``stage_`pp(i)``` for zero-padded indices. Not available to the
    full genesispy elaboration path.
    """
    return fmt % num


# --------------------------------------------------------------------------
# Lightweight Manager: enough surface for ConfigHandler + resolve_module_class.
# --------------------------------------------------------------------------
class _GvpyManager:
    """Single-file driver Manager: no parse/emit pipeline, no output dirs."""

    def __init__(
        self,
        args: argparse.Namespace,
        incdirs: list[str],
        libdirs: list[str] | None = None,
    ) -> None:
        # Patch attrs consumed by ConfigHandler/UniqueModule/output_writer
        # that gvpy's narrower argparse doesn't define.
        fill_missing(args)
        # gvpy's -p is flat by design, so a bare NAME=VALUE is always accepted.
        args.params_global = True
        self.args = args
        self.top: str | None = args.mname
        self.debug = 0
        self.src_path: list[str] = list(incdirs)
        self.inc_path: list[str] = list(incdirs)
        # Mirrors Manager.py_paths: the --py-path dirs pyinclude searches first.
        self.py_paths: list[str] = list(libdirs or [])
        self.cfg_path: list[str] = []
        self.output_dir = ""
        self.raw_dir = ""
        self.synth_dir = ""
        self.verif_dir = ""
        self.extensions = ExtensionRegistry.from_specs(args.extensions)
        self.extension_map = self.extensions.map
        self.syntax = "j2" if args.j2 else "genesis"
        self.source_comment = args.source_comment
        oc = args.output_comment
        self.output_comment = oc if oc is not None else self.source_comment
        self.param_footer = bool(args.param_footer)
        self.no_module_cache = False
        self.out_type = "both"
        self.gen_raw = False
        self.depend_file: str | None = None
        self.touched_dirs: list[str] = []
        self.cfg_handler = ConfigHandler(self)
        # Module name -> class, for templates built from disk and for
        # synonyms; the same registry Manager keeps, so a synonym registered
        # in one body resolves in a later string-named generate().
        self._loaded_classes: dict[str, type] = {}

    def _record_dir(self, d: str) -> None:
        if d and d not in self.touched_dirs:
            self.touched_dirs.append(d)

    def _resolve_cfg_path(self, name: str) -> str:
        return resolve_cfg_path(name, self.cfg_path, self._record_dir)

    def find_file(self, name: str, paths: list[str] | None = None) -> str:
        """Same search as Manager.find_file over inc_path + ".": gvpy has no
        source path. Raises ParseError on a miss."""
        if paths is None:
            paths = [*self.inc_path, "."]
        return find_file(name, paths, self._record_dir)

    def _template_for(self, name: str) -> str | None:
        """The template file ``name`` would resolve to, or None."""
        for ext in list(self.extension_map.keys()) + [".gvpy"]:
            try:
                return self.find_file(name + ext)
            except GenesisPyError:
                continue
        return None

    def resolve_module_class(self, name: str) -> type:
        """Locate a sibling template by name and produce a UniqueModule class.

        Mirrors :meth:`Manager.resolve_module_class` minus the on-disk .py
        emission: we parse and exec the body directly into a class body.
        Searches every input extension registered in
        :attr:`self.extension_map`, plus ``.gvpy`` as a gvpy-only fallback.
        Raises GenesisPyError on a miss.
        """
        cls = self._loaded_classes.get(name)
        if cls is not None:
            return cls
        path = self._template_for(name)
        if path is None:
            candidates = list(self.extension_map.keys()) + [".gvpy"]
            raise GenesisPyError(
                f"Cannot resolve module {name!r}: no {name}{{{','.join(candidates)}}} found"
            )
        cls = _build_class_from_vpy(
            name, path, self.extension_map,
            syntax=self.syntax, comment=self.source_comment,
        )
        self._loaded_classes[name] = cls
        return cls

    def synonym_class(self, src_name: str, target_name: str) -> type:
        """Register ``target_name`` as a dynamic subclass of ``src_name``
        (same contract as Manager.synonym_class): idempotent for the same
        pair, GenesisPyError when the target is bound to a different class
        or names an existing template."""
        src_cls = self.resolve_module_class(src_name)
        existing = self._loaded_classes.get(target_name)
        if existing is not None:
            if existing is src_cls or issubclass(existing, src_cls):
                return existing
            raise GenesisPyError(
                f"synonym_class: cannot alias {target_name!r} to {src_name!r}; "
                f"{target_name!r} already registered to a different class."
            )
        shadowed = self._template_for(target_name)
        if shadowed is not None:
            raise GenesisPyError(
                f"synonym_class: cannot alias {target_name!r} to {src_name!r}; "
                f"a module template named {target_name!r} already exists: {shadowed}"
            )
        new_cls = type(target_name, (src_cls,), {"_synonym_for": src_name})
        self._loaded_classes[target_name] = new_cls
        return new_cls


# --------------------------------------------------------------------------
# Class factory: turn a .vpy into a UniqueModule subclass via parser.
# --------------------------------------------------------------------------
def _build_class_from_vpy(
    name: str,
    path: str,
    extension_map: dict[str, str] | None = None,
    *,
    syntax: str = "genesis",
    comment: str = "//",
) -> type:
    if not name.isidentifier():
        raise ValueError(
            f"_build_class_from_vpy: {name!r} is not a valid Python identifier"
        )
    known = [*(DEFAULT_EXTENSION_MAP if extension_map is None else extension_map), ".gvpy"]
    ext = (match_suffix(path, known) or os.path.splitext(path)[1]).lower()
    # ``.gvpy`` is gvpy's canonical input alias and is never present in
    # ``extension_map`` (the user configures ``.vpy``); resolve it to
    # whatever ``.vpy`` maps to so a ``--extension .vpy=.sv`` run emits
    # consistent suffixes and comments across mixed ``.vpy`` / ``.gvpy`` inputs.
    lookup_ext = ".vpy" if ext == ".gvpy" else ext
    # Allowed input extensions: keys of the configured map, plus the gvpy
    # ``.gvpy`` alias so resolve_module_class fallbacks still parse.
    if extension_map is None:
        allowed = None
        out_suffix = ".v"
    else:
        allowed = frozenset(list(extension_map.keys()) + [".gvpy"])
        out_suffix = extension_map.get(lookup_ext, ".v")
    body = parse_vpy(path, allowed, syntax=syntax, comment=comment)
    indented = emitter._indent_body(body)
    src = (
        "from genesispy.template.runtime import UniqueModule, UserMixin, StrCallable\n"
        "from genesispy.gvpy_cli import pp\n"
        "from genesispy import user_config as _gpy_user_config\n"
        + MODULE_GLOBALS_SOURCE
        + f"class {name}(UniqueModule, UserMixin):\n"
        f"    _OUTPUT_SUFFIX = {out_suffix!r}\n"
        f"    _INPUT_EXT = {lookup_ext!r}\n"
        "    def execute(self):\n"
        "        super().execute()\n"
        + alias_prelude_source(indent="        ")
    )
    src += indented
    if not src.endswith("\n"):
        src += "\n"
    # The final flush gives child modules a complete cache entry; the top
    # module's stdout comes from _outfile_handle and is unaffected.
    src += emitter._FOOTER
    ns: dict[str, Any] = {"__name__": f"_gvpy_{name}"}
    # Line map keyed by `path` so remap_traceback rewrites synthetic frames.
    from genesispy.template import runtime as _rt
    _rt.register_line_map(path, _rt.build_line_map(src))
    exec(compile(src, path, "exec"), ns)
    return ns[name]


# --------------------------------------------------------------------------
# gvpy-strict overrides: record-only generate/instantiate/synonym.
# --------------------------------------------------------------------------
def _strict_overrides(inst_for_cfg: UniqueModule, emit_fn) -> dict[str, Any]:
    """Return record-only generate/instantiate/synonym + kwargs-tolerant parameter.

    ``inst_for_cfg`` supplies the ConfigHandler for parameter lookups.
    """
    class _Inst(dict):
        def __getattr__(self, k):
            try:
                return self[k]
            except KeyError as e:
                raise AttributeError(k) from e

    registry: dict[str, dict[str, Any]] = {}

    def generate(tname, iname, **kwargs):
        registry.setdefault(tname, {})
        inst = _Inst(tname=tname, iname=iname, params=dict(kwargs))
        registry[tname][iname] = inst
        return inst

    def instantiate(inst):
        parts = [f"{inst['tname']} /*PARAMS:"]
        parts.extend(f"{k}=>{v}" for k, v in inst["params"].items())
        parts.append(f"*/ {inst['iname']}")
        emit_fn(" ".join(parts))

    def synonym(*_a, **_kw):
        return None

    def parameter(name=None, val=None, **kw):
        """Accept gvpy ``parameter(name=, val=)`` and genesispy ``parameter(name, default)``."""
        n = kw.get("name", name)
        v = kw.get("val", val)
        cfg = inst_for_cfg._manager.cfg_handler
        if cfg is None or n is None:
            return v
        # Honour scoped overrides; distinguish explicit None from "not configured".
        path = inst_for_cfg._instance_path_segments()
        value, prio = cfg.get_configuration_with_priority(n, instance_path=path)
        return v if prio is None else value

    return {
        "generate": generate,
        "generate_base": generate,
        "instantiate": instantiate,
        "synonym": synonym,
        "parameter": parameter,
    }


# --------------------------------------------------------------------------
# Top-level driver
# --------------------------------------------------------------------------
def _flatten_csv(values: Iterable[str]) -> list[str]:
    out: list[str] = []
    for v in values:
        out.extend(s for s in v.split(",") if s)
    return out


def main(argv: list[str] | None = None) -> int:
    reporting.fix_console()
    # Fixed rather than derived from sys.argv[0]: the bin/gvpy launcher runs
    # `python -m genesispy.gvpy_cli`, which would otherwise name the program
    # "gvpy_cli.py" in --help and in every deprecation/error message.
    PROG = "gvpy"
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="gvpy-compatible preprocessor on top of genesispy.",
        add_help=False,
    )
    parser.add_argument("-h", "--help", action="help")
    parser.add_argument(
        "-v", "--version",
        action="version",
        version=f"gvpy {__version__}",
    )
    parser.add_argument(
        "--mname",
        default=None,
        help="Top module name (default: input filename stem).",
    )
    parser.add_argument(
        "--py-path",
        dest="py_path",
        action="append",
        default=[],
        help="Comma-separated dirs to add to sys.path (may be repeated).",
    )
    _add_deprecated_alias(
        parser, "--libdirs", "--py-path", dest="py_path",
        kind="append", prog=PROG,
    )
    parser.add_argument(
        "--inc-path",
        dest="inc_path",
        action="append",
        default=[],
        help="Comma-separated dirs for include()/pinclude() search.",
    )
    _add_deprecated_alias(
        parser, "--incdirs", "--inc-path", dest="inc_path",
        kind="append", prog=PROG,
    )
    parser.add_argument(
        "-p",
        "--parameter",
        action="append",
        dest="parameter",
        default=[],
        metavar="NAME=VALUE",
        help="Set a flat parameter (consulted by parameter()).",
    )
    parser.add_argument(
        "--defaults",
        action="append",
        default=[],
        metavar="FILE",
        help="Per-module parameter defaults (.py BLOCK_PARAMS or .json); may be repeated.",
    )
    _add_deprecated_alias(
        parser, "--defparam", "-p/--parameter", dest="parameter",
        kind="append", prog=PROG, metavar="NAME=VALUE",
    )
    parser.add_argument(
        "--source-comment",
        dest="source_comment",
        default="//",
        type=_comment_arg,
        help='Line-comment prefix of the source/target language (default "//").',
    )
    _add_deprecated_alias(
        parser, "--comment", "--source-comment", dest="source_comment",
        kind="store", arg_type=_comment_arg, prog=PROG,
    )
    parser.add_argument(
        "--output-comment",
        dest="output_comment",
        default=None,
        type=_output_comment_arg,
        metavar="PREFIX | OPEN,CLOSE",
        help=(
            "Comment style for emitted output comments (banner and parameter "
            "footer): line prefix or 'OPEN,CLOSE' block. Defaults to "
            "--source-comment."
        ),
    )
    parser.add_argument(
        "--no-param-footer",
        dest="param_footer",
        action="store_false",
        default=True,
        help=(
            "Do not append the comment block after the generated module that "
            "lists every resolved parameter with its value and source."
        ),
    )
    parser.add_argument(
        "--param-footer",
        action=_DeprecatedNoopAction,
        note=PARAM_FOOTER_NOTE,
        prog=PROG,
    )
    parser.add_argument(
        "--extension",
        dest="extensions",
        action="append",
        default=[],
        type=parse_extension_spec,
        metavar="EXT_IN=EXT_OUT[:nolist][:comment=PREFIX]",
        help=(
            "Pair an input template extension with its emitted-Verilog "
            "extension (may be repeated). Defaults: .vpy=.v, .svpy=.sv. "
            "Suffix ':nolist' is accepted and has no effect, since gvpy "
            "writes no file list. ':comment=PREFIX' sets its line-comment prefix."
        ),
    )
    parser.add_argument(
        "-j2", "--j2",
        action="store_true",
        default=False,
        help=(
            "Parse templates with the j2 (Jinja2-like) flavour. Shares "
            "delimiters with stock Jinja2 -- '{%% stmt %%}' replaces "
            "'//; stmt', '{{ expr }}' replaces backticks, '{# comment #}' "
            "is a stripped comment -- but with expanded semantics: the "
            "embedded language is full Python (no filter pipes, no "
            "'is'-tests, no macro/block/extends). Stock Jinja2 sources "
            "do not parse here as-is; see 'genesispy-jinja2j2' to port "
            "them."
        ),
    )
    parser.add_argument(
        "--gvpy-strict",
        dest="gvpy_strict",
        action="store_true",
        help=(
            "Use gvpy's record-only generate/instantiate/synonym instead of "
            "genesispy's elaboration-based versions."
        ),
    )
    parser.add_argument("files", nargs="*")
    args = parser.parse_args(argv)

    libdirs = _flatten_csv(args.py_path) or ["./"]
    incdirs = _flatten_csv(args.inc_path) or ["./"]
    for d in libdirs:
        if d not in sys.path:
            sys.path.insert(0, d)

    # ConfigHandler validates --parameter specs and loads --defaults, raising
    # ParameterError / ConfigError; catch and re-emit with the gvpy prefix.
    cache.clear_all()
    with cache.run_active():
        try:
            mgr = _GvpyManager(args, incdirs, libdirs)
        except (ParameterError, ConfigError) as exc:
            reporting.error(f"{PROG}: {exc}", fatal=False)
            return 2
        except (GenesisPyError, ValueError) as exc:
            # ValueError: the extension registry's conflict, reported as genesispy reports it.
            reporting.error(f"{PROG}: {exc}", fatal=False)
            return 1
        # ConfigHandler.__init__ has already ingested args.parameter into
        # _cmdln_db / _cmdln_scoped_db; no further seeding required.

        if not args.files:
            reporting.error(f"{PROG}: no input files", fatal=False)
            return 2

        from genesispy.template.runtime import remap_traceback

        rc = 0
        for fname in args.files:
            try:
                _process(fname, mgr, args)
            except GenesisPyError as exc:
                reporting.error(
                    f"{PROG}: error processing {fname}: {exc}", fatal=False
                )
                rc = 1
            except Exception as exc:  # noqa: BLE001 -- report and remap any user-code failure
                reporting.error(
                    f"{PROG}: error processing {fname}: {exc}", fatal=False
                )
                sys.stderr.write(remap_traceback(exc))
                rc = 1
        return rc


def _process(
    fname: str, mgr: _GvpyManager, args: argparse.Namespace
) -> None:
    # A path that exists as given wins over a same-named file on the include path.
    path = absolute_path(fname) if os.path.exists(fname) else mgr.find_file(fname)
    name = args.mname or emitter.module_name_from_path(
        path, match_suffix(path, [*mgr.extension_map, ".gvpy"])
    )

    cls = _build_class_from_vpy(
        name, path, mgr.extension_map,
        syntax=mgr.syntax, comment=mgr.source_comment,
    )
    inst = cls(mgr)

    # Allow strict-mode overrides of generate/instantiate/synonym by
    # patching the bound methods on the instance before execute() binds
    # them as locals at the top of the generated body.
    if args.gvpy_strict:
        overrides = _strict_overrides(inst, inst.emit)
        for k, v in overrides.items():
            setattr(inst, k, v)
        inst.ununique_inst = overrides["generate"]  # type: ignore[assignment]

    # gvpy templates have always reached these as self.pinclude(...); the bare
    # names come from the alias prelude. Same namespace either way -- the class
    # body's globals are what globals() returns inside execute().
    ns = cls.execute.__globals__
    inst.pyinclude = user_config._make_pyinclude(ns)  # type: ignore[attr-defined]
    inst.pinclude = user_config._make_pinclude(ns)  # type: ignore[attr-defined]

    cache.ELABORATING = True
    try:
        with user_config.context(mgr, inst):
            inst.execute()
        inst._lock_params()
    finally:
        cache.ELABORATING = False

    _write_side_files(inst)
    out = inst._outfile_handle.getvalue() if inst._outfile_handle else ""
    sys.stdout.write(out)


def _write_side_files(top: UniqueModule) -> None:
    """Write the tree's side files to the current directory, once per name."""
    written: set = set()
    for inst, _ in top.get_prod_list_insts(None):
        for name in inst._side_files:
            if name in cache.SIDE_FILES and name not in written:
                written.add(name)
                _write_if_changed(name, cache.OUTFILE_CONTENT_CACHE[name])


if __name__ == "__main__":
    sys.exit(main())
