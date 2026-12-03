"""Manager engine controller.

The integration layer wires up:

* :meth:`parse_files` -- parse each .vpy/.svpy input, emit a generated
  Python module file, and stash the (module name -> .py path) mapping.
* :meth:`load_top_module` -- import the generated module for ``self.top``.
* :meth:`gen_verilog` -- instantiate the top, run elaboration, populating
  ``cache.OUTFILE_CONTENT_CACHE`` with the produced Verilog text.
* :meth:`execute` -- end-to-end orchestration (clean / parse / elaborate /
  flush), with friendly :class:`GenesisPyError` reporting.
"""

from __future__ import annotations

import atexit
import importlib
import os
import shutil
import sys
import tempfile
import traceback
import types
from typing import Callable, Dict, List, Optional, Type

from . import cache, reporting
from .reporting import GenesisPyError, ParseError, error
from .extensions import ExtensionRegistry, match_suffix, name_suffix
from .run_config import RunConfig
from .template import emitter


def _resolve_output_comment(args: RunConfig):
    """Return the resolved ``output_comment`` value from *args*.

    When ``--output-comment`` is absent (``None``), inherit ``source_comment``.
    """
    oc = args.output_comment
    return oc if oc is not None else args.source_comment


def absolute_path(path: str) -> str:
    """``os.path.abspath(path)``, unless a ``..`` in ``path`` follows a symlink: then ``path``
    joined to the working directory with only its ``.`` and empty components dropped, since
    collapsing ``..`` lexically names another file."""
    full = path if os.path.isabs(path) else os.path.join(os.getcwd(), path)
    parts = [p for p in full.split(os.sep) if p not in ("", ".")]
    cur = os.sep
    linked = False
    for part in parts:
        if part == "..":
            if linked:
                return os.sep + os.sep.join(parts)
            cur = os.path.dirname(cur)
        else:
            cur = os.path.join(cur, part)
            linked = linked or os.path.islink(cur)
    return os.path.abspath(path)


def find_file(
    name: str, paths: List[str], record: Optional[Callable[[str], None]] = None
) -> str:
    """Return the absolute path of ``name`` (:func:`absolute_path`): as-is when absolute,
    otherwise the first hit under ``paths``. ``record`` is called with each hit's
    directory (``Manager.touched_dirs``). Raises ParseError on a miss,
    naming the search paths."""
    if os.path.isabs(name):
        if os.path.exists(name):
            return name
        raise ParseError(f"find_file: file not found: {name}")
    for d in paths:
        candidate = os.path.join(d, name)
        if os.path.exists(candidate):
            resolved = absolute_path(candidate)
            if record is not None:
                record(os.path.dirname(resolved))
            return resolved
    raise ParseError(
        f"find_file: file '{name}' not found in search paths: {list(paths)}"
    )


def resolve_cfg_path(
    name: str, cfg_path: List[str], record: Optional[Callable[[str], None]] = None
) -> str:
    """Absolute or existing relative ``name`` as an absolute path (:func:`absolute_path`),
    else the first hit under ``cfg_path``, else ``name`` unchanged (the reader raises)."""
    if os.path.isabs(name) or os.path.exists(name):
        resolved = absolute_path(name)
        if record is not None:
            record(os.path.dirname(resolved))
        return resolved
    for d in cfg_path:
        candidate = os.path.join(d, name)
        if os.path.exists(candidate):
            resolved = absolute_path(candidate)
            if record is not None:
                record(os.path.dirname(resolved))
            return resolved
    return name


class Manager:
    """Top-level engine controller.

    See ``doc/interfaces.md`` for the authoritative attribute list.
    """

    def __init__(self, args: RunConfig) -> None:
        # ``args`` is a RunConfig: every field exists, so read them directly.
        self.args = args
        self.top = args.top
        # --top-name: the name the top is emitted under; the template's otherwise.
        self.top_name = args.top_name or args.top
        # synth_top default = None (Perl SynthTop=undef): without --synth-top,
        # every emitted file is tagged 'verif'.  Mirrors Manager.pm:89.
        self.synth_top = args.synth_top
        self.debug = int(args.debug)
        cache.WIDEN_FORM = args.verilog_default_widen_form
        self.src_path = list(args.src_path)
        self.inc_path = list(args.inc_path)
        self.cfg_path = list(args.cfg_path)

        out_dir_arg = args.out_dir
        synth_dir_arg = args.synth_dir
        verif_dir_arg = args.verif_dir
        self.output_dir = out_dir_arg or "genesis_synth"
        self.synth_dir = synth_dir_arg or out_dir_arg or "genesis_synth"
        self.verif_dir = verif_dir_arg or out_dir_arg or "genesis_verif"
        # from_specs raises ValueError on conflicts among args.extensions;
        # surface as GenesisPyError so the CLI prints a clean message.
        try:
            self.extensions = ExtensionRegistry.from_specs(args.extensions)
        except ValueError as exc:
            raise GenesisPyError(str(exc)) from exc
        self.extension_map = self.extensions.map

        self.input_files = list(args.input)
        # Resolved input-template paths, recorded by parse_files; consumed
        # (with cache.INCLUDED_FILES) by output_writer.write_file_lists as
        # the .depend prerequisite list.
        self.parsed_source_files: List[str] = []
        # Sanitised module stem -> source path that produced it. Two sources
        # mapping to one stem would silently overwrite each other's .py.
        self._stem_owner: Dict[str, str] = {}
        self.json_cfg = args.json_cfg
        self.json_out = args.json_out
        self.cfg_files = list(args.cfg)
        self.out_type = args.out_type
        # ``--product FILE.ext`` produces three files (master + .synth/.verif
        # side-files), mirroring Genesis2. ``--vf-out FILE`` writes a single
        # named product file with no side-files and auto-appends ``.vf``.
        # Either flag suppresses the default ``<top>.vlist`` emission.
        # The two are mutually exclusive.
        if args.product is not None and args.vf_out is not None:
            raise GenesisPyError(
                "--product and --vf-out are mutually exclusive."
            )
        if args.vf_out is not None:
            vf = args.vf_out
            if not vf.endswith(".vf"):
                vf = vf + ".vf"
            self.product_file = vf
            self.product_single = True
        else:
            self.product_file = args.product
            self.product_single = False
        self.depend_file = args.depend
        self.path_file = args.path
        self.log_file = args.log
        self.parse_only = args.parse_only
        self.gen_only = args.gen_only
        self.no_module_cache = args.no_module_cache
        self.gen_raw = args.gen_raw
        self.use_tmp = args.use_tmp
        self.keep_tmp = args.keep_tmp
        self.py_paths = list(args.py_path)
        self.py_imports = list(args.py_import)
        self.clean_flag = args.clean
        self.stdout_mode = args.stdout
        self.syntax = "j2" if args.j2 else "genesis"
        self.source_comment = args.source_comment
        self.output_comment = _resolve_output_comment(args)
        self.param_footer = bool(args.param_footer)

        # Track every directory touched during elaboration for --path.
        self.touched_dirs: List[str] = []

        # Resolve raw_dir; --use-tmp relocates it under a fresh /tmp scratch.
        if self.use_tmp:
            self._tmp_scratch = tempfile.mkdtemp(prefix="genesispy_")
            self.raw_dir = os.path.join(self._tmp_scratch, "genesis_raw")
            if not self.keep_tmp:
                atexit.register(
                    shutil.rmtree, self._tmp_scratch, ignore_errors=True
                )
        else:
            self._tmp_scratch = None
            self.raw_dir = args.raw_dir or "genesis_raw"

        # reporting._LOG_FH is a process global: one Manager per process, same
        # single-threading caveat as cache.MODULE_CACHE.
        if self.log_file:
            reporting.set_log_file(self.log_file)

        # User-supplied Python search paths and helper modules.
        for d in self.py_paths:
            if d and d not in sys.path:
                sys.path.insert(0, d)
        for name in self.py_imports:
            try:
                importlib.import_module(name)
            except ImportError as exc:
                raise GenesisPyError(
                    f"--py-import: failed to import {name!r}: {exc}"
                ) from exc

        self.cfg_handler = None

        # Wave-2 additions: maps generated module class name -> .py file.
        self._generated_modules: Dict[str, str] = {}
        # Maps module name -> already-imported class object.
        self._loaded_classes: Dict[str, Type] = {}
        # Set by gen_verilog; flush_outputs walks it to tag synth/verif files.
        self._top_inst = None

    # ------------------------------------------------------------------
    # File search
    # ------------------------------------------------------------------
    def _record_dir(self, d: str) -> None:
        if d and d not in self.touched_dirs:
            self.touched_dirs.append(d)

    def _resolve_cfg_path(self, name: str) -> str:
        """Resolve a --cfg/--json-cfg input against ``--cfg-path`` dirs.

        Absolute paths and existing relative paths are returned unchanged
        (after being recorded). Otherwise the cfg-path list is searched in
        order.
        """
        return resolve_cfg_path(name, self.cfg_path, self._record_dir)

    def find_file(
        self, name: str, paths: Optional[List[str]] = None
    ) -> str:
        if paths is None:
            paths = [*self.src_path, *self.inc_path, "."]
        return find_file(name, paths, self._record_dir)

    # ------------------------------------------------------------------
    # Wave-2: parse / emit / load / elaborate
    # ------------------------------------------------------------------
    def _discover_generated_modules(self) -> None:
        """Populate ``_generated_modules`` from existing .py files in raw_dir.

        Used by ``--gen-only`` so the elaboration phase can run without
        re-parsing .vpy sources.
        """
        if not os.path.isdir(self.raw_dir):
            raise GenesisPyError(
                f"--gen-only: raw_dir {self.raw_dir!r} does not exist."
            )
        for fname in os.listdir(self.raw_dir):
            if fname.endswith(".py"):
                stem = os.path.splitext(fname)[0]
                self._generated_modules[stem] = os.path.join(self.raw_dir, fname)

    def _output_suffix_for(self, path: str) -> str:
        """Return the output extension paired with ``path``'s input extension.

        Lookup is case-insensitive against :data:`self.extension_map`.
        Unknown extensions raise :class:`ParseError` -- the parser would
        reject them anyway, but tripping here gives a uniform error path.
        """
        ext = match_suffix(path, self.extension_map)
        if ext is None:
            allowed = ", ".join(sorted(self.extension_map.keys())) or "<none>"
            raise ParseError(
                f"{path}: unsupported extension {os.path.splitext(path)[1].lower()!r}; "
                f"expected {allowed}."
            )
        return self.extension_map[ext]

    def _module_name(self, path: str) -> str:
        """The module name of template ``path``: its sanitised file name less the extension
        :func:`name_suffix` gives."""
        return emitter.module_name_from_path(path, name_suffix(path, self.extension_map))

    def _raw_stem(self, path: str) -> str:
        """The file name of ``path`` less the extension :func:`name_suffix` gives, unsanitised."""
        base = os.path.basename(path)
        suffix = name_suffix(path, self.extension_map)
        return base[: -len(suffix)] if suffix else os.path.splitext(base)[0]

    def parse_files(self) -> None:
        """Parse every input template and write a generated .py module."""
        os.makedirs(self.raw_dir, exist_ok=True)

        for src in self.input_files:
            py_path = self._write_generated(self.find_file(src))
            self._generated_modules[self._module_name(src)] = py_path

    def _misnamed(
        self, what: str, name: str, src: str, *, searched: bool = False
    ) -> Optional[GenesisPyError]:
        """The error for asking for ``src`` by a ``name`` other than its module name, or None.

        ``searched`` marks a file found on the search path, which is looked up under its raw stem.
        """
        legal = self._module_name(src)
        if legal == name:
            return None
        base = os.path.basename(src)
        msg = f"{what} {name!r}: the module of {base} is named {legal!r}"
        if searched:
            msg += f", and {base} must be given as an input to be used under that name"
        return GenesisPyError(msg)

    def _write_generated(self, path: str) -> str:
        """Parse one template into ``raw_dir`` and record it for ``.depend``.

        Raises ParseError when its sanitised stem is already owned by a
        different source (``a-b.vpy`` and ``a_b.vpy`` both become ``a_b``).
        """
        stem = self._module_name(path)
        owner = self._stem_owner.get(stem)
        if owner is not None and absolute_path(owner) != absolute_path(path):
            raise ParseError(
                f"{path}: generated module name {stem!r} is already taken by {owner}; "
                "two templates cannot share a sanitised stem"
            )
        self._stem_owner[stem] = path
        self.parsed_source_files.append(path)
        return emitter.write_module(
            path,
            self.raw_dir,
            output_suffix=self._output_suffix_for(path),
            allowed=frozenset(self.extension_map.keys()),
            syntax=self.syntax,
            comment=self.source_comment,
        )

    def _import_generated(self, name: str, py_path: str) -> Type:
        """Load a generated .py file and return the class it defines as ``name``.

        The source text is compiled and executed directly, so no bytecode file
        is read or written: a ``.pyc`` is checked only on source size and
        whole-second mtime and could hide an edit. Adds ``self.raw_dir`` to
        :data:`sys.path` for the duration of the load so user code in the
        generated module can reach sibling generated modules via plain
        ``import``.
        """
        raw_abs = os.path.abspath(self.raw_dir)
        added = raw_abs not in sys.path
        if added:
            sys.path.insert(0, raw_abs)
        try:
            try:
                with open(py_path, "rb") as fh:
                    source = fh.read()
            except OSError as exc:
                raise GenesisPyError(
                    f"Failed to load generated module from {py_path}: {exc}"
                ) from exc
            module = types.ModuleType(f"_gpy_generated_{name}")
            module.__file__ = py_path
            exec(compile(source, py_path, "exec", dont_inherit=True), module.__dict__)
            cls = getattr(module, name, None)
            if cls is None:
                raise GenesisPyError(
                    f"Generated module {py_path} does not define class {name!r}."
                )
            self._loaded_classes[name] = cls
            return cls
        finally:
            if added:
                try:
                    sys.path.remove(raw_abs)
                except ValueError:
                    pass

    def load_top_module(self) -> Type:
        """Import the generated .py file for ``self.top`` and return its class."""
        if self.top is None:
            raise GenesisPyError("No --top module specified.")

        if self.top in self._loaded_classes:
            return self._loaded_classes[self.top]

        py_path = self._generated_modules.get(self.top)
        if py_path is None:
            for src in self.input_files:
                if self._raw_stem(src) == self.top:
                    err = self._misnamed("Top module", self.top, src)
                    if err is not None:
                        raise err
            raise GenesisPyError(
                f"Top module '{self.top}' has no generated .py file; "
                f"known: {sorted(self._generated_modules)}"
            )

        return self._import_generated(self.top, py_path)

    def resolve_module_class(self, name: str) -> Type:
        """Look up a generated module class by name.

        Used by :meth:`UniqueModule.unique_inst` when the user passes a
        string module name. Loads the corresponding generated .py file on
        demand.
        """
        if name in self._loaded_classes:
            return self._loaded_classes[name]

        py_path = self._generated_modules.get(name)
        if py_path is None:
            for src in self.input_files:
                if self._raw_stem(src) == name:
                    err = self._misnamed("Module", name, src)
                    if err is not None:
                        raise err
                if self._module_name(src) == name:
                    py_path = self._write_generated(self.find_file(src))
                    self._generated_modules[name] = py_path
                    break

        if py_path is None:
            # Fallback for a template never named on the command line:
            # `<name><ext>` over every registered input extension, under the
            # invocation directory and then `--src-path`, which is where
            # Perl's load_base_module looks (UniqueModule.pm:3210-3230,
            # Manager.pm:1081-1136). `--inc-path` serves include() only.
            search_paths = ["."] + list(self.src_path)
            for in_ext in self.extension_map.keys():
                candidate = f"{name}{in_ext}"
                try:
                    path = self.find_file(candidate, search_paths)
                except (FileNotFoundError, GenesisPyError):
                    continue
                err = self._misnamed("Module", name, path, searched=True)
                if err is not None:
                    raise err
                py_path = self._write_generated(path)
                self._generated_modules[name] = py_path
                break

        if py_path is None:
            raise GenesisPyError(
                f"Module {name!r} not found among inputs "
                f"{sorted(self._generated_modules)} or on the source path "
                f"{search_paths}"
            )

        return self._import_generated(name, py_path)

    def synonym_class(self, src_name: str, target_name: str) -> Type:
        """Register ``target_name`` as a class-level synonym of ``src_name``.

        Mirrors Perl ``synonym(src, target)`` (UniqueModule.pm:1724) at the
        template/class level: a dynamic subclass of the resolved source
        class is created, named ``target_name``, and registered so that
        subsequent ``resolve_module_class(target_name)`` returns it.

        The subclass inherits ``execute`` and all behaviour from the source,
        but its ``__name__`` becomes ``target_name`` -- so unique-module
        names derived from the class (e.g. ``foo_unq3``) use the new base
        name.

        Idempotent: calling twice with the same pair returns the same
        subclass; calling with a different src under an already-registered
        target name raises ``GenesisPyError``, as does a target that names
        a template on the input list or the search paths (Perl
        UniqueModule.pm:1758-1764).
        """
        src_cls = self.resolve_module_class(src_name)
        existing = self._loaded_classes.get(target_name)
        if existing is not None:
            if issubclass(existing, src_cls) or existing is src_cls:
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

    def _template_for(self, name: str) -> Optional[str]:
        """The template file that ``name`` would resolve to (an ``--input``
        stem, or ``<name><ext>`` on the search paths), or None."""
        for src in self.input_files:
            if self._module_name(src) == name:
                return src
        for in_ext in self.extension_map:
            try:
                return self.find_file(f"{name}{in_ext}")
            except (FileNotFoundError, GenesisPyError):
                continue
        return None

    def _ensure_cfg_handler(self) -> None:
        """Lazily instantiate ConfigHandler and consume CLI config inputs."""
        if self.cfg_handler is not None:
            return
        from .config_handler import ConfigHandler

        def _wrap(label: str, fn, *fn_args, where: Optional[str] = None):
            # Pass GenesisPyError through unchanged; wrap unexpected ones so
            # the caller sees a uniform message. ``where`` is the config
            # file being run: its innermost frame gives the file:line.
            try:
                return fn(*fn_args)
            except GenesisPyError:
                raise
            except Exception as exc:
                location = None
                if where is not None:
                    target = os.path.abspath(where)
                    for frame in reversed(traceback.extract_tb(exc.__traceback__)):
                        if os.path.abspath(frame.filename) == target:
                            location = f"{where}:{frame.lineno}"
                            break
                raise GenesisPyError(f"{label} failed: {exc}", location=location) from exc

        ch = _wrap("ConfigHandler init", ConfigHandler, self)
        if self.json_cfg:
            _wrap("read_json", ch.read_json, self._resolve_cfg_path(self.json_cfg),
                  self.json_cfg)
        for cfg in self.cfg_files:
            resolved = self._resolve_cfg_path(cfg)
            _wrap(f"read_cfg ({cfg})", ch.read_cfg, resolved, where=resolved)
        # Command-line --parameter overrides are ingested by ConfigHandler
        # itself in _init_cmdln_from_manager (run from __init__ above).
        self.cfg_handler = ch

    def gen_verilog(self) -> None:
        """Elaborate ``self.top`` and write the outputs."""
        self.elaborate()
        self.flush_outputs()

    def elaborate(self) -> None:
        """Elaborate ``self.top`` in memory: load class, instantiate, execute.

        Writes no output file. Raises on a strict unused item.
        """
        from . import user_config

        self._ensure_cfg_handler()
        cache.ELABORATING = True
        try:
            top_cls = self.load_top_module()
            if self.top_name != self.top:
                top_cls = self.synonym_class(self.top, self.top_name)
            top = top_cls(self)
            self._top_inst = top
            with user_config.context(self, top):
                top.execute()
            top._lock_params()
        finally:
            cache.ELABORATING = False
        if self.top_name != self.top and cache.MODULE_CACHE.get(self.top_name) is not top:
            error(f"--top-name {self.top_name}: a submodule is also emitted as "
                  f"{self.top_name!r}", cls=reporting.ElaborationError)

        strict = self.args.strict_unused
        ignore = self.args.ignore_unused
        items: list[tuple[str, str]] = []
        for kind, msg in self.cfg_handler.report_unused():
            if kind in strict:
                items.append(("error", msg))
            elif kind not in ignore:
                items.append(("warning", msg))
        strict_msgs = [msg for level, msg in items if level == "error"]
        if strict_msgs:
            unused = reporting.UnusedError(
                f"{len(strict_msgs)} unused item(s) under --strict-unused"
            )
            unused.items = items
            for msg in strict_msgs:
                unused.add_note(msg)
            raise unused
        for _, msg in items:
            reporting.warning(msg)

    def flush_outputs(self) -> None:
        """Write the in-memory Verilog cache to disk + lists + clean script.

        Also dumps the resolved configuration tree to ``--json-out`` if
        passed, before the file lists, so a failing dump leaves the
        ``.depend`` target untouched.

        When ``--stdout`` is set, the Verilog cache is concatenated to
        ``sys.stdout`` instead and the file-list / clean-script writers
        are skipped. The transient ``raw_dir`` is removed by the rule of
        ``output_writer.remove_raw_dir``.
        """
        from . import output_writer

        self._populate_outfile_tags()

        if self.stdout_mode:
            output_writer.dump_to_stdout(self)
            output_writer.remove_raw_dir(self)
            self._write_json_out()
        else:
            written = output_writer.flush_to_disk(self)
            self._write_json_out()
            output_writer.write_file_lists(
                self, written, emit_vlist=self.product_file is None
            )
            output_writer.write_clean_script(self, written)
            if self.product_file:
                output_writer.write_product_lists(
                    self, written, self.product_file,
                    single=self.product_single,
                )
            if self.path_file:
                output_writer.write_pathfile(self, self.path_file)

    def _write_json_out(self) -> None:
        if self.cfg_handler is not None and self.json_out:
            try:
                self.cfg_handler.write_json(self.json_out, self._top_inst)
            except Exception as exc:
                raise GenesisPyError(f"write_json failed: {exc}") from exc

    def _populate_outfile_tags(self) -> None:
        """Walk the elaborated instance tree and fill ``cache.OUTFILE_TAGS``.

        Mirrors Perl ``Manager.pm:1330-1395``: each emitted Verilog file
        is tagged ``'synth'`` (instance at/under ``synth_top``),
        ``'verif'`` (otherwise), or ``'synth_and_verif'`` (same file
        seen on both sides).  Synonyms inherit the resolved tag.
        """
        cache.OUTFILE_TAGS.clear()
        cache.OUTFILE_ORDER.clear()
        cache.OUTFILE_COMMENT.clear()
        cache.OUTFILE_UNLISTED.clear()
        if self._top_inst is None:
            return

        # seen_order tracks first-seen filenames so synonyms don't re-append.
        seen_order: set = set()

        def _promote(name: str, new_tag: str) -> None:
            # Once 'synth_and_verif', sticky: never demoted to a single tag.
            existing = cache.OUTFILE_TAGS.get(name)
            if existing is None or existing == new_tag:
                cache.OUTFILE_TAGS[name] = new_tag
            elif existing != "synth_and_verif":
                cache.OUTFILE_TAGS[name] = "synth_and_verif"
            if name not in seen_order:
                seen_order.add(name)
                cache.OUTFILE_ORDER.append(name)

        for inst, is_synth in self._top_inst.get_prod_list_insts(self.synth_top):
            fname = inst._outfile_name
            if fname is None:
                continue
            tag = "synth" if is_synth else "verif"
            # Side files first: one may hold a package that the own output imports.
            for side in inst._side_files:
                # A rolled-back duplicate may have written through this instance.
                if side not in cache.SIDE_FILES:
                    continue
                _promote(side, tag)
                if not cache.SIDE_FILES[side]["listed"]:
                    cache.OUTFILE_UNLISTED.add(side)
            _promote(fname, tag)
            style = inst._comment_style()
            differs = style != self.output_comment
            if differs:
                cache.OUTFILE_COMMENT[fname] = style
            # Synonym output files share the source module's extension.
            suffix = getattr(type(inst), "_OUTPUT_SUFFIX", ".v")
            unlisted = not self.extensions.listed(type(inst)._INPUT_EXT)
            if unlisted:
                cache.OUTFILE_UNLISTED.add(fname)
            for syn in inst._synonyms:
                _promote(f"{syn}{suffix}", tag)
                if unlisted:
                    cache.OUTFILE_UNLISTED.add(f"{syn}{suffix}")
                if differs:
                    cache.OUTFILE_COMMENT[f"{syn}{suffix}"] = style

    def clean(self) -> None:
        """Delete generated output directories, lists and named products."""
        from . import output_writer

        output_writer.clean_outputs(self)

    # ------------------------------------------------------------------
    # Engine entry point
    # ------------------------------------------------------------------
    def execute(self) -> int:
        """End-to-end orchestration, run inside ``cache.run_active()``."""
        with cache.run_active():
            if self.clean_flag:
                self.clean()
                return 0

            if not self.input_files and not self.gen_only:
                error(
                    "no input files: pass --input / --input-list, --gen-only, or --clean",
                    fatal=False,
                )
                return 1

            try:
                if not self.gen_only:
                    self.parse_files()
                else:
                    self._discover_generated_modules()
                if self.parse_only:
                    return 0
                self.gen_verilog()
            except reporting.UnusedError as exc:
                for level, msg in exc.items:
                    if level == "error":
                        error(msg, fatal=False)
                    else:
                        reporting.warning(msg)
                return 3
            except GenesisPyError as exc:
                error(str(exc), fatal=False)
                return 1
            except Exception as exc:  # noqa: BLE001 -- remap user-code traceback
                # Rewrite frames to .vpy positions; falls back when no LINE_MAP entry.
                from .template.runtime import remap_traceback
                reporting.write_traceback(remap_traceback(exc))
                return 1
            return 0
