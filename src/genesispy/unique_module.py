"""Elaboration engine -- the Python port of ``Genesis2::UniqueModule``.

This is a behavioural port of ``Genesis2/PerlLibs/Genesis2/UniqueModule.pm``
covering construction (``new``/``new_as_son``/``new_as_clone``), the
parameter machinery (``define_param``/``parameter``/``get_param``/
``override_param``), the hierarchy / instantiation API
(``unique_inst``/``unique_inst_param``/``clone_inst``/``ununique_inst``/
``synonym``), name and path getters, and Verilog emission.

Several Perl-side details (e.g. exact priority handling, Data::Dumper
ordering for hashing, OUTFILE handle sharing across synonyms) are
simplified or reinterpreted relative to the Perl original.
"""

from __future__ import annotations

import hashlib
import io
import os
import pprint
import re
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple, Union

from . import cache, hashing, reporting
from .config_handler import PRIORITY_LABELS, Priority, priority_label
from .reporting import ElaborationError, ParameterError, ParseError

if TYPE_CHECKING:  # pragma: no cover
    from .manager import Manager
    from .template.runtime import StrCallable


# Parameter "state" values, mirroring the Perl flag triplet.
STATE_DEFINED = "DEFINED"
STATE_FORCED = "FORCED"
STATE_OVERRIDDEN = "OVERRIDDEN"

# Value-column cap for the parameter footer table, in characters.
_PARAM_FOOTER_VALUE_WIDTH = 32

# Total width budget for an emitted comment line, comment prefix included.
_COMMENT_LINE_WIDTH = 100


def instance_path(value: Any) -> Optional[str]:
    """The dotted instance path of a ``UniqueModule`` value (Perl ``InstancePath``),
    or ``None`` for any other value."""
    if isinstance(value, UniqueModule):
        return value.get_instance_path()
    return None


class _Shown:
    """Stand-in whose ``repr`` is fixed text, so pprint lays it out like any leaf."""

    __slots__ = ("text",)

    def __init__(self, text: str) -> None:
        self.text = text

    def __repr__(self) -> str:
        return self.text

    # pprint's sort_dicts otherwise orders unorderable keys by id(), which
    # changes between runs.
    def __lt__(self, other: object) -> bool:
        if isinstance(other, _Shown):
            return self.text < other.text
        return NotImplemented


def _shown_value(value: Any, _active: Optional[set] = None) -> Any:
    """``value`` with every object leaf replaced by text free of a memory address.

    The banner must be identical across runs, or the unchanged-content check
    that keeps output timestamps stable never holds. A container met again
    inside itself shows as ``<Recursion on X>``, X its type name (list, tuple or dict):
    pprint's text without the id, which changes between runs.
    """
    if type(value) in (list, tuple, dict):
        if _active is None:
            _active = set()
        if id(value) in _active:
            return _Shown(f"<Recursion on {type(value).__name__}>")
        _active.add(id(value))
        if type(value) is list:
            out: Any = [_shown_value(v, _active) for v in value]
        elif type(value) is tuple:
            out = tuple(_shown_value(v, _active) for v in value)
        else:
            out = {_shown_value(k, _active): _shown_value(v, _active)
                   for k, v in value.items()}
        _active.discard(id(value))
        return out
    path = instance_path(value)
    if path is not None:
        return _Shown(path)
    if type(value).__repr__ is object.__repr__:
        return _Shown(f"<{type(value).__module__}.{type(value).__qualname__} object>")
    return value


def _value_lines(value: Any, indent: int, width: int) -> List[str]:
    """Render ``value`` across as many lines as ``width`` needs.

    The first line is bare (it follows a caller-supplied ``NAME = ``
    prefix); continuations carry ``indent`` spaces so they hang under the
    value column. ``width`` is the budget for the whole line, indent
    included. A value that fits comes back as one line identical to the
    ``repr`` of its ``_shown_value``, so short parameters render exactly as
    they did before wrapping existed.

    Two shapes pprint will not produce: a long string is never split (no
    non-lying way to break one), and ``compact`` fill applies to sequences
    only, so an oversized dict still renders one key per line.
    """
    text = pprint.pformat(
        _shown_value(value), width=max(width - indent, 20), compact=True, sort_dicts=True
    )
    head, *rest = text.splitlines()
    return [head] + [" " * indent + ln for ln in rest]


def _subtree_tag(subtree_sig) -> str:
    # subtree_sig is a sorted tuple of hashable triples; repr-then-sha256
    # is enough to discriminate, no need to canonicalise further.
    if not subtree_sig:
        return ""
    return "::sub::" + hashlib.sha256(repr(subtree_sig).encode()).hexdigest()


def _comparable_lines(text: str, style) -> List[str]:
    """Lines of ``text`` minus blanks and comments, for structural diffing.

    ``style`` is a comment style from ``_comment_style``: a ``str`` line-comment prefix,
    or an ``(open, close)`` tuple whose whole-line delimiters bracket block
    comments (the ``to_verilog`` banner shape). Mirrors the comment/blank
    skipping in Perl ``compare_generated_files`` (UniqueModule.pm:3170).
    """
    out: List[str] = []
    if isinstance(style, tuple):
        open_d, close_d = (d.strip() for d in style)
        in_block = False
        for line in text.splitlines():
            stripped = line.strip()
            if in_block:
                if stripped == close_d:
                    in_block = False
                continue
            if stripped == open_d:
                in_block = True
                continue
            if stripped:
                out.append(line)
    else:
        for line in text.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith(style):
                out.append(line)
    return out


def _param_provenance(entry: Dict[str, Any]) -> str:
    """Name the configuration source a resolved parameter's value came from.

    ``state`` is authoritative for ``FORCED`` -- ``force_param`` is what pins
    the value. Otherwise the stored ``priority`` names the winning source.
    ``OVERRIDDEN`` with no recorded priority means a ConfigHandler that does
    not report one, so say so rather than calling the value a default.
    """
    prio = int(entry.get("priority") or 0)
    if entry.get("state") == STATE_FORCED:
        forced = PRIORITY_LABELS[int(Priority.IMMUTABLE)]
        if "input_source" in entry:
            return f"{forced} <- {entry['input_source']}"
        return forced
    if entry.get("state") == STATE_OVERRIDDEN and prio <= int(Priority.DECLARATION):
        return "external configuration (source not recorded)"
    return priority_label(prio)


class UniqueModule:
    """Base class for elaborated hardware modules.

    Canonical shared state (MODULE_CACHE, MODULE_NAME_NUM_DERIVS,
    OUTFILE_CONTENT_CACHE) lives in :mod:`cache`; access it directly
    rather than via class attributes.
    """

    # Default Verilog extension for direct subclasses (tests, library use)
    # that aren't generated by the .vpy emitter. Generated classes override
    # this via ``template/emitter._header`` based on the input extension.
    _OUTPUT_SUFFIX: str = ".v"

    # Lowercased extension of the template that generated the class, or None.
    # ``_comment_style`` maps it through the manager's extension registry.
    _INPUT_EXT: Optional[str] = None

    # ------------------------------------------------------------------ ctor
    def _init_defaults(
        self, manager: "Manager", parent: Optional["UniqueModule"]
    ) -> None:
        # Single source of truth for the instance attribute set; called by
        # __init__ and both alt-ctors. Add new fields here.
        self._manager = manager
        self._parent = parent
        self._sub_instances: Dict[str, UniqueModule] = {}

        cls_name = type(self).__name__
        self._module_name: str = cls_name           # base (class) name
        self._unique_module_name: str = cls_name    # filename / Verilog name
        self._instance_name: str = cls_name         # default to class name

        self._params: Dict[str, Dict[str, Any]] = {}
        # Perl's priority register: writes are allowed until the body has
        # run, and not while a child elaborates (UniqueModule.pm:833, 1246).
        self._params_open: bool = True
        self._synonyms: List[str] = []
        self._clone_of: Optional[UniqueModule] = None
        # Side file names this instance wrote, in call order, without repeats.
        self._side_files: List[str] = []
        # True while this instance is the temporary twin of an ununique_inst
        # comparison run, whose synonym() calls must leave no trace.
        self._comparison_run = False

        # Verilog output buffer, allocated lazily by :meth:`execute`.
        self._outfile_handle: Optional[io.StringIO] = None
        self._outfile_name: Optional[str] = None
        # True once the generated footer has flushed the complete text.
        self._output_final = False

    def __init__(self, manager: "Manager") -> None:
        # Root constructor (mirrors Perl ``new`` at UniqueModule.pm:130).
        self._init_defaults(manager, None)
        cache.register(self._unique_module_name, self)

    # -- alternate constructors -----------------------------------------
    @classmethod
    def _new_as_son(cls, parent: "UniqueModule") -> "UniqueModule":
        """Create a child instance under ``parent`` (Perl ``new_as_son``)."""
        self = cls.__new__(cls)
        self._init_defaults(parent._manager, parent)
        return self

    @classmethod
    def _new_as_clone(
        cls, src: "UniqueModule", parent: "UniqueModule"
    ) -> "UniqueModule":
        """Clone ``src`` under ``parent`` (Perl ``new_as_clone``).

        Each parameter entry is a copy whose value is the source's object,
        and the sub-instance dict is the source's (UniqueModule.pm:306-321,
        "Point to source's list"). The clone reuses the source's unique
        module name, so the source's file serves both.
        """
        self = cls.__new__(cls)
        self._init_defaults(parent._manager, parent)

        self._module_name = src._module_name
        # Synonym semantics: clone reuses src's unique module name so that
        # only one Verilog file is emitted.
        self._unique_module_name = src._unique_module_name
        self._instance_name = src._instance_name

        self._params = {name: dict(entry) for name, entry in src._params.items()}
        self._sub_instances = src._sub_instances
        # A clone takes no parameters (UniqueModule.pm:314-326).
        self._params_open = False
        self._synonyms = list(src._synonyms)
        self._clone_of = src
        self._side_files = list(src._side_files)
        # Don't share src's StringIO; clone emits leak into src and a renamed
        # flush would exfiltrate src's content. Lazy-alloc in emit() if needed.
        self._outfile_name = src._outfile_name
        self._output_final = src._output_final
        return self

    # ----------------------------------------------------------- parameters
    def _check_params_open(self, method: str) -> None:
        if not self._params_open:
            raise ParameterError(
                f"{self._module_name}->{method}: Adding parameter definitions "
                f"not allowed at this point (the module has been elaborated)"
            )

    def _new_entry(
        self, name: str, default: Any, *, doc: Optional[str] = None,
        type: Optional[str] = None, declared: bool,  # noqa: A002
    ) -> Dict[str, Any]:
        entry = {
            "value": default,
            "default": default,
            "state": STATE_DEFINED,
            "priority": 0,
            "doc": doc,
            "type": type,
            # Perl's 'Used' state: set by a body declaration, not by a
            # parent's keyword; get_param needs it (UniqueModule.pm:2296).
            "declared": declared,
            # Perl's SeenAt levels: a second declaration at the same level is
            # fatal (UniqueModule.pm:2443-2452).
            "seen_declaration": False,
            "seen_forced": False,
        }
        self._params[name] = entry
        return entry

    def _declare(
        self, name: str, default: Any, doc: Optional[str], type: Optional[str],  # noqa: A002
    ) -> Dict[str, Any]:
        """The body's declaration of ``name``: creates the entry, or marks
        one a parent's keyword created as declared and refreshes its
        metadata (the keyword value outranks the default). A second
        declaration is fatal (UniqueModule.pm:2443-2452)."""
        self._check_params_open("define_param")
        if not re.fullmatch(r"\w+", name or ""):
            raise ParameterError(
                f"{self._module_name}->define_param: illegal parameter name {name!r} "
                "(alphanumeric and underscore only)"
            )
        entry = self._params.get(name)
        if entry is None:
            entry = self._new_entry(name, default, doc=doc, type=type, declared=True)
        elif entry["seen_declaration"]:
            raise ParameterError(
                f"{self._module_name}->define_param: Parameter {name} already "
                f"declared/seen at the same priority {Priority.DECLARATION.name}"
            )
        else:
            entry["declared"] = True
            entry["default"] = default
            if doc is not None:
                entry["doc"] = doc
            if type is not None:
                entry["type"] = type
        entry["seen_declaration"] = True
        return entry

    def define_param(
        self,
        name: str,
        default: Any = None,
        doc: Optional[str] = None,
        type: Optional[str] = None,  # noqa: A002 -- mirrors Perl flag name
        **flags: Any,
    ) -> Any:
        """Declare a parameter and return its resolved value (Perl
        ``define_param``, UniqueModule.pm:387-441).

        The value resolves as in :meth:`parameter`, without a range. Declaring
        a name twice, or declaring after the body has run, is fatal. ``name``
        must match ``\\w+`` (Perl UniqueModule.pm:2015): a dotted name would
        collide with the ``-p PATH.NAME`` grammar.
        """
        entry = self._declare(name, default, doc, type)
        if "priority" in flags:
            entry["priority"] = flags["priority"]
        return self._resolve_external(name)

    def parameter(
        self,
        name: str,
        default: Any = None,
        *,
        force: bool = False,
        doc: Optional[str] = None,
        min: Any = None,  # noqa: A002 -- public keyword, mirrors the Perl Min/Max/List names
        max: Any = None,  # noqa: A002
        step: Any = None,
        list: Any = None,  # noqa: A002
        opt: Optional[str] = None,
    ) -> Any:
        """Declarative shortcut (Perl ``parameter`` UniqueModule.pm:1981).

        Behavioural notes:

        - If ``name`` is unknown, register it.
        - If a parent's keyword or a forced override already set it, keep
          the existing value.
        - Otherwise consult the manager's config_handler.

        Optional kwargs (mirror Perl ``Name``/``Val``/``Force``/``Doc``/
        ``Min``/``Max``/``Step``/``List``/``Opt`` at UniqueModule.pm:1981):

        - ``force=True`` writes ``default`` at FORCED priority on this
          call and locks the param against future ``override_param``.
          Equivalent to a one-shot ``define_param`` + ``force_param``.
        - ``doc=`` updates the documentation string (Perl ``Doc``).
        - ``min``/``max``/``step``/``list`` register a range constraint
          (mutually exclusive: min/max/step XOR list). The resolved
          value is range-checked immediately. Subsequent
          ``override_param`` / ``force_param`` re-check.
        - ``opt`` (``'yes'``/``'no'``/``'try'``) is store-only metadata
          for forward-compat with Perl's unused-param tracking; no
          behaviour change today.

        Parameter values may be any Python value, but JSON-config
        roundtrip and the ``list``/``min``/``max`` constraints assume
        JSON-shaped values (scalars, lists, dicts of same). A custom
        Python object in a ``unique_inst`` keyword turns dedup off for that
        call (user guide 6.4 lists the exceptions) and doesn't roundtrip to
        JSON.
        """
        if not force:
            self._declare(name, default, doc, None)
        else:
            # Write at FORCED priority (Perl force_param: define_param at
            # IMMUTABLE, UniqueModule.pm:479). This creates the entry the
            # range below attaches to when no keyword did.
            self.force_param(name, default)

        # Register range constraint before resolution so range-check runs
        # against the final value. Validation order matches Perl's
        # param_range (UniqueModule.pm:582): min/max/step XOR list.
        if any(x is not None for x in (min, max, step, list)):
            # Rule 6: re-defining a range via parameter() is fatal (Perl:594-595).
            if self._params[name].get("range") is not None:
                raise ParameterError(
                    f"{self._module_name}->parameter: "
                    f"Re-definition of range for parameter {name!r}!"
                )
            self._set_range(
                name, min=min, max=max, step=step, list_=list
            )

        if force:
            self._resolve_external(name)
            if doc is not None:
                self._params[name]["doc"] = doc
            self._range_check(name, self._params[name]["value"])
            if opt is not None:
                self._params[name]["opt"] = self._normalise_opt(opt)
            return self._params[name]["value"]

        if opt is not None:
            self._params[name]["opt"] = self._normalise_opt(opt)

        value = self._resolve_external(name)
        self._range_check(name, value)
        return value

    def _resolve_external(self, name: str) -> Any:
        """Resolve a declared ``name`` against ``--defaults`` and the
        configuration and return its value. A value a parent's keyword or a
        force fixed is kept: the configuration is not read, so an override
        of the name counts as unused."""
        entry = self._params[name]
        cfg = self._manager.cfg_handler
        if cfg is None:
            return entry["value"]
        # Read the --defaults entries on every call, so a key another source
        # outranks counts as used: the top's --defaults-entry, then the
        # module's own entry (for a generate_w_name module the emitted name),
        # then the source template's.
        top_entry = cfg.top_entry if self._parent is None else None
        found, dflt = cfg.module_default(
            (top_entry, self._module_name, self.sname), name,
            forced=entry["state"] == STATE_FORCED,
        )
        if entry["state"] in (STATE_OVERRIDDEN, STATE_FORCED):
            return entry["value"]
        v, prio = cfg.get_configuration_with_priority(
            name, instance_path=self._instance_path_segments()
        )
        # prio is None only when no source defines the name; an explicit
        # JSON null arrives as (None, EXTERNAL_PARAM_FILE) and applies.
        if prio is None and found:
            v, prio = dflt, int(Priority.MODULE_DEFAULT)
        if prio is not None:
            entry["value"] = v
            entry["state"] = STATE_OVERRIDDEN
            entry["priority"] = prio
        return entry["value"]

    # ------------------------------------------- doc_param / param_range
    def doc_param(self, name: str, msg: str) -> None:
        """Late-bind documentation on an existing parameter.

        Mirrors Perl ``doc_param`` (UniqueModule.pm:558): errors if the
        parameter doesn't exist; emits a warning if doc is already set.
        """
        if name not in self._params:
            raise ParameterError(
                f"{self._module_name}->doc_param: "
                f"cannot document un-existing parameter {name!r}"
            )
        if self._params[name].get("doc") is not None:
            reporting.warning(
                f"{self._module_name}->doc_param: "
                f"Re-documentation of parameter {name!r}. Overwriting!"
            )
        self._params[name]["doc"] = msg

    def param_range(
        self,
        name: str,
        *,
        min: Any = None,  # noqa: A002 -- mirrors Perl Min/Max/List wiki names
        max: Any = None,  # noqa: A002
        step: Any = None,
        list_: Any = None,  # noqa: A002 -- "list" would shadow builtin
    ) -> None:
        """Late-bind a range constraint on an existing parameter.

        Mirrors Perl ``param_range`` (UniqueModule.pm:582): errors if
        the parameter doesn't exist; errors on re-definition of range.
        Range is checked against the param's current value immediately.
        """
        if name not in self._params:
            raise ParameterError(
                f"{self._module_name}->param_range: "
                f"cannot add range to un-existing parameter {name!r}"
            )
        if self._params[name].get("range") is not None:
            raise ParameterError(
                f"{self._module_name}->param_range: "
                f"Re-definition of range for parameter {name!r}!"
            )
        self._set_range(name, min=min, max=max, step=step, list_=list_)
        self._range_check(name, self._params[name]["value"])

    def _set_range(
        self,
        name: str,
        *,
        min: Any = None,  # noqa: A002
        max: Any = None,  # noqa: A002
        step: Any = None,
        list_: Any = None,
    ) -> None:
        """Install a range constraint dict on the param entry.

        Validates combination legality mirroring Perl param_range
        (UniqueModule.pm:621-670).
        """
        has_minmax = any(x is not None for x in (min, max, step))
        has_list = list_ is not None
        if has_minmax and has_list:
            raise ParameterError(
                f"{self._module_name}->parameter: cannot combine "
                f"min/max/step with list for parameter {name!r}"
            )
        if not has_list:
            # Rule 1: step requires min or max (Perl:633-641).
            if step is not None and min is None and max is None:
                raise ParameterError(
                    f"{self._module_name}: parameter {name!r}: "
                    f"range rule 'Step' not allowed unless combined with 'Min' or 'Max'"
                )
            # Rule 2: step != 0 (Perl:639-641).
            if step is not None and step == 0:
                raise ParameterError(
                    f"{self._module_name}: parameter {name!r}: "
                    f"range rule 'Step' of size zero not allowed"
                )
            # Rule 3: min <= max (Perl:644-653).
            if min is not None and max is not None and min > max:
                raise ParameterError(
                    f"{self._module_name}: parameter {name!r}: "
                    f"range rule 'Min'={min!r} must be less than or equal to 'Max'={max!r}"
                )
            # Rule 4: (max - min) integer multiple of step (Perl:656-670).
            if step is not None and min is not None and max is not None:
                steps = (max - min) / step
                if steps != int(steps):
                    raise ParameterError(
                        f"{self._module_name}: parameter {name!r}: "
                        f"range rule 'Max'={max!r} not an integer number of "
                        f"'Steps'={step!r} away from 'Min'={min!r}"
                    )
        if has_list:
            self._params[name]["range"] = {"list": list_}
        else:
            self._params[name]["range"] = {
                "min": min, "max": max, "step": step,
            }

    def _range_check(self, name: str, value: Any) -> None:
        """Raise ParameterError if value violates the param's range."""
        rng = self._params.get(name, {}).get("range")
        if rng is None or value is None:
            return
        if "list" in rng:
            if value not in rng["list"]:
                raise ParameterError(
                    f"{self._module_name}: parameter {name!r} value "
                    f"{value!r} not in allowed list {rng['list']!r}"
                )
            return
        lo, hi = rng.get("min"), rng.get("max")
        if lo is not None and value < lo:
            raise ParameterError(
                f"{self._module_name}: parameter {name!r} value "
                f"{value!r} below min {lo!r}"
            )
        if hi is not None and value > hi:
            raise ParameterError(
                f"{self._module_name}: parameter {name!r} value "
                f"{value!r} above max {hi!r}"
            )
        # Rule 5: step grid check (Perl:705-723).
        st = rng.get("step")
        if st is not None:
            if lo is not None:
                anchor_label, anchor_val, diff = "min", lo, value - lo
            else:
                anchor_label, anchor_val, diff = "max", hi, hi - value
            steps = diff / st
            if steps != int(steps):
                raise ParameterError(
                    f"{self._module_name}: parameter {name!r} value "
                    f"{value!r} not an integer number of steps={st!r} "
                    f"from {anchor_label}={anchor_val!r}"
                )

    @staticmethod
    def _normalise_opt(opt: str) -> str:
        """Normalise Perl ``Opt`` values: case-insensitive yes/no/try."""
        o = opt.strip().lower()
        if o not in {"yes", "no", "try"}:
            raise ParameterError(
                f"parameter opt={opt!r}: expected one of 'yes', 'no', 'try'"
            )
        return o

    def get_param(self, name: str) -> Any:
        """The value of a parameter the body declared. A name only a parent's
        keyword set is fatal (UniqueModule.pm:2296)."""
        if name not in self._params:
            raise ParameterError(
                f"Unknown parameter {name!r} on {self._module_name}"
            )
        if not self._params[name]["declared"]:
            raise ParameterError(
                f"{self._module_name}->get_param: Trying to extract the value of "
                f"a parameter that was never explicitly declared. Use "
                f"parameter({name!r}, default) to declare it"
            )
        return self._params[name]["value"]

    def override_param(self, name: str, value: Any) -> None:
        """A parent's keyword value (INHERITANCE priority). An unknown name
        is created undeclared; a forced value is kept (UniqueModule.pm:2406)."""
        self._check_params_open("override_param")
        if name not in self._params:
            self._new_entry(name, value, declared=False)
        if self._params[name]["state"] == STATE_FORCED:
            return
        self._params[name]["value"] = value
        self._params[name]["state"] = STATE_OVERRIDDEN
        self._params[name]["priority"] = int(Priority.INHERITANCE)
        self._range_check(name, value)

    def force_param(self, name: str, value: Any) -> None:
        """Forced override -- pinned, cannot be re-overridden. A second
        force of the same name is fatal (UniqueModule.pm:2443-2452)."""
        self._check_params_open("force_param")
        had_entry = name in self._params
        if not had_entry:
            self._new_entry(name, value, declared=True)
        entry = self._params[name]
        if entry["seen_forced"]:
            raise ParameterError(
                f"{self._module_name}->force_param: Parameter {name} already "
                f"declared/seen at the same priority {Priority.IMMUTABLE.name}"
            )
        if had_entry:
            # The footer and --json-out name the source the force replaced.
            entry["input_source"] = _param_provenance(entry)
        entry["seen_forced"] = True
        entry["declared"] = True
        entry["value"] = value
        entry["state"] = STATE_FORCED
        entry["priority"] = int(Priority.IMMUTABLE)
        self._range_check(name, value)

    def _lock_params(self) -> None:
        """Close the parameter store once the body has run (UniqueModule.pm:1246)
        and warn about every keyword the body never declared (:2183-2189)."""
        self._params_open = False
        for name, entry in self._params.items():
            if not entry["declared"]:
                self.warning(
                    f"Parameter '{name}' was passed to {self.get_instance_path()} "
                    f"but it was never actually declared/used in {self._instance_name}"
                )

    def get_mod_param_list(self) -> Dict[str, Any]:
        """Return ``{name: value}`` for all parameters (Perl :2691)."""
        return {k: v["value"] for k, v in self._params.items()}

    def list_params(self) -> List[str]:
        """Return a sorted list of parameter names.

        Distinct from :meth:`get_mod_param_list` (which keeps the
        ``{name: value}`` dict form). Mirrors Perl ``list_params``
        (UniqueModule.pm:515).
        """
        return sorted(self._params.keys())

    def exists_param(self, name: str) -> bool:
        """True iff the body declared ``name`` (Perl ``exists_param``,
        UniqueModule.pm:496: a parent's keyword alone does not count)."""
        return name in self._params and self._params[name]["declared"]

    def get_top_param(self, name: str) -> Any:
        """Return the value of parameter ``name`` on the top module.

        Mirrors Perl ``get_top_param`` (UniqueModule.pm:550).
        """
        return self.get_top().get_param(name)

    # ----------------------------------------------------------- hierarchy
    def _scoped_subtree_signature(
        self, child_path: tuple[str, ...]
    ) -> tuple:
        """Return a hashable signature of every path-addressed value (``.cfg``,
        JSON, command line) whose instance path is ``child_path`` or below it.

        Used as a dedup discriminator: two instances at different paths
        share a unique module only if the same values apply to both, on the
        instance itself or on a descendant. The instance resolves its own
        values in ``parameter()``, after the pre-key is formed, so without
        this two instances with different scoped values would collapse onto
        one cached unique module.
        """
        cfg = self._manager.cfg_handler
        if cfg is None:
            return ()
        # Relative to child_path so two instances at different paths but
        # with structurally-identical subtree overrides still dedup.
        rel = cfg.scoped_entries_below(child_path)
        return tuple(sorted(rel, key=lambda t: (t[0], t[1])))

    def _named_params(self, inst_name: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """The parameters that name a ``unique_inst_param`` module and key an
        ``ununique_inst`` registry entry: the ``.cfg`` and command-line values
        addressed to the instance's own path, the parent's keywords on top.
        They are not stored on the child, which resolves its own values."""
        cfg = self._manager.cfg_handler
        child_path = self._instance_path_segments() + (inst_name,)
        merged = {} if cfg is None else cfg.scoped_overrides_for(child_path)
        merged.update(params)
        return merged

    def _guard_new_instance_name(self, inst_name: str, api: str) -> None:
        """Raise if ``inst_name`` is already registered under this parent.

        Called at entry to each instantiation API before any child is
        created. The transient-overwrite path inside ``unique_inst``
        (post-elaboration dedup via ``_clone_from_cached``) must NOT call
        this guard; only the public entry points do.

        Mirrors Perl ``UniqueModule.pm:1158`` and siblings.
        """
        if inst_name in self._sub_instances:
            raise ElaborationError(
                f"{api}: Instance -->{inst_name}<-- already exists in module "
                f"{self.get_instance_path()}"
            )

    def unique_inst(
        self, module_cls, inst_name: str, **params: Any
    ) -> "UniqueModule":
        """Instantiate ``module_cls`` with parameter-based dedup.

        ``module_cls`` may be a class object or a string naming a module
        class to be looked up via the Manager's generated-module registry
        (string form is what user .vpy code typically uses).

        Mirrors UniqueModule.pm:1060-1340, key cache check at ~:1218.
        Two-stage dedup: fast pre-elaboration check on explicit overrides,
        then a post-elaboration check on final parameter values so
        defaults-vs-explicit-equal-value calls collapse onto one module.
        """
        if isinstance(module_cls, str):
            module_cls = self._manager.resolve_module_class(module_cls)

        self._guard_new_instance_name(inst_name, "unique_inst")

        eff_pre = dict(params)
        child_path = self._instance_path_segments() + (inst_name,)
        subtree_sig = self._scoped_subtree_signature(child_path)
        sig_pre = hashing.dedup_signature(module_cls.__name__, eff_pre)
        subtree_tag = _subtree_tag(subtree_sig)
        pre_key = f"{module_cls.__name__}::{sig_pre}{subtree_tag}"

        # An object keyword (see hashing._canonical) may change between calls.
        cache_enabled = not self._manager.no_module_cache and sig_pre is not None
        if cache_enabled and pre_key in cache.MODULE_CACHE:
            existing = cache.MODULE_CACHE[pre_key]
            return self._clone_from_cached(existing, inst_name)

        child = module_cls._new_as_son(self)
        child._instance_name = inst_name
        for k, v in eff_pre.items():
            child.override_param(k, v)

        n = cache.next_derivation(module_cls.__name__)
        unique_name = f"{module_cls.__name__}_unq{n}"
        child._unique_module_name = unique_name

        # Transient: post-dedup may discard `child` and overwrite this slot;
        # safe only because elaboration is single-threaded.
        self._sub_instances[inst_name] = child

        try:
            if cache_enabled:
                # Journal cache writes so post-dedup rollback is O(writes), not O(cache).
                with cache.journaled() as journal:
                    self._execute_child(child)

                    eff_post = child.get_mod_param_list()
                    sig_post = hashing.dedup_signature(module_cls.__name__, eff_post)
                    post_key = (
                        f"{module_cls.__name__}::post::{sig_post}{subtree_tag}"
                    )

                    if sig_post is not None and post_key in cache.MODULE_CACHE:
                        existing = cache.MODULE_CACHE[post_key]
                        cache.rollback_journal(*journal)
                        # Reclaim the wasted _unqN only if no nested unique_inst
                        # bumped the counter past it.
                        if cache.MODULE_NAME_NUM_DERIVS.get(module_cls.__name__) == n:
                            cache.MODULE_NAME_NUM_DERIVS[module_cls.__name__] = n - 1
                        cache.MODULE_CACHE[pre_key] = existing
                        return self._clone_from_cached(existing, inst_name)

                    # Equal keywords and path-addressed values justify a pre-key
                    # hit even when a body default is an object.
                    cache.MODULE_CACHE[pre_key] = child
                    if sig_post is not None:
                        cache.MODULE_CACHE[post_key] = child
            else:
                self._execute_child(child)
        except Exception:
            if self._sub_instances.get(inst_name) is child:
                del self._sub_instances[inst_name]
            raise

        cache.register(unique_name, child)
        return child

    def _clone_from_cached(
        self, existing: "UniqueModule", inst_name: str
    ) -> "UniqueModule":
        """Return a clone of an already-elaborated module under ``inst_name``."""
        cfg = self._manager.cfg_handler
        if cfg is not None:
            cfg.mirror_reads(
                existing._instance_path_segments(),
                self._instance_path_segments() + (inst_name,),
            )
        clone = type(existing)._new_as_clone(existing, self)
        clone._instance_name = inst_name
        self._sub_instances[inst_name] = clone
        return clone

    def unique_inst_param(
        self, module_cls, inst_name: str, **params: Any
    ) -> "UniqueModule":
        """Like :meth:`unique_inst` but unique name encodes the params."""
        if isinstance(module_cls, str):
            module_cls = self._manager.resolve_module_class(module_cls)

        self._guard_new_instance_name(inst_name, "unique_inst_param")

        cfg = self._manager.cfg_handler
        eff = self._named_params(inst_name, params)
        child_path = self._instance_path_segments() + (inst_name,)
        subtree_sig = self._scoped_subtree_signature(child_path)
        # A named .cfg or scoped command-line value may be outranked by a JSON or global
        # command-line value, including JSON above a configure(priority=N) value below it:
        # the name shows the value the child reads. A source that names no pair here adds
        # none, which keeps the name as before.
        if cfg is not None:
            for name in eff.keys() - params.keys():
                eff[name] = cfg.peek_configuration(name, instance_path=child_path)[0]
        subtree_tag = _subtree_tag(subtree_sig)
        sig = hashing.sha256_param_signature(module_cls.__name__, eff)
        cache_key = f"{module_cls.__name__}::param::{sig}{subtree_tag}"
        # A value with no content form (an object, a cycle, a value nested too deep) names no
        # module that a second call may share, as in unique_inst.
        opaque = hashing.dedup_signature(module_cls.__name__, eff) is None

        cache_enabled = not self._manager.no_module_cache and not opaque
        if cache_enabled and cache_key in cache.MODULE_CACHE:
            return self._clone_from_cached(cache.MODULE_CACHE[cache_key], inst_name)

        child = module_cls._new_as_son(self)
        child._instance_name = inst_name
        for k, v in params.items():
            child.override_param(k, v)

        # Non-scalar values collapse to a short hash to keep the emitted name a legal identifier.
        # Separator between key and value mirrors Perl _${abbrev}_${val} (UniqueModule.pm:2718).
        def _safe_pair(k: str, v: Any) -> str:
            raw = f"{k}_{v}"
            if re.fullmatch(r"\w+", raw):
                return raw
            digest = hashing.sha256_param_signature("", {k: v})[:8]
            return f"{k}_{digest}"

        suffix = "_".join(_safe_pair(k, eff[k]) for k in sorted(eff))
        unique_name = (
            f"{module_cls.__name__}_{suffix}" if suffix else module_cls.__name__
        )
        if subtree_sig or opaque:
            # On an override path the param suffix alone is ambiguous: two
            # same-param parents whose descendants carry different scoped
            # overrides must emit distinct files (Perl gen_override_path_ext,
            # UniqueModule.pm:1431/:2789 -- counter shared with unique_inst).
            unique_name += f"_unq{cache.next_derivation(module_cls.__name__)}"
        child._unique_module_name = unique_name

        self._sub_instances[inst_name] = child
        try:
            self._execute_child(child)
        except Exception:
            if self._sub_instances.get(inst_name) is child:
                del self._sub_instances[inst_name]
            raise

        # Cache after execute() so a raising .vpy body doesn't poison it.
        if cache_enabled:
            cache.MODULE_CACHE[cache_key] = child
        cache.register(unique_name, child)
        return child

    def clone_inst(
        self, src_inst: "UniqueModule | str", new_name: str
    ) -> "UniqueModule":
        """Duplicate ``src_inst`` (an instance, or its dotted instance path)
        under ``new_name``.

        Mirrors Perl ``clone_inst`` (UniqueModule.pm:1480): a clone is an
        instance-level alias only — same ``UniqueModuleName`` as the source,
        new ``InstanceName`` — and emits **no** additional Verilog file.
        The parent module's instantiation references the source's unique
        module name with the clone's instance name as the instance label.

        Mirrors the Perl antecessor-cycle guard (UniqueModule.pm:1521):
        if the source's ``UniqueModuleName`` matches ``self`` or any
        ancestor, raise rather than silently building a self-referential
        hierarchy.
        """
        self._guard_new_instance_name(new_name, "clone_inst")
        src_inst = self.get_instance_obj(src_inst)

        src_uname = src_inst._unique_module_name
        ancestor: Optional[UniqueModule] = self
        while ancestor is not None:
            if ancestor._unique_module_name == src_uname:
                raise ElaborationError(
                    f"{new_name}: Instance {self.get_instance_path()}: "
                    f"is trying to instantiate a clone of itself or its "
                    f"antecessor ({ancestor.get_instance_path()}) !"
                )
            ancestor = ancestor._parent
        child = type(src_inst)._new_as_clone(src_inst, self)
        child._instance_name = new_name
        self._sub_instances[new_name] = child
        return child

    def ununique_inst(
        self, module_cls, inst_name: str, **params: Any
    ) -> "UniqueModule":
        """Instantiate without uniquification: emit the module under its
        bare base name (no ``_unqN`` suffix).

        Mirrors Perl ``ununique_inst`` (UniqueModule.pm:1545): the whole
        point of this entry point is to keep the emitted file findable
        under the base name (typical use case: an ``analog`` module to be
        replaced by a hand-written macro at PNR).

        Second call with the **same** base name:
          - identical resolved params and identical scoped-subtree
            signature -> alias the previously elaborated instance under
            the new ``inst_name`` (Perl uses the same file).
          - differing resolved params, same subtree signature -> raise
            ``ElaborationError`` with a Perl-style message and both param
            dicts (the on-disk filename is global, so two distinct
            elaborations can't both keep the bare name).
          - differing subtree signatures -> re-elaborate under a temp name
            and compare the generated body (blank lines and comments
            ignored) against the previous generation; identical bodies
            reuse the previous file, divergence raises
            ``ElaborationError`` (mirrors Perl's optimistic-reuse guard at
            UniqueModule.pm:1642 and the compare/rename at :1674-1700).
        """
        if isinstance(module_cls, str):
            module_cls = self._manager.resolve_module_class(module_cls)

        self._guard_new_instance_name(inst_name, "ununique_inst")

        eff = self._named_params(inst_name, params)
        base_name = module_cls.__name__
        child_path = self._instance_path_segments() + (inst_name,)
        subtree_sig = self._scoped_subtree_signature(child_path)

        # --no-module-cache forces a fresh elaboration here as well.
        existing = (
            None if self._manager.no_module_cache
            else cache.UNUNIQUE_REGISTRY.get(base_name)
        )
        if existing is not None:
            if subtree_sig != existing["subtree_sig"]:
                # Differing descendant scoped overrides: optimistic reuse
                # is unsafe -- re-elaborate and compare generated bodies.
                return self._reelaborate_ununique(
                    module_cls, inst_name, params, base_name
                )
            if eff == existing["params"]:
                # Identical params: alias the previously emitted module.
                return self._clone_from_cached(existing["instance"], inst_name)
            raise ElaborationError(
                f"ununique_inst: Will generate two different UN-uniquified "
                f"{base_name} modules! "
                f"First call params: {existing['params']!r}; "
                f"second call params: {eff!r}"
            )

        child = module_cls._new_as_son(self)
        child._instance_name = inst_name
        for k, v in params.items():
            child.override_param(k, v)
        # Bare base name (no _unqN) so synthesis tools find the file.
        child._unique_module_name = base_name

        self._sub_instances[inst_name] = child
        try:
            self._execute_child(child)
        except Exception:
            if self._sub_instances.get(inst_name) is child:
                del self._sub_instances[inst_name]
            raise
        # After execute() so a raising body doesn't poison the caches.
        cache.register(base_name, child)
        cache.UNUNIQUE_REGISTRY[base_name] = {
            "instance": child,
            "params": dict(eff),
            "subtree_sig": subtree_sig,
        }
        return child

    def _reelaborate_ununique(
        self,
        module_cls,
        inst_name: str,
        params: Dict[str, Any],
        base_name: str,
    ) -> "UniqueModule":
        """Second ``ununique_inst`` for ``base_name`` on a different
        override path: re-elaborate under a temp name and compare with the
        previous UN-uniquified generation (Perl UniqueModule.pm:1613-1700).
        """
        child = module_cls._new_as_son(self)
        child._instance_name = inst_name
        for k, v in params.items():
            child.override_param(k, v)
        # Perl uses base_tmp<rand(10000)>; a namespaced derivation counter
        # keeps temp names deterministic without disturbing the _unqN
        # numbering for base_name.
        n = cache.next_derivation(f"{base_name}::ununq_tmp")
        tmp_name = f"{base_name}_tmp{n}"
        child._unique_module_name = tmp_name
        child._comparison_run = True
        self._sub_instances[inst_name] = child
        try:
            self._execute_child(child)
        except Exception:
            if self._sub_instances.get(inst_name) is child:
                del self._sub_instances[inst_name]
            raise

        suffix = type(child)._OUTPUT_SUFFIX
        tmp_file = f"{tmp_name}{suffix}"
        base_file = f"{base_name}{suffix}"
        if not self._compare_generated_files(
            tmp_file, base_file, {tmp_name: base_name},
            child._comment_style(),
        ):
            # Keep tmp_file in OUTFILE_CONTENT_CACHE so the user can diff
            # the two generations (Perl :1685 keeps the temp file too).
            raise ElaborationError(
                f"ununique_inst: Newly generated UN-uniquified {base_name} "
                f"does not match previous UN-uniquified generation! "
                f"Compare {tmp_file} and previously generated {base_file}"
            )
        # Bodies match: drop the temp entry and point the child at the
        # previously created module/file (Perl :1692-1700). Must be `del`,
        # not .pop() -- only __setitem__/__delitem__ are journaled for the
        # nested-inside-unique_inst case.
        del cache.OUTFILE_CONTENT_CACHE[tmp_file]
        # The temp run's own side files may carry the temp name; the first generation's stand.
        here = child.get_instance_path()
        for name in [n for n, e in cache.SIDE_FILES.items() if e["writer"] == here]:
            del cache.OUTFILE_CONTENT_CACHE[name]
            del cache.SIDE_FILES[name]
        first = cache.UNUNIQUE_REGISTRY[base_name]["instance"]
        child._side_files = list(first._side_files)
        child._synonyms = list(first._synonyms)
        child._comparison_run = False
        child._unique_module_name = base_name
        child._outfile_name = base_file
        return child

    def _compare_generated_files(
        self, file_a: str, file_b: str, name_map: Dict[str, str],
        style: Union[str, Tuple[str, str]],
    ) -> bool:
        """Structural equality of two cached generated files.

        Port of Perl ``compare_generated_files`` (UniqueModule.pm:3130):
        line-by-line comparison ignoring blank lines and comments, with a
        word-boundary ``name_map`` applied to ``file_a`` (temp -> base
        module names). ``file_b`` missing from the cache means its
        generation is still in flight (recursion) -> no match. ``style`` is
        the comment style of the two files (see ``_comment_style``).
        """
        if file_a not in cache.OUTFILE_CONTENT_CACHE:
            raise ElaborationError(
                f"compare_generated_files: can't find {file_a} in the "
                f"output cache"
            )
        if file_b not in cache.OUTFILE_CONTENT_CACHE:
            return False
        lines_a = _comparable_lines(cache.OUTFILE_CONTENT_CACHE[file_a], style)
        lines_b = _comparable_lines(cache.OUTFILE_CONTENT_CACHE[file_b], style)
        for key in sorted(name_map):
            pat = re.compile(rf"(^|(?<=\W)){re.escape(key)}(?=\W|$)")
            lines_a = [pat.sub(name_map[key], ln) for ln in lines_a]
        return lines_a == lines_b

    def generate(self, module_cls, inst_name: str, **params: Any) -> "UniqueModule":
        """Perl-compat shortcut: dispatch to unique_inst or unique_inst_param.

        Selection follows the active ConfigHandler's ``unq_style``
        (set via the ``-unqstyle`` CLI flag, default ``'numeric'``).
        Mirrors Perl ``generate`` (UniqueModule.pm:1846).
        """
        cfg = self._manager.cfg_handler
        style = cfg.unq_style if cfg is not None else "numeric"
        if style == "param":
            return self.unique_inst_param(module_cls, inst_name, **params)
        return self.unique_inst(module_cls, inst_name, **params)

    def generate_w_name(
        self,
        base_module_name: str,
        gen_module_name: str,
        inst_name: str,
        **params: Any,
    ) -> "UniqueModule":
        """Create an instance using a freshly-named module class.

        Faithful port of Perl ``generate_w_name`` (UniqueModule.pm:1940):
        registers ``gen_module_name`` as a class-level synonym of
        ``base_module_name``, then calls :meth:`ununique_inst` so the
        emitted module's unique name is derived from the new name rather
        than the original base.
        """
        gen_cls = self._manager.synonym_class(base_module_name, gen_module_name)
        return self.ununique_inst(gen_cls, inst_name, **params)

    def register_extension(
        self,
        in_ext: str,
        out_ext: str,
        *,
        listed: bool = True,
        comment: Optional[str] = None,
    ) -> None:
        """Map template extension ``in_ext`` to ``out_ext`` for later ``generate`` calls.

        ``listed=False`` keeps the outputs of that extension out of every file list.
        ``comment`` is their comment prefix. Conflicts with an existing mapping raise.
        """
        try:
            self._manager.extensions.register(in_ext, out_ext, listed=listed, comment=comment)
        except ValueError as exc:
            raise ElaborationError(f"register_extension: {exc}") from exc

    def write_side_file(self, name: str, text: str, *, listed: bool = True) -> None:
        """Write ``text`` as the file ``name`` beside this module's output.

        ``name`` is a bare file name with an extension. Two instances may write the same name
        only with equal text and equal ``listed``. ``listed=False`` keeps it out of file lists.
        """
        if not name or name != os.path.basename(name) or not os.path.splitext(name)[1]:
            raise ElaborationError(
                f"write_side_file: {name!r} must be a bare file name with an extension"
            )
        if not isinstance(text, str):
            raise ElaborationError(
                f"write_side_file: text of {name!r} must be a str, not {type(text).__name__}"
            )
        here = self.get_instance_path()
        if self._output_final:
            raise ElaborationError(
                f"write_side_file: {here} has finished elaborating; call write_side_file "
                f"from that instance's own template"
            )
        entry = cache.SIDE_FILES.get(name)
        if entry is None:
            if name in cache.OUTFILE_CONTENT_CACHE:
                owner = cache.MODULE_CACHE.get(os.path.splitext(name)[0])
                by = f" of {owner.get_instance_path()}" if owner is not None else ""
                raise ElaborationError(
                    f"write_side_file: {name!r} written by {here} is already a template "
                    f"output{by}"
                )
            cache.OUTFILE_CONTENT_CACHE[name] = text
            cache.SIDE_FILES[name] = {"writer": here, "listed": listed}
        else:
            if cache.OUTFILE_CONTENT_CACHE[name] != text:
                raise ElaborationError(
                    f"write_side_file: {name!r} written with different text by "
                    f"{entry['writer']} and {here}"
                )
            if entry["listed"] != listed:
                raise ElaborationError(
                    f"write_side_file: {name!r} written with different listed flags by "
                    f"{entry['writer']} and {here}"
                )
        if name not in self._side_files:
            self._side_files.append(name)

    def add_depend(self, path: str) -> None:
        """Name a file this template read as a prerequisite in the ``.depend`` file."""
        if not isinstance(path, str):
            raise ElaborationError(f"add_depend: path must be a str, not {type(path).__name__}")
        cache.INCLUDED_FILES.append(path)

    def find_file(self, name: str) -> str:
        """Return the absolute path of ``name`` on the search path.

        Searches ``--src-path``, ``--inc-path``, then ``.`` (gvpy: ``--inc-path``, ``.``).
        An absolute ``name`` is returned as given. Writes nothing and adds no prerequisite.
        A miss raises ElaborationError.
        """
        if not isinstance(name, str):
            raise ElaborationError(f"find_file: name must be a str, not {type(name).__name__}")
        try:
            return self._manager.find_file(name)
        except ParseError as exc:
            reason = str(exc).removeprefix("find_file: ")
            raise ElaborationError(f"find_file: {self.get_instance_path()}: {reason}") from exc

    def copy_side_file(
        self, name: str, *, listed: bool = True, edit: Optional[Callable[[str], str]] = None
    ) -> None:
        """Copy the file ``name`` from the search path into the output directory.

        The copy takes the source's base name and the source goes into ``.depend``. ``edit``
        takes the UTF-8 text and returns the text to write, and its exceptions pass through.
        A file that cannot be read or decoded raises ElaborationError, and so does an edited
        copy that would overwrite its source in the output directory.
        """
        path = self.find_file(name)
        try:
            with open(path, encoding="utf-8", newline="") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError) as exc:
            raise ElaborationError(f"copy_side_file: cannot read {path!r}: {exc}") from exc
        self.add_depend(path)
        source = text
        if edit is not None:
            text = edit(text)
        if isinstance(text, str) and text != source:
            src_dir = os.path.realpath(os.path.dirname(path))
            out_dirs = {
                os.path.realpath(d or ".")
                for d in (self._manager.synth_dir, self._manager.verif_dir)
            }
            if src_dir in out_dirs:
                raise ElaborationError(
                    f"copy_side_file: {path!r}: the edited copy would overwrite the source "
                    f"because the source is in the output directory"
                )
        self.write_side_file(os.path.basename(path), text, listed=listed)

    def synonym(self, name: str) -> None:
        """Record an alternate name for this module's generated Verilog.

        A no-op on the temporary instance of an ``ununique_inst`` comparison
        run: the first generation's synonyms stand, and the temporary name
        must not reach a synonym file.
        """
        if self._comparison_run or name in self._synonyms:
            return
        suffix = type(self)._OUTPUT_SUFFIX
        syn_file = f"{name}{suffix}"
        if syn_file in cache.SIDE_FILES:
            raise ElaborationError(
                f"output {syn_file!r} of {self.get_instance_path()} collides with the side "
                f"file of that name written by {cache.SIDE_FILES[syn_file]['writer']}"
            )
        self._synonyms.append(name)
        cache.register(name, self)

        src_file = f"{self._unique_module_name}{suffix}"
        if src_file in cache.OUTFILE_CONTENT_CACHE:
            cache.OUTFILE_CONTENT_CACHE[syn_file] = cache.OUTFILE_CONTENT_CACHE[src_file]

    def get_synonyms(self) -> List[str]:
        """Return a shallow copy of the synonym names registered on this module.

        Synonyms are alternate names under which the module's emitted Verilog
        is also registered in :data:`cache.OUTFILE_CONTENT_CACHE`. Use this
        accessor in tests instead of touching ``_synonyms`` directly.
        """
        return list(self._synonyms)

    # ----------------------------------------------------------- name/path
    def get_module_name(self) -> str:
        """The emitted (unique) module name, as Perl's ``get_module_name``."""
        return self._unique_module_name

    def get_unique_module_name(self) -> str:
        return self._unique_module_name

    def get_base_name(self) -> str:
        return self._module_name

    def get_instance_name(self) -> str:
        return self._instance_name

    # Short aliases mirroring Genesis2's exported user API.
    #
    # Each property returns a :class:`StrCallable` (str subclass whose
    # ``__call__`` returns self) so both attribute form (``obj.mname``)
    # and method-call form (``obj.mname()``) work on instances, matching
    # Perl's ``$obj->mname()`` and bare ``mname`` usage uniformly. The
    # bare-name forms inside .vpy bodies already used StrCallable via the
    # emitter prelude; Cluster F closes the gap on instances.
    @property
    def mname(self) -> "StrCallable":
        from .template.runtime import StrCallable
        return StrCallable(self._unique_module_name)

    @property
    def iname(self) -> "StrCallable":
        from .template.runtime import StrCallable
        return StrCallable(self._instance_name)

    @property
    def bname(self) -> "StrCallable":
        from .template.runtime import StrCallable
        return StrCallable(self._module_name)

    @property
    def sname(self) -> "StrCallable":
        """Source template name (pre-uniquification, pre-synonym).

        Mirrors Perl ``get_source_name`` (UniqueModule.pm:377): returns
        ``_synonym_for`` if the class was built by
        :meth:`Manager.synonym_class`; otherwise the base module name.
        """
        from .template.runtime import StrCallable
        return StrCallable(
            getattr(type(self), "_synonym_for", None) or self._module_name
        )

    def instantiate(self, **ports: Any) -> str:
        """Return a Verilog instance fragment: ``MName inst (.p(v), ...)``.

        With no port kwargs, returns ``MName inst`` so the user can supply
        the port list separately in the surrounding template text.
        """
        head = f"{self._unique_module_name} {self._instance_name}"
        if not ports:
            return head
        port_lines = ",\n  ".join(f".{k}({v})" for k, v in ports.items())
        return f"{head} (\n  {port_lines}\n)"

    def _instance_path_segments(self) -> tuple[str, ...]:
        """Return the full instance path as a tuple of segment names,
        from root to self. Used for hierarchical config lookups.
        """
        chain: List[str] = []
        node: Optional[UniqueModule] = self
        while node is not None:
            chain.append(node._instance_name)
            node = node._parent
        return tuple(reversed(chain))

    def get_instance_path(self) -> str:
        """Root-to-self instance names joined with ``.``, the form
        ``get_instance_obj`` and the config overrides take (UniqueModule.pm:1070)."""
        return ".".join(self._instance_path_segments())

    # ------------------------------------------------- sub-instance navigation
    def get_subinst(self, name: str) -> "UniqueModule":
        """Return the sub-instance named ``name``; raise if absent.

        Mirrors Perl ``get_subinst`` (UniqueModule.pm:760).
        """
        inst = self._sub_instances.get(name)
        if inst is None:
            raise ElaborationError(
                f"{self._module_name}->get_subinst: "
                f"Could not find subinst {name!r}"
            )
        return inst

    def exists_subinst(self, name: str) -> bool:
        """Return True iff a sub-instance named ``name`` exists.

        Mirrors Perl ``exists_subinst`` (UniqueModule.pm:780).
        """
        return name in self._sub_instances

    def get_subinst_array(self, pattern: str = "") -> List["UniqueModule"]:
        """Return sub-instances whose instance names match ``pattern``.

        Empty pattern matches all. Pattern is a Python regex (``re.search``
        semantics; differs from Perl regex dialect for advanced features).
        Order follows insertion (mirrors Perl ``SubInstanceList`` order;
        UniqueModule.pm:932).
        """
        out: List[UniqueModule] = []
        for name, inst in self._sub_instances.items():
            if not pattern or re.search(pattern, name):
                out.append(inst)
        return out

    def get_instance_obj(
        self, inst: "str | UniqueModule"
    ) -> "UniqueModule":
        """Resolve ``inst`` to a :class:`UniqueModule`.

        - A :class:`UniqueModule` passes through unchanged.
        - A dotted path ``"top.a.b"`` is walked from the top instance.

        Mirrors Perl ``get_instance_obj`` (UniqueModule.pm:1087); the path
        is what ``get_instance_path()`` returns.
        """
        if isinstance(inst, UniqueModule):
            return inst
        if not isinstance(inst, str):
            raise ElaborationError(
                f"{self._module_name}->get_instance_obj: "
                f"expected str or UniqueModule, got {type(inst).__name__}"
            )
        top = self.get_top()
        top_name = top.get_instance_name()
        if not re.fullmatch(rf"{re.escape(top_name)}(\.\w+)*", inst):
            raise ElaborationError(
                f"{self._module_name}->get_instance_obj: "
                f"{inst!r} is not a legal instance path under {top_name!r}"
            )
        stripped = re.sub(rf"^{re.escape(top_name)}\.?", "", inst)
        node: UniqueModule = top
        for tok in (stripped.split(".") if stripped else []):
            if tok not in node._sub_instances:
                raise ElaborationError(
                    f"{self._module_name}->get_instance_obj: "
                    f"cannot find subinst {tok!r} of {inst!r}"
                )
            node = node._sub_instances[tok]
        return node

    def search_subinst(
        self,
        *,
        start_from: "UniqueModule | str | None" = None,
        depth: int = 10000,
        reverse: bool = False,
        path_regex: Optional[str] = None,
        iname_regex: Optional[str] = None,
        mname_regex: Optional[str] = None,
        bname_regex: Optional[str] = None,
        sname_regex: Optional[str] = None,
        has_param_regex: "str | List[str] | None" = None,
        apply_map: Any = None,
    ) -> List["UniqueModule"]:
        """DFS the elaborated hierarchy from ``start_from`` (default: top)
        and filter results by the supplied regex filters and predicate.

        All regex filters AND-compose. An empty-string regex matches
        everything. ``apply_map`` is a callable applied last; instances
        for which it returns falsy are dropped.

        Mirrors Perl ``search_subinst`` (UniqueModule.pm:797). The kwarg
        names are snake_case (Perl wiki uses CamelCase: ``PathRegex``,
        ``INameRegex``, etc.); translate at the call site.
        """
        start = (
            self.get_instance_obj(start_from)
            if start_from is not None
            else self.get_top()
        )

        results: List[UniqueModule] = []

        def _dfs(node: "UniqueModule", d: int) -> None:
            if d >= 0 and not reverse:
                results.append(node)
            if d >= 1:
                for child in node._sub_instances.values():
                    _dfs(child, d - 1)
            if d >= 0 and reverse:
                results.append(node)

        _dfs(start, depth)

        def _match(regex: Optional[str], value: str) -> bool:
            return regex is None or regex == "" or re.search(regex, value) is not None

        def _has_param(node: "UniqueModule", patterns) -> bool:
            params = node.get_mod_param_list()
            pats = patterns if isinstance(patterns, list) else [patterns]
            for p in pats:
                if p == "":
                    continue
                if not any(re.search(p, pname) for pname in params):
                    return False
            return True

        filtered: List[UniqueModule] = []
        for n in results:
            if not _match(path_regex, n.get_instance_path()):
                continue
            if not _match(iname_regex, str(n.iname)):
                continue
            if not _match(mname_regex, str(n.mname)):
                continue
            if not _match(bname_regex, str(n.bname)):
                continue
            if not _match(sname_regex, str(n.sname)):
                continue
            if has_param_regex is not None and not _has_param(n, has_param_regex):
                continue
            if apply_map is not None and not apply_map(n):
                continue
            filtered.append(n)
        return filtered

    # ----------------------------------------------------- product-list DFS
    def get_prod_list_insts(
        self, synth_top: Optional[str]
    ) -> List[Tuple["UniqueModule", bool]]:
        """DFS the elaborated subinstance tree; return ``(inst, is_synth)``
        pairs in Perl ``UniqueModule.pm::_get_prod_list_insts`` order.

        ``synth_top`` is the **dotted** instance path that bounds the
        synth cone (``None`` matches Perl ``SynthTop=undef`` -> every
        instance is verif).  An instance is synth iff its dotted path
        equals ``synth_top`` or starts with ``synth_top + "."``.  The
        traversal yields each ``(outfile_name, is_synth)`` pair at most
        once: this is what lets Manager promote a file seen on both
        sides to ``synth_and_verif``.
        """
        results: List[Tuple[UniqueModule, bool]] = []
        synth_files: set[str] = set()
        verif_files: set[str] = set()
        self._collect_prod_list(results, synth_files, verif_files, "", synth_top)
        return results

    def _collect_prod_list(
        self,
        results: List[Tuple["UniqueModule", bool]],
        synth_files: set,
        verif_files: set,
        path: str,
        synth_top: Optional[str],
    ) -> None:
        if synth_top is not None:
            if self._parent is not None:
                path = f"{path}.{self._instance_name}" if path else self._instance_name
            else:
                path = self._instance_name

        is_synth = synth_top is not None and (
            path == synth_top or path.startswith(synth_top + ".")
        )
        # On the path leading down to synth_top from above (so a verif
        # parent of a synth descendant is still walked into).
        on_synth_path = synth_top is not None and (
            is_synth or synth_top.startswith(path + ".")
        )

        fname = self._outfile_name
        if fname is not None:
            # Skipping the recursion is safe because shared `fname` implies
            # shared `_sub_instances` (clones via `_new_as_clone`).
            if is_synth and fname in synth_files:
                return
            if (not is_synth) and fname in verif_files and not on_synth_path:
                return
            if is_synth:
                synth_files.add(fname)
            else:
                verif_files.add(fname)

        for sub in self._sub_instances.values():
            sub._collect_prod_list(results, synth_files, verif_files, path, synth_top)

        results.append((self, is_synth))

    def get_parent(self) -> "UniqueModule | None":
        return self._parent

    def get_top(self) -> "UniqueModule":
        node: UniqueModule = self
        while node._parent is not None:
            node = node._parent
        return node

    # ----------------------------------------------------------- diagnostics
    def to_string(self, *args: Any) -> str:
        """Serialise one or more structures to a printable string.

        Mirrors Perl ``to_string`` (UniqueModule.pm:2911). Uses
        :func:`pprint.pformat` per argument; not a byte-for-byte port
        of Perl's ``CfgHandler::PrintToString`` but covers the
        documented "debug-print arbitrary structures" use case.
        """
        if not args:
            raise ParameterError(
                f"{self._module_name}->to_string: "
                f"expected at least one argument"
            )
        return "\n".join(pprint.pformat(a) for a in args)

    def error(self, msg: str) -> None:
        """Raise a fatal error tagged with this module's identity.

        Mirrors Perl ``$self->error(msg)`` / bare ``error(msg)`` in `.vpy`
        bodies (UniqueModule.pm:2803): the user's message is prefixed with
        the current module and instance path so the failure points at the
        source of the elaboration error.
        """
        reporting.error(
            f"{self._module_name}@{self.get_instance_path()}: {msg}",
            fatal=True,
        )

    def warning(self, msg: str) -> None:
        """Emit a non-fatal warning tagged with this module's identity.

        Mirrors Perl ``$self->warning(msg)`` / bare ``warning(msg)``
        (UniqueModule.pm:2863).
        """
        reporting.warning(
            f"{self._module_name}@{self.get_instance_path()}: {msg}"
        )

    # ----------------------------------------------------------- emission
    def emit(self, text: str) -> None:
        if self._outfile_handle is None:
            self._outfile_handle = io.StringIO()
        self._outfile_handle.write(text + "\n")

    def _comment_style(self) -> Union[str, Tuple[str, str]]:
        """Comment style of this module's output file.

        The extension registry's comment for ``_INPUT_EXT`` when it has
        one, else ``manager.output_comment``, else ``"//"``.
        """
        registry = getattr(self._manager, "extensions", None)
        if registry is not None and type(self)._INPUT_EXT is not None:
            comment = registry.comment(type(self)._INPUT_EXT)
            if comment is not None:
                return comment
        return getattr(self._manager, "output_comment", "//")

    def _comment_budget(self) -> int:
        """Width left for a comment block's payload after its prefix."""
        style = self._comment_style()
        prefix = 1 if isinstance(style, tuple) else len(style) + 1
        return _COMMENT_LINE_WIDTH - prefix

    def _emit_comment_block(self, lines: List[str]) -> None:
        """Emit ``lines`` as one comment block in the :meth:`_comment_style` style.

        A ``str`` style prefixes every line; an ``(open, close)`` tuple emits
        the delimiters on their own whole lines with the payload indented one
        space. Both shapes are required by :func:`_comparable_lines`, which
        strips comments for structural diffing and keys on whole-line
        delimiters.
        """
        style = self._comment_style()
        if isinstance(style, tuple):
            open_d, close_d = style
            self.emit(open_d)
            for ln in lines:
                self.emit(f" {ln}")
            self.emit(close_d)
        else:
            for ln in lines:
                self.emit(f"{style} {ln}")

    def emit_param_footer(self) -> None:
        """Append a resolved-parameter provenance block after the module body.

        No-op when ``manager.param_footer`` is off (``--no-param-footer``) or
        this module has no parameter. Called from the tail of every
        generated ``execute()`` (``template/emitter.CLASS_BODY_TAIL``) after
        the user body and before the final ``_flush_outfile()``, so the block
        lands at the end of the file, past ``endmodule``. Unlike the
        ``to_verilog`` banner -- written before the body runs -- it sees the
        fully resolved parameter set.

        The flag is read off the manager at runtime rather than baked into the
        generated ``.py`` so that a ``--gen-only`` rerun against a stale
        ``raw_dir`` honours the flag it was given, not the one that produced
        the intermediate.

        The rendered lines deliberately separate name from value with ``:``,
        not ``=``: ``tests/_parity_normalize.py`` scans generated files for
        ``// NAME = value`` banner rows, and its window is unbounded on files
        with no ``module`` keyword.
        """
        if not getattr(self._manager, "param_footer", True):
            return
        if not self._params:
            return
        names = sorted(self._params)
        vals = {n: repr(_shown_value(self._params[n]["value"])) for n in names}
        name_w = max(len(n) for n in names)
        # Cap the value column: one long repr (a list or dict parameter) would
        # otherwise pad every other row out to its width.
        val_w = min(max(len(v) for v in vals.values()), _PARAM_FOOTER_VALUE_WIDTH)
        prov = {n: _param_provenance(self._params[n]) for n in names}
        indent = len(f"  {'':<{name_w}} : ")
        # Reserve the provenance column off the whole table, not per row, so
        # every value wraps at the same margin.
        suffix_w = max(len(p) for p in prov.values()) + len("  <- ")
        budget = self._comment_budget() - suffix_w
        # Short values are padded to the value column, so it must fit the budget too.
        val_w = max(1, min(val_w, budget - indent))
        lines = ["Genesis-Py resolved parameter sources:"]
        for n in names:
            rows = _value_lines(self._params[n]["value"], indent, budget)
            rows[0] = f"  {n:<{name_w}} : {rows[0]}"
            # Provenance trails the last row, so a wrapped value keeps the
            # whole table in one provenance column.
            rows[-1] = f"{rows[-1]:<{indent + val_w}}  <- {prov[n]}"
            lines += rows
        self._emit_comment_block(lines)

    def to_verilog(self, infile: Optional[str] = None) -> None:
        """Emit a comment banner + parameter table (parity with :2927).

        Style comes from :meth:`_comment_style` via :meth:`_emit_comment_block`.
        """
        lines = [
            f"Genesis-Py generated module: {self._unique_module_name}",
            f"Source class: {self._module_name}",
        ]
        if infile is not None:
            lines.append(f"Source file: {infile}")
        if self._params:
            budget = self._comment_budget()
            lines.append("Parameters:")
            for k in sorted(self._params):
                prefix = f"  {k} = "
                value = _value_lines(self._params[k]["value"], len(prefix), budget)
                lines.append(prefix + value[0])
                lines += value[1:]
        self._emit_comment_block(lines)

    def _execute_child(self, child: "UniqueModule") -> None:
        """Run ``child.execute()`` with the user-config context bound to the
        child, so ``include()`` and other bare-name helpers inside the child's
        body resolve ``self`` to the child (not the parent under elaboration).
        Mirrors the top-level ``with user_config.context(...)`` in
        ``Manager.gen_verilog``.
        """
        from . import user_config

        # The child may not touch its parent's parameters (UniqueModule.pm:833).
        parent_open = self._params_open
        self._params_open = False
        try:
            with user_config.context(self._manager, child):
                child.execute()
        finally:
            self._params_open = parent_open
            child._params_open = False
        child._lock_params()

    def execute(self) -> None:
        """Elaborate this module: open buffer, emit header, flush.

        Generated subclasses (template/emitter._header) call ``super().execute()``
        for the banner + initial flush, then run user body, then re-flush via
        ``_flush_outfile()`` in the footer. The double-flush is intentional:
        plain subclasses (e.g. tests) rely on the base flush; generated bodies
        need to overwrite with body content.
        """
        if self._outfile_handle is None:
            self._outfile_handle = io.StringIO()
        self.to_verilog()
        self._flush_outfile()

    def get_output_text(self) -> str:
        """Return the complete generated text of this (child) instance.

        Raises ElaborationError while the instance is still elaborating.
        """
        if not self._output_final or self._outfile_name is None:
            raise ElaborationError(
                f"get_output_text: output of {self.get_instance_path()} is not final; "
                "call it on a child after generate() returns"
            )
        return cache.OUTFILE_CONTENT_CACHE[self._outfile_name]

    def get_emitted_text(self, *, clone: str = "source") -> str:
        """Return the text this instance has emitted so far, banner included.

        ``clone`` selects the result on a clone, which emits no text of its own:
        ``"source"`` (default) returns the original's output text, ``"raise"``
        raises ElaborationError, ``"empty"`` returns "". Any other value raises
        ElaborationError. Returns "" before execute() opens the buffer.
        """
        if clone not in ("raise", "source", "empty"):
            raise ElaborationError(
                f"get_emitted_text: clone={clone!r} is not one of 'raise', 'source', 'empty'"
            )
        if self._clone_of is None:
            if self._outfile_handle is None:
                return ""
            return self._outfile_handle.getvalue()
        if clone == "source":
            return self.get_output_text()
        if clone == "empty":
            return ""
        raise ElaborationError(
            f"get_emitted_text: {self.get_instance_path()} is a clone and emits no text of "
            "its own. Use get_output_text() or get_emitted_text(clone='source') for the "
            "original's text, or clone='empty' for an empty string"
        )

    def _flush_outfile(self, final: bool = False) -> None:
        """Write current buffer contents to OUTFILE_CONTENT_CACHE under
        ``_unique_module_name`` and every registered synonym name.

        ``final=True`` marks the text complete (see :meth:`get_output_text`).
        """
        if self._outfile_handle is None:
            return
        if final:
            self._output_final = True
        suffix = type(self)._OUTPUT_SUFFIX
        self._outfile_name = f"{self._unique_module_name}{suffix}"
        content = self._outfile_handle.getvalue()
        names = [self._outfile_name] + [f"{syn}{suffix}" for syn in self._synonyms]
        for name in names:
            if name in cache.SIDE_FILES:
                raise ElaborationError(
                    f"output {name!r} of {self.get_instance_path()} collides with the side "
                    f"file of that name written by {cache.SIDE_FILES[name]['writer']}"
                )
        for name in names:
            cache.OUTFILE_CONTENT_CACHE[name] = content

