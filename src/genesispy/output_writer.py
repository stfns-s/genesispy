"""Phase E: persist OUTFILE_CONTENT_CACHE to disk and emit file lists.

This module is the Python port of the output-orchestration tail of
``Manager.pm`` (lines 1100-1500), namely:

* ``create_product_lists``  -> :func:`flush_to_disk` + :func:`write_file_lists`
* ``create_clean_file``     -> :func:`write_clean_script`

Helpers here purposely take a ``Manager``-shaped object (duck-typed).
This keeps the writer decoupled from the real Manager class; see
``tests/_stubs.StubManager`` for the minimal stand-in.  Across this
module the attributes read are:

``debug``, ``depend_file``, ``extension_map``, ``gen_raw``,
``output_comment``, ``out_type``, ``output_dir``, ``parsed_source_files``,
``product_file``, ``raw_dir``, ``synth_dir``, ``top``, ``touched_dirs``,
``verif_dir`` -- plus ``src_path``, ``inc_path`` and ``cfg_path``, which
:func:`write_pathfile` reads through ``getattr``, and the ``--clean``
product attributes (``path_file``, ``product_single``, ``json_out``,
``log_file``), which :func:`_clean_targets` reads the same way.

Conventions established here (see also docstrings):

* Cache filenames may include or omit a ``.v`` suffix; we append ``.v`` if
  missing so downstream tools always see canonical Verilog file names.
* Synth/verif partitioning is driven by ``cache.OUTFILE_TAGS``, which
  Manager populates from a path-based DFS over the elaborated instance
  tree before flush (mirrors Perl ``Manager.pm:1330-1395``).  Tag values
  are ``'synth'``, ``'verif'``, or ``'synth_and_verif'``.  Files with
  no tag default to ``'verif'`` (matches Perl ``SynthTop=undef``).
  Physical placement: ``'verif'`` -> ``verif_dir``; everything else
  -> ``synth_dir``.
* All files are written UTF-8 with LF line endings.
* Writes are idempotent: identical on-disk content is left untouched
  (matches Perl OutfileName_ContentCache caching behaviour and keeps Make
  timestamps stable).
* Paths inside the ``.vlist`` and ``.depend`` files are emitted relative to
  the current working directory when possible (portable for Make
  consumers); otherwise the absolute path is used.
"""

from __future__ import annotations

import os
import shlex
import shutil
import stat
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, TextIO, Tuple, Union

from . import cache, reporting
from .extensions import DEFAULT_EXTENSION_MAP, match_suffix, name_suffix
from .reporting import GenesisPyError, ParseError
from .template.emitter import module_name_from_path


# --------------------------------------------------------------------------- #
# Internal helpers
# --------------------------------------------------------------------------- #

_KNOWN_EXTENSIONS = (".v", ".sv", ".vh", ".svh")


def _canonical_filename(
    name: str, suffix: str = ".v", *, extra_known: tuple = ()
) -> str:
    """Append ``suffix`` unless ``name`` already ends in a known Verilog
    extension. Plain dotted names (e.g. ``foo.bar``) get the suffix.

    ``extra_known`` extends :data:`_KNOWN_EXTENSIONS` for this call --
    used by :func:`flush_to_disk` to recognise user-configured output
    extensions (e.g. ``.tv``) so cache keys produced by
    ``UniqueModule._flush_outfile`` aren't double-suffixed.

    Production callers always pass an explicit ``suffix`` matching the
    module class's ``_OUTPUT_SUFFIX``; the ``".v"`` default is a fallback
    for ad-hoc / library callers that have no per-class context.
    """
    known = _KNOWN_EXTENSIONS + tuple(extra_known)
    if name.endswith(known):
        return name
    return name + suffix


def _manager_extra_known(manager) -> tuple:
    """Tuple of output extensions configured on ``manager``'s extension_map.

    Falls back to an empty tuple for shim managers that don't expose one.
    """
    em = getattr(manager, "extension_map", None)
    if not em:
        return ()
    return tuple(set(em.values()) - set(_KNOWN_EXTENSIONS))


def _ensure_dir(path: str) -> None:
    if path:
        try:
            os.makedirs(path, exist_ok=True)
        except OSError as exc:
            raise GenesisPyError(f"cannot create directory {path}: {exc.strerror}") from exc


def _write_if_changed(path: str, content: str) -> bool:
    """Write ``content`` to ``path`` if it differs.  Returns True if written."""
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8", newline="") as fh:
                existing = fh.read()
        except OSError:
            existing = None
        if existing == content:
            return False
    _ensure_dir(os.path.dirname(path))
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
    except OSError as exc:
        raise GenesisPyError(f"cannot write {path}: {exc.strerror}") from exc
    return True


def _write_and_touch(path: str, content: str) -> None:
    """Write ``content`` like :func:`_write_if_changed`, and renew the mtime when unchanged."""
    if not _write_if_changed(path, content):
        Path(path).touch()


def _portable_path(path: str) -> str:
    """Return ``path`` relative to cwd when feasible, else absolute. A ``..`` after a symlink
    stays (:func:`~genesispy.manager.absolute_path`)."""
    from .manager import absolute_path

    abs_path = absolute_path(path)
    if abs_path != os.path.abspath(path):
        cwd = os.getcwd().rstrip(os.sep) + os.sep
        return abs_path[len(cwd):] if abs_path.startswith(cwd) else abs_path
    try:
        rel = os.path.relpath(abs_path, start=os.getcwd())
    except ValueError:  # pragma: no cover - different drives on Windows
        return abs_path
    # Avoid noisy ``../../..`` chains that escape the cwd.
    if rel.startswith(".." + os.sep) or rel == "..":
        return abs_path
    return rel


def _join_paths(paths: Iterable[str]) -> str:
    """One ``_portable_path`` per line, each terminated by ``\\n``."""
    return "".join(_portable_path(p) + "\n" for p in paths)


def _top_name(manager) -> str:
    return getattr(manager, "top_name", None) or manager.top or "top"


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def flush_to_disk(manager) -> Dict[str, Union[List[str], List[Tuple[str, str]]]]:
    """Walk :data:`cache.OUTFILE_CONTENT_CACHE` and write each entry to disk.

    Partitioning follows :data:`cache.OUTFILE_TAGS` (populated by
    Manager): ``'synth'`` and ``'synth_and_verif'`` -> ``synth_dir``;
    ``'verif'`` (and any unmapped file) -> ``verif_dir``.  Returns a dict
    with five keys:

    * ``'synth'``, ``'verif'``, ``'synth_and_verif'``: ``List[str]`` of
      destination paths per tag bucket.
    * ``'ordered'``: ``List[Tuple[str, str]]`` of ``(dest_path, tag)`` in
      DFS first-seen order (keys absent from :data:`cache.OUTFILE_ORDER`
      follow alphabetically).  Used by :func:`write_file_lists` and
      :func:`write_product_lists` to derive all product lists with a
      consistent single ordering.
    * ``'unlisted'``: ``List[str]`` of destination paths of files whose
      extension is registered unlisted (:data:`cache.OUTFILE_UNLISTED`) and
      of side files written with ``listed=False``. They are in none of the
      other lists.

    Idempotent: an entry whose on-disk content matches the cached
    content is left untouched.  Mirrors Perl
    ``OutfileName_ContentCache`` semantics.
    """
    synth_dir = manager.synth_dir
    verif_dir = manager.verif_dir
    flavor = manager.out_type
    gen_raw = manager.gen_raw
    raw_dir = manager.raw_dir

    written: Dict[str, List[str]] = {
        "synth": [],
        "verif": [],
        "synth_and_verif": [],
        # Ordered sequence of (dest_path, tag) in DFS first-seen order.
        # Keys not present in OUTFILE_ORDER follow alphabetically after all
        # ordered entries (preserves prior sorted behaviour for test-only
        # raw cache entries).  List writers use this for consistent ordering.
        "ordered": [],
        # Paths of files written but left out of every list (unlisted extensions and side files).
        "unlisted": [],
    }

    tags: Dict[str, str] = cache.OUTFILE_TAGS

    # Track per-realpath so synth/verif basename collisions warn.
    seen_bases: Dict[Tuple[str, str], str] = {}

    # Build iteration order: DFS-recorded names first (in order), then any
    # remaining cache keys alphabetically.  This way test-only raw entries
    # (no OUTFILE_ORDER entry) keep today's sorted behaviour so existing
    # tests that build tags by hand stay green.
    extra_known = _manager_extra_known(manager)
    order_index = {name: i for i, name in enumerate(cache.OUTFILE_ORDER)}
    all_keys = sorted(
        cache.OUTFILE_CONTENT_CACHE.keys(),
        key=lambda k: (order_index.get(k, len(cache.OUTFILE_ORDER)), k),
    )
    for raw_name in all_keys:
        content = cache.OUTFILE_CONTENT_CACHE[raw_name]
        if raw_name in cache.SIDE_FILES:
            filename = raw_name
        else:
            filename = _canonical_filename(raw_name, extra_known=extra_known)
        base = os.path.basename(filename)

        # Try both raw and suffixed keys (tests register raw, prod registers suffixed).
        tag = tags.get(raw_name) or tags.get(filename) or "verif"

        # gen_raw dumps everything; must run before flavor filter's continue.
        if gen_raw and raw_dir:
            _ensure_dir(raw_dir)
            _write_if_changed(os.path.join(raw_dir, base), content)

        target_dir = verif_dir if tag == "verif" else synth_dir
        if not target_dir:
            # Fall back to output_dir if a target dir is unset; better than
            # silently dropping the file.
            target_dir = manager.output_dir or "."

        # Register before flavor filter so collisions surface even when one side is filtered out.
        try:
            seen_key = (os.path.realpath(target_dir), base)
        except OSError:
            seen_key = (os.path.abspath(target_dir), base)
        prior_tag = seen_bases.get(seen_key)
        if prior_tag is not None and prior_tag != tag:
            from . import reporting as _errors
            _errors.warning(
                f"flush_to_disk: {base!r} written as both "
                f"{prior_tag!r} and {tag!r} into the same directory "
                f"{target_dir!r}; second write will overwrite. "
                f"Use distinct --synth-dir/--verif-dir to keep them separate."
            )
        seen_bases[seen_key] = tag

        # flavor filter: drop pure-verif under 'synth', pure-synth under 'verif';
        # synth_and_verif passes both and lands in synth_dir (Perl parity).
        if flavor == "synth" and tag == "verif":
            continue
        if flavor == "verif" and tag == "synth":
            continue

        _ensure_dir(target_dir)
        dest_path = os.path.join(target_dir, base)
        _write_if_changed(dest_path, content)
        side = cache.SIDE_FILES.get(raw_name)
        unlisted = side is not None and not side["listed"]
        if unlisted or raw_name in cache.OUTFILE_UNLISTED or filename in cache.OUTFILE_UNLISTED:
            written["unlisted"].append(dest_path)
            continue
        written[tag].append(dest_path)
        written["ordered"].append((dest_path, tag))

    if manager.debug:
        for dest_path, kind in written["ordered"]:
            reporting.info(f"output_writer: wrote {kind} -> {dest_path}")
        for dest_path in written["unlisted"]:
            reporting.info(f"output_writer: wrote unlisted -> {dest_path}")

    return written


def write_file_lists(
    manager,
    written: Dict[str, List[str]],
    emit_vlist: bool = True,
) -> Dict[str, str]:
    """Write the simulation file list ``<top>.vlist`` (every emitted file),
    an optional verif-only ``<top>.vlist.verif``, and a Make-style
    ``<top>.depend``.

    ``<top>.vlist`` mirrors Perl's full ``$ProductFileName`` list and
    contains synth + verif + synth_and_verif paths.  ``<top>.vlist.verif``
    is written only when at least one verif-tagged file exists; it lists
    verif + synth_and_verif paths (matching Perl ``Manager.pm:1394``).

    When ``emit_vlist=False`` (caller already requested a named product
    via ``--vf-out`` / ``--product``), the two ``.vlist`` files are
    skipped; only ``<top>.depend`` is written. The depend file then
    targets the named product file path instead of ``<top>.vlist``.

    Returns ``{'synth_vlist': ..., 'verif_vlist': ..., 'depend': ...}``
    (``synth_vlist`` / ``verif_vlist`` omitted when not written).  The
    ``synth_vlist`` key is retained for backward compat though the file
    now holds the full list rather than synth-only.
    """
    output_dir = manager.output_dir or "."
    _ensure_dir(output_dir)
    top = _top_name(manager)

    out: Dict[str, str] = {}

    # Derive all lists from the single DFS-ordered sequence so every product
    # file uses the same order (mirrors Perl Manager.pm:1330-1395 single list
    # filtered per destination).
    ordered: List[Tuple[str, str]] = written.get("ordered", [])
    full_paths = [p for p, _t in ordered]
    verif_list_paths = [p for p, t in ordered if t != "synth"]

    full_vlist = os.path.join(output_dir, f"{top}.vlist")

    if emit_vlist:
        body = _join_paths(full_paths)
        # The .depend rule names this file as its target, so it must be newer than its sources.
        _write_and_touch(full_vlist, body)
        out["synth_vlist"] = full_vlist

        verif_vlist = Path(output_dir) / f"{top}.vlist.verif"
        if verif_list_paths:
            _write_if_changed(str(verif_vlist), _join_paths(verif_list_paths))
            out["verif_vlist"] = str(verif_vlist)
        elif verif_vlist.is_file():
            verif_vlist.unlink()

    # Depfile: '<target>: <input1.vpy> <input2.vpy> ...'
    # Target is the .vlist when we emit one, otherwise the named product
    # file the caller is writing instead. Prerequisites are the parsed
    # input templates plus include()'d files -- NOT the --src-path search
    # directories.
    from .manager import absolute_path

    seen: set = set()
    sources: List[str] = []
    for s in list(manager.parsed_source_files) + list(cache.INCLUDED_FILES):
        key = absolute_path(s)
        if key not in seen:
            seen.add(key)
            sources.append(s)
    depend_path = _depend_path(manager)
    depend_target = full_vlist if emit_vlist else (manager.product_file or full_vlist)
    portable_sources = [_portable_path(s) for s in sources]
    deps_str = " ".join(portable_sources)
    if deps_str:
        depend_body = f"{_portable_path(depend_target)}: {deps_str}\n"
    else:
        depend_body = f"{_portable_path(depend_target)}:\n"
    # gcc -MP style: one empty target per prerequisite so a deleted or renamed
    # source does not cause "No rule to make target" when a stale depfile is
    # -include'd.
    for src in portable_sources:
        depend_body += f"{src}:\n"
    _write_if_changed(depend_path, depend_body)
    out["depend"] = depend_path

    return out


def _depend_path(manager) -> str:
    """The ``.depend`` file of a run with these flags: ``--depend``, else
    ``<output_dir>/<top>.depend``."""
    output_dir = manager.output_dir or "."
    return (getattr(manager, "depend_file", None)
            or os.path.join(output_dir, f"{_top_name(manager)}.depend"))


def _depend_prerequisites(manager) -> Optional[List[str]]:
    """Prerequisites of the ``.depend`` file :func:`_depend_path` names, read from its
    one-target-per-prerequisite lines, so a name with a space survives. None when the file
    cannot be read."""
    try:
        with open(_depend_path(manager), "r", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    return [ln[:-1] for ln in lines[1:] if ln.endswith(":") and len(ln) > 1]


def _run_sources(manager) -> List[str]:
    """The templates and included files of the run. ``--clean`` parses nothing and takes them
    from the ``.depend`` file of the generating run."""
    if getattr(manager, "clean_flag", False):
        return _depend_prerequisites(manager) or []
    return [*getattr(manager, "parsed_source_files", []), *cache.INCLUDED_FILES]


def _clean_targets(manager) -> tuple[List[str], List[str]]:
    """Return (dirs, files) that clean_outputs / write_clean_script remove.

    ``dirs`` is the raw/synth/verif directory list (falsy entries filtered),
    which :func:`_dir_plan` sorts into safe and unsafe directories.
    ``files`` is every file this run can write outside those dirs: the
    default lists under ``output_dir or '.'``, plus the products named by
    ``--depend``, ``--path``, ``--product`` / ``--vf-out`` (with the
    ``.synth`` / ``.verif`` side-files), ``--json-out`` (all three) and
    ``--log`` (Perl Manager.pm:1431-1448 removes the same set). The clean
    script self-removal and ``genesispy_clean.sh`` deletion stay at the
    call sites (asymmetric between in-process clean and shell script).
    """
    output_dir = manager.output_dir or "."
    top = _top_name(manager)
    dirs = [getattr(manager, attr) for attr in ("raw_dir", "synth_dir", "verif_dir")]
    dirs = [d for d in dirs if d]
    files = [
        os.path.join(output_dir, f"{top}.vlist"),
        os.path.join(output_dir, f"{top}.vlist.verif"),
        _depend_path(manager),
    ]
    path_file = getattr(manager, "path_file", None)
    if path_file:
        files.append(path_file)
    product = getattr(manager, "product_file", None)
    if product:
        files.append(product)
        if not getattr(manager, "product_single", False):
            files.extend(_product_side_files(product))
    json_out = getattr(manager, "json_out", None)
    if json_out:
        directory = os.path.dirname(json_out)
        stem, ext = os.path.splitext(os.path.basename(json_out))
        files.append(json_out)
        files.append(os.path.join(directory, f"{stem}-small{ext}"))
        files.append(os.path.join(directory, f"{stem}-tiny{ext}"))
    log_file = getattr(manager, "log_file", None)
    if log_file and log_file != os.devnull:
        files.append(log_file)
    return dirs, files


# Links followed while one path is walked; a longer chain is a loop (Linux stops at 40).
_MAX_LINK_HOPS = 40


def _first_hit(name: str, search: List[str]) -> str:
    """``name`` joined to the first ``search`` entry under which it exists, unnormalised so that
    a ``..`` after a symlink keeps its meaning, else ``name`` as given."""
    if os.path.isabs(name):
        return name
    for d in search:
        candidate = os.path.join(d, name)
        if os.path.exists(candidate):
            return candidate
    return name


def _run_inputs(manager) -> List[str]:
    """Paths of the run's ``-i``, ``--input-list``, ``--cfg``, ``--json-cfg`` and
    ``--defaults`` files, each searched input as the unnormalised hit. A miss is taken as
    given."""
    search = [*getattr(manager, "src_path", []), *getattr(manager, "inc_path", []), "."]
    found = [_first_hit(name, search) for name in getattr(manager, "input_files", [])]
    json_cfg = getattr(manager, "json_cfg", None)
    args = getattr(manager, "args", None)
    found.extend(getattr(args, "input_list", None) or [])
    cfgs = [
        *getattr(manager, "cfg_files", []),
        *([json_cfg] if json_cfg else []),
        *(getattr(args, "defaults", None) or []),
    ]
    cfg_path = getattr(manager, "cfg_path", [])
    found.extend(_first_hit(name, [".", *cfg_path]) for name in cfgs)
    return found


def _path_dirs(path: str, *, is_dir: bool = False) -> List[str]:
    """Real paths of every directory the system visits to resolve ``path`` as given, from the
    root down to the directory that holds the file it resolves to (to the directory it resolves
    to when ``is_dir``). A link is followed one step at a time, so the directory that holds each
    link of a chain is included, and a ``..`` after a link climbs from the link's target."""
    full = path if os.path.isabs(path) else os.path.join(os.getcwd(), path)
    todo = [c for c in full.split(os.sep) if c not in ("", ".")]
    cur = os.sep
    dirs = [cur]
    hops = 0
    while todo:
        part = todo.pop(0)
        candidate = os.path.join(cur, part)
        if part == "..":
            cur = os.path.dirname(cur)
        elif os.path.islink(candidate) and hops < _MAX_LINK_HOPS:
            hops += 1
            target = os.readlink(candidate)
            if os.path.isabs(target):
                cur = os.sep
            todo[:0] = [c for c in target.split(os.sep) if c not in ("", ".")]
        elif todo or is_dir:
            cur = candidate
        dirs.append(cur)
    return dirs


def _is_same_or_ancestor(real: str, target: str) -> bool:
    return os.path.commonpath([real, target]) == real


def _is_cwd_or_ancestor(real: str) -> bool:
    return _is_same_or_ancestor(real, os.path.realpath(os.getcwd()))


def _shared_dirs(manager, inputs: List[str]) -> List[str]:
    """Real paths that an unsafe directory equals or holds: the working directory, and the
    :func:`_path_dirs` of each input, of each :func:`_run_sources` entry, of each
    ``--src-path``, ``--inc-path``, ``--py-path`` and ``--cfg-path`` directory, and of each path
    a listfile directive names (``RunConfig.listfile_named``)."""
    search = [
        *getattr(manager, "src_path", []), *getattr(manager, "inc_path", []),
        *getattr(manager, "py_paths", []), *getattr(manager, "cfg_path", []),
    ]
    dirs = {os.path.realpath(os.getcwd())}
    for p in (*inputs, *_run_sources(manager)):
        dirs.update(_path_dirs(p))
    for p in getattr(getattr(manager, "args", None), "listfile_named", ()):
        dirs.update(_path_dirs(p, is_dir=os.path.isdir(p)))
    for d in search:
        if d:
            dirs.update(_path_dirs(d, is_dir=True))
    return sorted(dirs)


def _stem(src: str, registered) -> Optional[str]:
    try:
        return module_name_from_path(src, name_suffix(src, registered))
    except ParseError:
        return None


def _generated_from(py: str, src: str) -> bool:
    """True when the first line of ``py`` is the header the emitter writes for ``src``."""
    prefix, suffix = "# Auto-generated from ", " -- DO NOT EDIT"
    try:
        with open(py, "r", encoding="utf-8") as fh:
            first = fh.readline().rstrip("\n")
    except (OSError, UnicodeDecodeError):
        return False
    if not (first.startswith(prefix) and first.endswith(suffix)):
        return False
    from .manager import absolute_path

    named = first[len(prefix):-len(suffix)]
    return absolute_path(named) == absolute_path(src)


def _generated_py(manager, raw_dir: str) -> List[str]:
    """The generated ``<stem>.py`` files in ``raw_dir``: one per template this run parsed, else
    per input. ``--clean`` parses nothing and takes the ``.depend`` prerequisites with a
    template extension in place of the parsed templates. Each of those is named only when its
    first line is the emitter header for that prerequisite, since an included file has no
    ``.py`` and a user file of the same name must stay."""
    registered = getattr(manager, "extension_map", None) or DEFAULT_EXTENSION_MAP
    parsed = getattr(manager, "parsed_source_files", [])
    if not parsed and getattr(manager, "clean_flag", False):
        prereqs = [s for s in _depend_prerequisites(manager) or []
                   if match_suffix(s, registered)]
        if prereqs:
            named = []
            for src in prereqs:
                stem = _stem(src, registered)
                py = os.path.join(raw_dir, f"{stem}.py")
                if stem is not None and _generated_from(py, src):
                    named.append(py)
            return named
    stems = (_stem(src, registered) for src in parsed or getattr(manager, "input_files", []))
    return [os.path.join(raw_dir, f"{stem}.py") for stem in stems if stem is not None]


def _listed_outputs(manager) -> List[str]:
    """Output files named in the lists a run with these flags wrote, read before ``--clean``
    removes the lists. Only names with an output extension count."""
    output_dir = manager.output_dir or "."
    top = _top_name(manager)
    lists = [os.path.join(output_dir, f"{top}.vlist"),
             os.path.join(output_dir, f"{top}.vlist.verif")]
    product = getattr(manager, "product_file", None)
    if product:
        lists.append(product)
        lists.extend(_product_side_files(product))
    known = _KNOWN_EXTENSIONS + _manager_extra_known(manager)
    out: List[str] = []
    for path in lists:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        out.extend(line for line in (raw.strip() for raw in lines)
                   if line and line.endswith(known))
    return out


def _dir_plan(
    manager, dirs: Iterable[str], outputs: Iterable[str]
) -> List[Tuple[str, Optional[List[str]]]]:
    """Decide how each of ``dirs`` is cleaned: ``(dir, None)`` removes the whole tree,
    ``(dir, names)`` removes only ``names``.

    A directory is unsafe when its realpath equals or is an ancestor of one of
    :func:`_shared_dirs`. The names in an unsafe directory are the run's ``outputs``, the
    generated ``<stem>.py`` files of the raw directory (and, under ``--gen-raw``, its copies of
    the outputs) that resolve to a regular file directly in it, never an input file.
    Under ``--clean`` without a readable ``.depend`` file every directory is unsafe, since the
    included files that may sit in it are unknown.
    """
    no_record = (getattr(manager, "clean_flag", False)
                 and _depend_prerequisites(manager) is None)
    inputs = _run_inputs(manager)
    shared = _shared_dirs(manager, inputs)
    listed = getattr(getattr(manager, "args", None), "listfile_named", ())
    kept = {os.path.realpath(p) for p in (*inputs, *listed, *_run_sources(manager))}
    outputs = list(outputs)
    named = list(outputs)
    raw_dir = getattr(manager, "raw_dir", "")
    if raw_dir:
        named += _generated_py(manager, raw_dir)
        if getattr(manager, "gen_raw", False):
            named += [os.path.join(raw_dir, os.path.basename(p)) for p in outputs]
    plan: List[Tuple[str, Optional[List[str]]]] = []
    seen_dirs: set = set()
    for d in dirs:
        real = os.path.realpath(d)
        if real in seen_dirs:
            continue
        seen_dirs.add(real)
        if not no_record and not any(_is_same_or_ancestor(real, t) for t in shared):
            plan.append((d, None))
            continue
        names: List[str] = []
        seen_names: set = set()
        for p in named:
            real_p = os.path.realpath(p)
            if (os.path.dirname(real_p) != real or not os.path.isfile(real_p)
                    or real_p in kept or real_p in seen_names):
                continue
            seen_names.add(real_p)
            names.append(p)
        plan.append((d, names))
    return plan


def _apply_plan(plan: List[Tuple[str, Optional[List[str]]]], files: Iterable[str] = ()) -> None:
    for d, names in plan:
        if names is None:
            if os.path.isdir(d):
                shutil.rmtree(d, ignore_errors=True)
            continue
        for p in names:
            try:
                os.remove(p)
            except OSError:
                pass
    for p in files:
        try:
            os.remove(p)
        except OSError:
            # Best-effort; tolerate missing files and permission/transient issues.
            pass
    for d, names in plan:
        if names is not None and not _is_cwd_or_ancestor(os.path.realpath(d)):
            try:
                os.rmdir(d)
            except OSError:
                pass


def _written_outputs(written: Dict[str, list]) -> List[str]:
    return [p for p, _tag in written.get("ordered", [])] + list(written.get("unlisted", []))


def remove_raw_dir(manager) -> None:
    """``--stdout`` cleanup: remove ``raw_dir`` by the rule of :func:`_dir_plan`."""
    raw_dir = manager.raw_dir
    if raw_dir and os.path.isdir(raw_dir):
        _apply_plan(_dir_plan(manager, [raw_dir], []))


def _product_side_files(base: str) -> List[str]:
    """The ``.synth`` / ``.verif`` companions of a ``--product`` file, named
    the way :func:`write_product_lists` names them."""
    stem, ext = os.path.splitext(base)
    if not ext:
        return [base + ".synth", base + ".verif"]
    return [stem + ".synth" + ext, stem + ".verif" + ext]


def write_clean_script(manager, written: Optional[Dict[str, list]] = None) -> str:
    """Write ``<output_dir>/genesispy_clean.sh`` and return its absolute path.

    The script removes what :func:`clean_outputs` removes: ``rm -rf`` on a
    safe raw/synth/verif dir, ``rm -f`` on the named files of an unsafe one
    (see :func:`_dir_plan`), then the file lists. ``written`` is the
    :func:`flush_to_disk` result, which names the outputs; without it the
    lists on disk name them. The script is marked executable (mode 0o755).
    """
    output_dir = manager.output_dir or "."
    _ensure_dir(output_dir)

    script_path = os.path.join(output_dir, "genesispy_clean.sh")

    dirs, list_files = _clean_targets(manager)
    outputs = _written_outputs(written) if written is not None else _listed_outputs(manager)
    plan = _dir_plan(manager, dirs, outputs)

    # shlex.quote: paths with spaces, quotes, $, backticks must not break
    # or inject into the generated script.
    lines = ["#!/bin/sh", "# Auto-generated by genesispy.output_writer", "set -e", ""]
    for d, names in plan:
        if names is None:
            lines.append(f"rm -rf -- {shlex.quote(d)}")
        else:
            lines.extend(f"rm -f -- {shlex.quote(p)}" for p in names)
    for f in list_files:
        lines.append(f"rm -f -- {shlex.quote(f)}")
    # remove self last
    lines.append(f"rm -f -- {shlex.quote(script_path)}")
    for d, names in plan:
        if names is not None and not _is_cwd_or_ancestor(os.path.realpath(d)):
            lines.append(f"rmdir -- {shlex.quote(d)} 2>/dev/null || true")
    lines.append("")
    body = "\n".join(lines)

    _write_if_changed(script_path, body)
    # +x best-effort: shared-CI dirs may reject chmod; `sh script.sh` still works.
    try:
        mode = os.stat(script_path).st_mode
        os.chmod(
            script_path,
            mode | stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH,
        )
    except OSError:
        pass

    return os.path.abspath(script_path)


def dump_to_stdout(manager, stream: TextIO | None = None) -> None:
    """Concatenate :data:`cache.OUTFILE_CONTENT_CACHE` to ``stream``.

    Used by ``--stdout`` mode. Files are emitted in sorted order with the
    top module (when known) emitted last, each preceded by a
    ``<comment> genesispy: <filename>`` separator (default ``//``,
    overridden by ``--output-comment`` and per file by ``cache.OUTFILE_COMMENT``)
    so consumers can split the stream while keeping it valid in the target
    language.
    """
    out = stream if stream is not None else sys.stdout
    top = getattr(manager, "top_name", None) or manager.top
    extra_known = _manager_extra_known(manager)
    default_style = getattr(manager, "output_comment", "//")

    def _sep(cache_name: str, name: str) -> str:
        style = cache.OUTFILE_COMMENT.get(cache_name, default_style)
        if isinstance(style, tuple):
            return f"{style[0]} genesispy: {name} {style[1]}"
        return f"{style} genesispy: {name}"

    names = sorted(cache.OUTFILE_CONTENT_CACHE.keys())
    if top:
        # Move any cache entry whose canonical filename stem matches top to the end.
        def _is_top(n: str) -> bool:
            if n in cache.SIDE_FILES:
                return False
            base = os.path.basename(_canonical_filename(n, extra_known=extra_known))
            stem, _ = os.path.splitext(base)
            return stem == top
        names = [n for n in names if not _is_top(n)] + [n for n in names if _is_top(n)]

    for name in names:
        content = cache.OUTFILE_CONTENT_CACHE[name]
        if name in cache.SIDE_FILES:
            filename = name
        else:
            filename = os.path.basename(_canonical_filename(name, extra_known=extra_known))
        out.write(f"{_sep(name, filename)}\n")
        out.write(content)
        if not content.endswith("\n"):
            out.write("\n")


def clean_outputs(manager) -> None:
    """Programmatic counterpart of :func:`write_clean_script`.

    Removes ``raw_dir``, ``synth_dir``, ``verif_dir`` by the rule of
    :func:`_dir_plan` and the list files that this module emits. Tolerant
    of missing files/dirs (mirrors ``rm -rf``).
    """
    dirs, files = _clean_targets(manager)
    plan = _dir_plan(manager, dirs, _listed_outputs(manager))
    if manager.output_dir:
        files = files + [os.path.join(manager.output_dir, "genesispy_clean.sh")]
    else:
        files = []
    _apply_plan(plan, files)


def write_product_lists(
    manager, written: Dict[str, List[str]], base: str,
    single: bool = False,
) -> Dict[str, str]:
    """Write Genesis2-style product file list(s).

    For ``base = "foo.vf"`` with ``single=False`` writes three files:

      foo.vf        - master (every emitted Verilog file)
      foo.synth.vf  - synth-cone files
      foo.verif.vf  - verif-cone files

    With ``single=True`` (the ``--vf-out`` path) only the master file
    is written; no ``.synth``/``.verif`` side-files are produced.

    Extension is split via :func:`os.path.splitext` (last-dot only,
    matches Perl ``Manager.pm:1302-1319``). Per Perl
    ``Manager.pm:1393-1394``, ``synth_and_verif`` files appear in
    *both* synth and verif lists. They also appear once in the master.

    Returns a dict mapping ``"master"``/``"synth"``/``"verif"`` to the
    written paths (``"synth"``/``"verif"`` omitted when ``single``).
    """
    # Derive all lists from the single DFS-ordered sequence (same source as
    # write_file_lists) so membership and ordering are consistent everywhere.
    ordered: List[Tuple[str, str]] = written.get("ordered", [])
    master_paths = [p for p, _t in ordered]
    synth_cone = [p for p, t in ordered if t != "verif"]
    verif_cone = [p for p, t in ordered if t != "synth"]

    out: Dict[str, str] = {}
    # The .depend rule names this file as its target, so it must be newer than its sources.
    _write_and_touch(base, _join_paths(master_paths))
    out["master"] = base

    if single:
        return out

    stem, ext = os.path.splitext(base)
    if not ext:
        synth_path = base + ".synth"
        verif_path = base + ".verif"
    else:
        synth_path = stem + ".synth" + ext
        verif_path = stem + ".verif" + ext

    _write_if_changed(synth_path, _join_paths(synth_cone))
    out["synth"] = synth_path
    _write_if_changed(verif_path, _join_paths(verif_cone))
    out["verif"] = verif_path

    return out


def write_pathfile(manager, path: str) -> str:
    """Write the list of directories touched during elaboration to ``path``."""
    from .manager import absolute_path

    dirs: List[str] = []
    for attr in ("src_path", "inc_path", "cfg_path"):
        for d in getattr(manager, attr, []):
            ad = absolute_path(d)
            if ad not in dirs:
                dirs.append(ad)
    for d in manager.touched_dirs:
        ad = absolute_path(d)
        if ad not in dirs:
            dirs.append(ad)
    _write_if_changed(path, "".join(d + "\n" for d in dirs))
    return path


__all__ = [
    "flush_to_disk",
    "write_file_lists",
    "write_clean_script",
    "clean_outputs",
    "remove_raw_dir",
    "dump_to_stdout",
    "write_product_lists",
    "write_pathfile",
]
