"""Process-wide singletons backing the elaboration engine.

These dictionaries replace the Perl ``shared-ref`` globals used in
``UniqueModule.pm`` (see e.g. lines 176-181, 248-251 of that file).  They
are intentionally module-level so that every ``UniqueModule`` instance
agrees on the dedup state.  Tests reset them via :func:`clear_all`.

The four journaled caches (MODULE_CACHE, OUTFILE_CONTENT_CACHE, UNUNIQUE_REGISTRY,
SIDE_FILES) record writes inside an active :func:`journaled` block so
:meth:`UniqueModule.unique_inst` can roll back the discarded child's registrations on a
post-elaboration dedup hit without paying O(N) to copy/restore the entire cache.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Dict, Iterator, List, Set, Tuple

if TYPE_CHECKING:  # pragma: no cover
    from .unique_module import UniqueModule


_MISSING = object()


class _JournaledDict(dict):
    """``dict`` subclass that records first-touch writes for active journals.

    Each entry on :attr:`_journals` is a ``dict[key -> pre_value]`` capturing
    what the key was *before* the first write inside that journal scope; the
    sentinel :data:`_MISSING` means the key was absent. Rollback walks the
    journal and restores or deletes accordingly.

    Only ``__setitem__`` and ``__delitem__`` are journaled; ``.clear()`` is
    used only by :func:`clear_all` between tests and bypasses journaling on
    purpose. No call site uses ``.update()`` / ``.pop()`` / ``.popitem()``
    while a journal is active (verified at port time); add overrides if that
    changes.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._journals: List[Dict[Any, Any]] = []

    def _record(self, key: Any) -> None:
        if not self._journals:
            return
        prev = super().get(key, _MISSING)
        for j in self._journals:
            if key not in j:
                j[key] = prev

    def __setitem__(self, key: Any, value: Any) -> None:
        self._record(key)
        super().__setitem__(key, value)

    def __delitem__(self, key: Any) -> None:
        self._record(key)
        super().__delitem__(key)


# MODULE_CACHE keys live in two disjoint namespaces, partitioned by the
# `::` separator:
#   * dedup signatures used by unique_inst / unique_inst_param to collapse
#     equivalent elaborations:
#       "<base>::<sha256>[::sub::<sha256>]"        (pre-elaboration param key)
#       "<base>::post::<sha256>[::sub::<sha256>]"  (post-elaboration full-param key)
#       "<base>::param::<sha256>[::sub::<sha256>]" (parametric form)
#     The optional `::sub::` tail (unique_module._subtree_tag) folds the
#     scoped-subtree override signature into the key, separating instances
#     whose descendants carry different scoped CLI overrides.
#   * registered instance identifiers (`<base>_unqN`, plus user-supplied
#     synonyms) — these must NOT contain `::`; cache.register asserts this
#     so a future synonym name can never collide with a dedup signature.
MODULE_CACHE: _JournaledDict = _JournaledDict()

# Base-class-name -> next derivative counter.  Drives unique-name suffixes
# such as ``Foo_unq2`` (unique_inst, plus unique_inst_param on override
# paths).  Namespaced keys like ``<base>::ununq_tmp`` number the temp
# generations of ununique_inst's re-elaborate-and-compare path.
MODULE_NAME_NUM_DERIVS: Dict[str, int] = {}

# Filename -> emitted Verilog text.  Flushed on demand (e.g. by Manager).
OUTFILE_CONTENT_CACHE: _JournaledDict = _JournaledDict()

# Base-name -> {"instance": UniqueModule, "params": dict[str, Any],
# "subtree_sig": tuple}.  Tracks `ununique_inst` calls; a second call with
# the same base name aliases the previous instance (identical resolved
# params and subtree signature), raises (different params), or
# re-elaborates and compares generated bodies (different subtree
# signatures).  Mirrors Perl UnUniquifiedModules + does_generate_same +
# compare_generated_files (UniqueModule.pm:1610-1700, :3130); global
# scope (not per-parent) because the on-disk filename is global.
UNUNIQUE_REGISTRY: _JournaledDict = _JournaledDict()


# Filename -> 'synth' | 'verif' | 'synth_and_verif'.  Built by Manager
# before flush from a path-based DFS over the elaborated instance tree
# (mirrors Perl Manager.pm:1330-1395 / UniqueModule.pm:_get_prod_list_insts).
# Empty when synth_top is None -> output_writer treats unmapped files as
# 'verif' (matches Perl SynthTop=undef default).
OUTFILE_TAGS: Dict[str, str] = {}

# Output filenames in DFS first-seen walk order, populated by Manager
# _populate_outfile_tags alongside OUTFILE_TAGS.  output_writer uses this
# to emit product lists in a single consistent order (matching Perl
# Manager.pm:1330-1395).  Keys not present here (test-only raw entries)
# fall back to alphabetical after all ordered entries.
OUTFILE_ORDER: List[str] = []

# Output file name -> comment style (str prefix or (open, close) tuple), for
# files whose style differs from Manager.output_comment.  Filled by Manager
# _populate_outfile_tags; read by output_writer.dump_to_stdout.
OUTFILE_COMMENT: Dict[str, Any] = {}

# Raw names of output files whose template extension is registered unlisted: written to
# disk but left out of every file list.  Filled by Manager._populate_outfile_tags.
OUTFILE_UNLISTED: Set[str] = set()

# Resolved paths of include()'d template files, appended by
# user_config._include.  Consumed together with Manager.parsed_source_files
# by output_writer.write_file_lists as the .depend prerequisite list.
# Append order; deduped at read time.
INCLUDED_FILES: List[str] = []

# Side file name -> {"writer": instance path of the first writer, "listed": bool}.  The text is
# in OUTFILE_CONTENT_CACHE under the same name; this registry tells a side file from a template
# output.  Journaled so a discarded duplicate's side files go with it.
SIDE_FILES: _JournaledDict = _JournaledDict()

# Default form of lib.verilog.sext and pad_low: "concat" or "cast". Seeded by Manager from
# --verilog-default-widen-form, overwritten by verilog.set_widen_form.
WIDEN_FORM: str = "concat"

# True while Manager.gen_verilog elaborates the top; verilog.set_widen_form warns then.
ELABORATING: bool = False

# True for the whole of a genesispy or gvpy command run, set by run_active. genesispy.expand
# refuses then, because its reset of these globals would discard the run's state. clear_all
# leaves it alone, so a nested run cannot clear the outer run's flag.
RUN_ACTIVE: bool = False


def clear_all() -> None:
    """Reset every process-global except RUN_ACTIVE: the caches here, the runtime
    line maps, the include and pyinclude state, and the reporting log tee."""
    MODULE_CACHE.clear()
    MODULE_NAME_NUM_DERIVS.clear()
    OUTFILE_CONTENT_CACHE.clear()
    OUTFILE_TAGS.clear()
    OUTFILE_ORDER.clear()
    OUTFILE_COMMENT.clear()
    OUTFILE_UNLISTED.clear()
    SIDE_FILES.clear()
    UNUNIQUE_REGISTRY.clear()
    INCLUDED_FILES.clear()
    global WIDEN_FORM, ELABORATING
    WIDEN_FORM = "concat"
    ELABORATING = False
    # Recycled tmpdir paths could otherwise inherit a stale .vpy mapping.
    from .template import runtime as _rt
    _rt.clear_line_maps()
    from . import user_config as _uc
    _uc._reset_pyinclude_state()
    from . import reporting as _reporting
    _reporting.set_log_file(None)


@contextmanager
def run_active() -> Iterator[None]:
    """Mark a command run as active for the block, then restore the previous value."""
    global RUN_ACTIVE
    saved = RUN_ACTIVE
    RUN_ACTIVE = True
    try:
        yield
    finally:
        RUN_ACTIVE = saved


def next_derivation(base_name: str) -> int:
    """Return the next derivative index for ``base_name`` (1-based).

    The first call returns ``1``; subsequent calls increment.  This
    matches the Perl ``ModuleNameNumDerivs`` semantics.

    Best-effort contiguous: gaps may appear when post-elaboration dedup
    in ``unique_inst`` reclaims a slot, and the rollback only fires if
    no nested ``next_derivation`` call bumped the counter past it.
    """
    n = MODULE_NAME_NUM_DERIVS.get(base_name, 0) + 1
    MODULE_NAME_NUM_DERIVS[base_name] = n
    return n


def register(unique_name: str, instance: "UniqueModule") -> None:
    """Register ``instance`` under ``unique_name`` in the module cache.

    Re-registering the same instance is a silent no-op. Re-registering a
    *different* instance under an existing name emits a one-line warning
    on stderr — typically a synonym collision or a misuse of
    `synonym_class`. The new entry still wins (preserves prior behaviour
    for tests that intentionally rebind), but the warning surfaces what
    used to be a silent overwrite.
    """
    if "::" in unique_name:
        # Reserved for dedup-signature keys; see module docstring.
        raise ValueError(
            f"cache.register: '::' is reserved in unique-name keys; "
            f"got {unique_name!r}"
        )
    existing = MODULE_CACHE.get(unique_name)
    if existing is not None and existing is not instance:
        from . import reporting

        reporting.warning(
            f"cache.register: {unique_name!r} already bound to a different "
            f"UniqueModule instance; overwriting."
        )
    MODULE_CACHE[unique_name] = instance


# Dicts covered by journaled() / rollback_journal(), in journal order.
_JOURNALED = (MODULE_CACHE, OUTFILE_CONTENT_CACHE, UNUNIQUE_REGISTRY, SIDE_FILES)


@contextmanager
def journaled() -> Iterator[Tuple[Dict[Any, Any], ...]]:
    """Context manager: capture writes to every dict in :data:`_JOURNALED`.

    Yields one journal per dict, in ``_JOURNALED`` order. Each journal maps
    a touched key to its pre-block value (or :data:`_MISSING` if absent at
    block entry). Pass them to :func:`rollback_journal` to undo only the
    writes recorded inside the block, leaving unrelated entries untouched.
    Journals nest: each scope tracks its own first-touch set.
    """
    journals = tuple({} for _ in _JOURNALED)
    for d, j in zip(_JOURNALED, journals, strict=True):
        d._journals.append(j)
    try:
        yield journals
    finally:
        for d in reversed(_JOURNALED):
            d._journals.pop()


def rollback_journal(*journals: Dict[Any, Any]) -> None:
    """Undo writes recorded by a :func:`journaled` block on every journaled dict."""
    for d, journal in zip(_JOURNALED, journals, strict=True):
        for key, prev in journal.items():
            if prev is _MISSING:
                dict.pop(d, key, None)
            else:
                dict.__setitem__(d, key, prev)
