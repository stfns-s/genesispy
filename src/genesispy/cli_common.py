"""argparse helpers shared by the ``genesispy`` and ``gvpy`` command lines:
deprecated-alias registration and the comment-prefix validators. Also the
parameter options another program can offer, ``add_parameter_arguments`` and
``parameter_kwargs``."""

from __future__ import annotations

import argparse
from typing import Any

from . import reporting


# Module-level guard so each deprecated alias warns at most once per process.
_warned_aliases: set = set()


def _reset_deprecation_warnings() -> None:
    """Clear the one-time-per-flag deprecation guard. Test hook."""
    _warned_aliases.clear()


def _emit_deprecation_note(prog: str, old: str, note: str) -> None:
    if old in _warned_aliases:
        return
    _warned_aliases.add(old)
    reporting.warning(f"{prog}: {old} is deprecated; {note}")


def _emit_deprecation(prog: str, old: str, new: str) -> None:
    _emit_deprecation_note(prog, old, f"use {new}")


class _DeprecatedNoopAction(argparse.Action):
    """Deprecated flag that takes no value and leaves the namespace untouched."""

    def __init__(self, option_strings, dest, *, note, prog="genesispy", **kw):
        self._note = note
        self._prog = prog
        kw.setdefault("default", argparse.SUPPRESS)
        super().__init__(option_strings, dest, nargs=0, help=argparse.SUPPRESS, **kw)

    def __call__(self, parser, namespace, values, option_string=None):
        _emit_deprecation_note(self._prog, option_string, self._note)


class _DeprecatedAliasAction(argparse.Action):
    """Deprecated alias for another flag: warns once, then stores, appends or
    sets True according to ``kind`` (``"store"`` | ``"append"`` |
    ``"store_true"``)."""

    def __init__(self, option_strings, dest, *, new_flag, kind="store",
                 prog="genesispy", **kw):
        self._new = new_flag
        self._prog = prog
        self._kind = kind
        kw.setdefault("default", argparse.SUPPRESS)
        if kind == "store_true":
            kw["nargs"] = 0
        super().__init__(option_strings, dest, help=argparse.SUPPRESS, **kw)

    def __call__(self, parser, namespace, values, option_string=None):
        _emit_deprecation(self._prog, option_string, self._new)
        if self._kind == "store_true":
            setattr(namespace, self.dest, True)
        elif self._kind == "append":
            items = list(getattr(namespace, self.dest, None) or [])
            items.append(values)
            setattr(namespace, self.dest, items)
        else:
            setattr(namespace, self.dest, values)


PARAM_FOOTER_NOTE = (
    "the parameter footer is on by default, use --no-param-footer to turn it off"
)


def _add_deprecated_alias(
    parser_or_group,
    old_flags,
    new_flag: str,
    dest: str,
    *,
    kind: str = "store",
    prog: str = "genesispy",
    arg_type=None,
    choices=None,
    metavar=None,
) -> None:
    """Register one or more deprecated aliases that forward to ``dest``.

    ``kind`` is ``"store"``, ``"append"`` or ``"store_true"``. Each old flag
    emits a one-time stderr warning naming ``new_flag``. ``help`` is always
    SUPPRESS so the alias is hidden from both the ``usage:`` synopsis and
    the body of ``--help``.
    """
    if isinstance(old_flags, str):
        old_flags = [old_flags]
    extras = {}
    if arg_type is not None:
        extras["type"] = arg_type
    if choices is not None:
        extras["choices"] = choices
    if metavar is not None:
        extras["metavar"] = metavar
    if kind not in ("store", "append", "store_true"):
        raise ValueError(f"_add_deprecated_alias: unknown kind {kind!r}")
    if kind == "store_true":
        # store_true has no value, so type/choices/metavar are nonsensical.
        extras = {}

    parser_or_group.add_argument(
        *old_flags,
        action=_DeprecatedAliasAction,
        dest=dest,
        new_flag=new_flag,
        kind=kind,
        prog=prog,
        **extras,
    )


def _comment_arg(raw: str) -> str:
    """argparse ``type=`` validator for ``--source-comment``.

    Rejects empty/whitespace-only values: an empty prefix collapses the
    directive sentinel to bare ``;`` and emits banner lines without any
    comment marker.
    """
    if not raw.strip():
        raise argparse.ArgumentTypeError(
            f"--source-comment {raw!r}: empty/whitespace-only comment prefix"
        )
    return raw


def _output_comment_arg(raw: str):
    """argparse ``type=`` for ``--output-comment``.

    A ``,`` splits the value into ``(open, close)`` block delimiters; both
    halves must be non-empty. Without a ``,`` the value is a line prefix.
    Empty/whitespace-only values (or halves) are rejected.
    """
    if "," in raw:
        open_d, _, close_d = raw.partition(",")
        if not open_d.strip() or not close_d.strip():
            raise argparse.ArgumentTypeError(
                f"--output-comment {raw!r}: both OPEN and CLOSE must be "
                f"non-empty (form 'OPEN,CLOSE')"
            )
        return (open_d, close_d)
    if not raw.strip():
        raise argparse.ArgumentTypeError(
            f"--output-comment {raw!r}: empty/whitespace-only comment prefix"
        )
    return raw


PARAMETER_DESTS = (
    "parameter", "json_cfg", "cfg", "defaults", "defaults_entry", "strict_unused",
    "ignore_unused", "cfg_path", "src_path", "inc_path", "py_path", "py_import",
)


def add_parameter_arguments(parser, *, paths=None) -> None:
    """Add the parameter, configuration and search-path options of the genesispy command.

    The four *_path options and --py-import go to ``paths`` when given, else to ``parser``.
    Options carry no default, so an option not given is None in the parsed namespace.
    """
    target = paths if paths is not None else parser
    parser.add_argument(
        "-p", "--parameter",
        action="append",
        metavar="NAME=VALUE",
        help="Command-line parameter override (may be repeated).",
    )
    parser.add_argument(
        "--defaults",
        action="append",
        metavar="FILE",
        help=(
            "Per-module parameter defaults: a .py file defining BLOCK_PARAMS, "
            "or a .json file with the same tree; searched like --cfg. Outranked "
            "by every other source. May be repeated."
        ),
    )
    parser.add_argument(
        "--defaults-entry",
        dest="defaults_entry",
        metavar="NAME",
        help=(
            "The top module reads --defaults entry NAME before its own; its "
            "children are unaffected. NAME must be in a --defaults file."
        ),
    )
    parser.add_argument(
        "--strict-unused",
        dest="strict_unused",
        action="append",
        metavar="KIND[,KIND...]",
        help=(
            "Report these unused-item kinds as errors and exit 3 before writing "
            "output: overrides (--parameter, configure()), entries and keys "
            "(--defaults), or all. May be repeated."
        ),
    )
    parser.add_argument(
        "--ignore-unused",
        dest="ignore_unused",
        action="append",
        metavar="KIND[,KIND...]",
        help=(
            "Drop these unused-item kinds without a message: overrides "
            "(--parameter, configure()), entries and keys (--defaults), or all. "
            "May be repeated. A kind also named in --strict-unused is an error."
        ),
    )
    parser.add_argument(
        "-j", "--json-cfg",
        dest="json_cfg",
        metavar="FILE",
        help=(
            "Input JSON configuration file. "
            "(Legacy XML configs: convert with genesispy-xml2json first.)"
        ),
    )
    parser.add_argument(
        "--cfg", "--py-cfg",
        action="append",
        metavar="FILE",
        help="Input .cfg Python script (may be repeated). Alias: --py-cfg.",
    )
    target.add_argument(
        "--cfg-path",
        dest="cfg_path",
        action="append",
        metavar="DIR",
        help="Search directory for --cfg/--json-cfg inputs (may be repeated).",
    )
    target.add_argument(
        "--src-path",
        dest="src_path",
        action="append",
        metavar="DIR",
        help=".vpy/source search directory (may be repeated).",
    )
    target.add_argument(
        "--inc-path",
        dest="inc_path",
        action="append",
        metavar="DIR",
        help="Include search directory (may be repeated).",
    )
    target.add_argument(
        "--py-path",
        dest="py_path",
        action="append",
        metavar="DIR",
        help="Prepend DIR to sys.path before parsing (may be repeated).",
    )
    target.add_argument(
        "--py-import",
        dest="py_import",
        action="append",
        metavar="NAME",
        help="Import a Python module before parsing (may be repeated).",
    )


def parameter_kwargs(options: argparse.Namespace) -> dict[str, Any]:
    """Return the parameter options of a parsed namespace that were given, for expand()."""
    values = {dest: getattr(options, dest, None) for dest in PARAMETER_DESTS}
    return {dest: value for dest, value in values.items() if value is not None}
