"""Emitter: wrap parser output in a complete generated Python module file.

Given the body returned by :func:`genesispy.template.parser.parse_vpy`, the
emitter produces a full Python source file that defines a class derived
from :class:`UniqueModule` and :class:`UserMixin`, with the parsed body as
the body of ``execute()``.

The emitter also (via :func:`write_module`) writes the result to disk and
registers a line map with :mod:`genesispy.template.runtime` so that future
exceptions raised from elaboration can be remapped to .vpy coordinates.
"""

from __future__ import annotations

import io
import keyword
import os
import tokenize
from typing import Iterable, Optional

from ..extensions import DEFAULT_EXTENSION_MAP, match_suffix, name_suffix
from ..reporting import ParseError
from .aliases import MODULE_GLOBALS_SOURCE, alias_prelude_source
from .parser import parse_vpy
from . import runtime


__all__ = ["CLASS_BODY_TAIL", "emit_module", "write_module"]


_ALIAS_PRELUDE = alias_prelude_source(indent="        ")


def _header(
    vpy_path: str, cls_name: str, output_suffix: str, input_ext: Optional[str] = None
) -> str:
    if input_ext is None:
        input_ext = os.path.splitext(vpy_path)[1].lower()
    return (
        f"# Auto-generated from {vpy_path} -- DO NOT EDIT\n"
        "from genesispy.template.runtime import UniqueModule, UserMixin, StrCallable\n"
        "from genesispy import user_config as _gpy_user_config\n"
        f"{MODULE_GLOBALS_SOURCE}"
        "\n"
        "\n"
        f"class {cls_name}(UniqueModule, UserMixin):\n"
        f"    _OUTPUT_SUFFIX = {output_suffix!r}\n"
        f"    _INPUT_EXT = {input_ext!r}\n"
        "\n"
        "    def execute(self):\n"
        "        # Initialize Verilog output buffer + standard banner.\n"
        "        super().execute()\n"
        "        # Perl-compat bare-name aliases (mirror Genesis2's user API).\n"
        f"{_ALIAS_PRELUDE}"
        f"        # ===== body from parse_vpy({vpy_path!r}) =====\n"
    )


# Statements appended to every generated ``execute()`` after the user body.
# Shared with gvpy_cli._build_class_from_vpy so the two class factories cannot
# drift -- same single-source-of-truth rationale as template/aliases.py.
CLASS_BODY_TAIL = (
    f"        {runtime.LINE_MAP_END}\n"
    "        # ===========================================\n"
    "        # Parameter footer provenance block (no-op under --no-param-footer).\n"
    "        self.emit_param_footer()\n"
)

_FOOTER = CLASS_BODY_TAIL + (
    "        # Re-flush after body emit() calls (overwrites base-class flush).\n"
    "        self._flush_outfile(final=True)\n"
)


def _input_suffix(vpy_path: str, allowed: Optional[Iterable[str]]) -> Optional[str]:
    return match_suffix(vpy_path, DEFAULT_EXTENSION_MAP if allowed is None else allowed)


def _name_suffix(vpy_path: str, allowed: Optional[Iterable[str]]) -> Optional[str]:
    return name_suffix(vpy_path, DEFAULT_EXTENSION_MAP if allowed is None else allowed)


def module_name_from_path(vpy_path: str, suffix: str | None = None) -> str:
    """The generated class and ``.py`` stem for a template path: the file
    stem with every non-identifier character replaced by ``_``. ``suffix``
    is the extension to strip, by its length, in place of the last one.
    Raises ParseError when the result is a Python keyword, since it becomes
    a ``class`` name."""
    base = os.path.basename(vpy_path)
    stem = base[: -len(suffix)] if suffix else os.path.splitext(base)[0]
    safe = "".join(c if c.isalnum() or c == "_" else "_" for c in stem)
    if safe and safe[0].isdigit():
        safe = "_" + safe
    safe = safe or "GeneratedModule"
    if keyword.iskeyword(safe):
        raise ParseError(
            f"{vpy_path}: stem {stem!r} is a Python keyword and cannot name a module; "
            "rename the file"
        )
    return safe


# Python 3.14 tokenizes a t-string like an f-string, with token types of its own.
_STRING_STARTS = {tokenize.FSTRING_START, getattr(tokenize, "TSTRING_START", None)} - {None}
_STRING_ENDS = {tokenize.FSTRING_END, getattr(tokenize, "TSTRING_END", None)} - {None}


def _string_continuation_rows(source: str) -> set[int]:
    """1-based rows of ``source`` that continue a string literal opened on an earlier row.
    Empty when ``source`` does not tokenize, which leaves the error to ``compile``."""
    rows: set[int] = set()
    starts: list[int] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.STRING:
                rows.update(range(tok.start[0] + 1, tok.end[0] + 1))
            elif tok.type in _STRING_STARTS:
                starts.append(tok.start[0])
            elif tok.type in _STRING_ENDS and starts:
                rows.update(range(starts.pop() + 1, tok.end[0] + 1))
    except (tokenize.TokenError, SyntaxError):
        return set()
    return rows


def _indent_body(body: str) -> str:
    """``body`` indented eight spaces for ``execute()``: every non-empty line except those
    inside a multi-line string literal, whose text is the string's value."""
    keep = _string_continuation_rows(body)
    return "\n".join(
        ln if row in keep or not ln.strip() else "        " + ln
        for row, ln in enumerate(body.splitlines(), start=1)
    )


def emit_module(
    vpy_path: str,
    parsed_body: str,
    *,
    module_name: Optional[str] = None,
    output_suffix: str = ".v",
    allowed: Optional[Iterable[str]] = None,
) -> str:
    """Return Python source for a complete generated module file.

    ``parsed_body`` is the column-zero output of :func:`parse_vpy`; it is
    indented eight spaces (one level for ``class``, one for ``def execute``)
    before insertion, except the lines that continue a multi-line string.
    ``# line N "file.vpy"`` directives are preserved
    verbatim (as Python comments). ``output_suffix`` is stamped on the
    generated class as ``_OUTPUT_SUFFIX`` so flush-time consumers
    (``UniqueModule._flush_outfile`` / ``synonym``) know which Verilog
    extension to emit without consulting the Manager. The input extension is
    the longest of ``allowed`` (default: the built-in ones) that ends
    ``vpy_path``, else its last one. It is stamped as ``_INPUT_EXT``. The
    default ``module_name`` strips the extension ``name_suffix`` gives.
    """
    suffix = _input_suffix(vpy_path, allowed)
    cls_name = module_name or module_name_from_path(vpy_path, _name_suffix(vpy_path, allowed))

    if parsed_body:
        indented = _indent_body(parsed_body)
        if not indented.endswith("\n"):
            indented += "\n"
    else:
        indented = "        pass\n"

    input_ext = (suffix or os.path.splitext(vpy_path)[1]).lower()
    return _header(vpy_path, cls_name, output_suffix, input_ext) + indented + _FOOTER


def write_module(
    vpy_path: str,
    output_dir: str,
    *,
    output_suffix: str = ".v",
    allowed: Optional[Iterable[str]] = None,
    syntax: str = "genesis",
    comment: str = "//",
) -> str:
    """Parse ``vpy_path``, emit, write to ``<output_dir>/<stem>.py``.

    Returns the absolute path of the generated .py file.  Side-effect:
    builds a line map from the generated source and registers it with
    :mod:`genesispy.template.runtime`.

    ``output_suffix`` is the Verilog extension paired with this input; it
    is stamped onto the generated class. ``allowed`` is forwarded to
    :func:`parse_vpy` for input-extension validation (defaults to the
    built-in ``.vpy``/``.svpy`` set). ``syntax`` selects the directive
    flavour (``"genesis"`` or ``"j2"``).
    """
    os.makedirs(output_dir, exist_ok=True)
    body = parse_vpy(vpy_path, allowed, syntax=syntax, comment=comment)
    src = emit_module(vpy_path, body, output_suffix=output_suffix, allowed=allowed)

    stem = module_name_from_path(vpy_path, _name_suffix(vpy_path, allowed))
    out_path = os.path.abspath(os.path.join(output_dir, f"{stem}.py"))
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(src)

    mapping = runtime.build_line_map(src)
    runtime.register_line_map(out_path, mapping)
    return out_path
