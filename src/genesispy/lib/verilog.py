"""Verilog text built from generation-time values: literals, extensions, declarations, port
lists, names and expression trees.

Nothing here computes a width or a format; the caller supplies both. Templates reach the module as
the bare name `verilog`, or by importing `genesispy.lib.verilog`.
"""

from __future__ import annotations

import numbers
from collections.abc import Iterable, Sequence
from decimal import Decimal

from genesispy import cache, reporting, user_config
from genesispy.run_config import WIDEN_FORMS


class VerilogError(ValueError):
    """A value that cannot be written in the requested Verilog form."""


_ASSOCIATIVE_OPS = ("+", "*", "&", "|", "^", "^~", "~^", "&&", "||")


def _is_number(value: object) -> bool:
    return isinstance(value, (numbers.Real, Decimal))


def _is_bool(value: object) -> bool:
    # numpy's bool is not a numbers.Integral; matched by name so numpy need not be imported.
    t = type(value)
    return isinstance(value, bool) or (
        t.__module__ == "numpy" and t.__name__ in ("bool", "bool_")
    )


def _integer(value: object, who: str, what: str, allow_bool: bool) -> int:
    """`value` as an int: any real number with an integral value, a bool only if `allow_bool`."""
    if _is_bool(value):
        if allow_bool:
            return int(value)
        raise VerilogError(f"{who}: {what} ({value!r}) must be an integer, not a bool")
    if isinstance(value, numbers.Integral):
        return int(value)
    if _is_number(value):
        try:
            n = int(value)  # type: ignore[call-overload]
        except (OverflowError, ValueError):
            pass
        else:
            if n == value:
                return n
    raise VerilogError(f"{who}: {what} ({value!r}) must be an integer")


def lit(value: object, width: object, signed: bool = True, fmt: str | None = None) -> str:
    """A sized Verilog literal: decimal by default, binary or hex on request.

    Verilog has no sign inside a sized literal, so in decimal a negative value is emitted
    as a unary negation of its magnitude. The most negative value of a width is the one
    case where that magnitude does not itself fit: the negation wraps back to the
    same bit pattern, which is the intended value only in a self-determined context
    of that width -- a comparison against an operand of it, or an assignment to a
    target of it. In a wider context the literal sign-extends first and the negation
    then yields the positive magnitude. lit cannot see the context it lands in, so
    the caller owns that.

    fmt is None or "dec" for decimal, "bin" or "hex" for the two's-complement digits, which need
    no negation and so are exact in any context width. value is any real number with an integral
    value, a bool included (0 or 1), and is written as that integer. width is the same without
    bool. Raises for a fractional, non-finite or non-numeric value or width, if the value does not
    fit the width, or for another format.
    """
    if fmt not in (None, "dec", "bin", "hex"):
        raise VerilogError(f"lit: fmt ({fmt!r}) must be None, 'dec', 'bin' or 'hex'")
    value = _integer(value, "lit", "value", allow_bool=True)
    width = _integer(width, "lit", "width", allow_bool=False)
    if width < 1:
        raise VerilogError(f"lit: width must be at least one bit, got {width}")
    lo = -(1 << (width - 1)) if signed else 0
    hi = (1 << (width - 1)) - 1 if signed else (1 << width) - 1
    if not lo <= value <= hi:
        kind = "signed" if signed else "unsigned"
        raise VerilogError(f"lit: {value} does not fit {width} {kind} bits [{lo}, {hi}]")
    if fmt in ("bin", "hex"):
        code = value & ((1 << width) - 1)
        digits = f"{code:0{width}b}" if fmt == "bin" else f"{code:0{-(-width // 4)}x}"
        return f"{width}'{'s' if signed else ''}{fmt[0]}{digits}"
    if not signed:
        return f"{width}'d{value}"
    return f"{width}'sd{value}" if value >= 0 else f"-{width}'sd{-value}"


def limit(
    bound: str,
    width: int,
    signed: bool = True,
    symm: bool = False,
    fmt: str = "bin",
    fields: bool = True,
) -> str:
    """The min or max end of a width-bit format as a sized literal.

    symm raises the signed min end by one, to the negative of the max end. fmt is "bin", "hex" or
    "dec"; None raises, since lit reads it as decimal while the default here is binary. fields
    splits binary digits into sign bit, body and symm last bit with _; on by default, ignored for
    unsigned formats and for hex and decimal. Raises for another bound, for symm on an unsigned
    format, or for a width below 1.
    """
    if not isinstance(bound, str) or bound not in ("min", "max"):
        raise VerilogError(f"limit: bound ({bound!r}) must be 'min' or 'max'")
    if fmt not in ("bin", "hex", "dec"):
        raise VerilogError(f"limit: fmt ({fmt!r}) must be 'bin', 'hex' or 'dec'")
    if symm and not signed:
        raise VerilogError("limit: symm needs a signed format")
    if width < 1:
        return lit(0, width, signed, fmt)  # raises the width error, before 1 << -1 would
    if signed:
        hi = (1 << (width - 1)) - 1
        value = hi if bound == "max" else -hi - (not symm)
    else:
        value = (1 << width) - 1 if bound == "max" else 0
    text = lit(value, width, signed, fmt)
    if not (fields and signed and fmt == "bin" and width >= 2):
        return text
    prefix, digits = text.split("'sb")
    last = int(symm and bound == "min")
    parts = (digits[0], digits[1 : width - last], digits[width - last :])
    return f"{prefix}'sb" + "_".join(p for p in parts if p)


_FORMS = WIDEN_FORMS


def _form(form: str | None, who: str) -> str:
    form = cache.WIDEN_FORM if form is None else form
    if form not in _FORMS:
        raise VerilogError(f"{who}: form ({form!r}) must be one of {_FORMS}")
    return form


def set_widen_form(form: str) -> None:
    """Set the form sext and pad_low use when called with form=None.

    Called during elaboration it warns and still takes effect: templates elaborated earlier keep
    the previous form.
    """
    _form(form, "set_widen_form")
    if cache.ELABORATING:
        reporting.warning(f"set_widen_form({form!r}) called during elaboration; templates "
                          "elaborated earlier keep the previous form")
    cache.WIDEN_FORM = form


def get_widen_form() -> str:
    """The form sext and pad_low use when called with form=None."""
    return cache.WIDEN_FORM


def _signed(expr: str) -> str:
    """`expr` as a signed expression: signed'(...) when the module under elaboration writes a
    .sv file, $signed(...) otherwise and outside an elaboration."""
    module = user_config._active_module
    suffix = getattr(type(module), "_OUTPUT_SUFFIX", "") if module is not None else ""
    return f"signed'({expr})" if suffix.lower() == ".sv" else f"$signed({expr})"


def sext(
    term: str,
    from_w: int,
    to_w: int,
    msb: int | None = None,
    signed: bool = True,
    form: str | None = None,
) -> str:
    """Widen a term by replicating its sign bit, or by zeros when unsigned.

    msb is the index of the term's sign bit, defaulting to from_w - 1. It is a
    separate argument because a net declared with the binary point in its range,
    [int_bits-1:-frac], has its sign bit at int_bits-1 rather than at width-1.
    The cast form is SystemVerilog and ignores msb. form=None takes get_widen_form().
    A concatenation is unsigned, so the signed concat form is wrapped as a signed expression:
    signed'(...) when the module under elaboration writes a .sv file, $signed(...) otherwise.
    """
    form = _form(form, "sext")
    if to_w <= from_w:
        raise VerilogError(f"sext: to_w ({to_w}) must exceed from_w ({from_w})")
    if from_w < 1:
        raise VerilogError(f"sext: from_w must be at least one bit, got {from_w}")
    if form == "cast":
        return f"{to_w}'({'signed' if signed else 'unsigned'}'({term}))"
    if not signed:
        return f"{{ {{ {to_w - from_w} {{1'b0}} }}, {term} }}"
    fill = f"{term}[{from_w - 1 if msb is None else msb}]"
    return _signed(f"{{ {{ {to_w - from_w} {{{fill}}} }}, {term} }}")


def pad_low(
    term: str, n: int, from_w: int | None = None, form: str | None = None, signed: bool = False
) -> str:
    """Append n zero bits below a term's lsb, moving its binary point down.

    The cast form is SystemVerilog and needs from_w, the term's width. The left operand of <<
    takes its width from the context (IEEE 1800-2017 11.6.1), so the cast form is right only for
    a destination of exactly from_w + n bits. form=None takes get_widen_form(). signed marks a
    signed term: the concat form is then wrapped as sext wraps it. The cast form ignores signed.
    """
    form = _form(form, "pad_low")
    if n < 0:
        raise VerilogError(f"pad_low: n must not be negative, got {n}")
    if n == 0:
        return term
    if form == "concat":
        text = f"{{ {term}, {{ {n} {{1'b0}} }} }}"
        return _signed(text) if signed else text
    if from_w is None or from_w < 1:
        raise VerilogError(f"pad_low: the cast form needs from_w of at least 1, got {from_w}")
    return f"({from_w + n}'({term}) << {n})"


def _range(what: object, signed: bool | None) -> tuple[int, int, bool | None]:
    """The bounds of `what` and its signedness: `signed`, else the format's own."""
    if hasattr(what, "int_bits"):
        hi, lo = what.int_bits - 1, -what.frac  # type: ignore[attr-defined]
        if signed is None:
            signed = what.signed  # type: ignore[attr-defined]
        return hi, lo, signed
    if _is_number(what) or _is_bool(what):
        width = _integer(what, "decl", "width", allow_bool=False)
    else:
        width = int(what)  # type: ignore[call-overload]
    if width < 1:
        raise VerilogError(f"decl: width must be at least one bit, got {width}")
    return width - 1, 0, signed


def decl(
    what: object, signed: bool | None = None, pad: bool = True, col: Iterable[object] = ()
) -> str:
    """The type part of a declaration: the signedness keyword and the bit range.

    Only the type is returned, never a whole declaration, because what precedes it
    differs at every call: a net says "logic", a function says "function static",
    a port says "input". Callers keep their own prefix.

    `what` is a width in bits, or any object exposing int_bits/frac/signed -- a
    fixed-point format -- whose range carries the binary point. A width given as a number
    must have an integral value and must not be a bool. With pad set, the unsigned
    form is blanked to the width of "signed" so the ranges line up in a column of
    declarations. `col` holds the other members of that column; both bounds are
    right-justified to the widest among them and `what`, so with pad set every
    member's text has one length.
    """
    hi, lo, signed = _range(what, signed)
    if signed is None:
        raise VerilogError("decl: signed must be given for a plain width")
    bounds = [(hi, lo)] + [_range(w, False)[:2] for w in col]
    hi_w = max(len(str(h)) for h, _ in bounds)
    lo_w = max(len(str(v)) for _, v in bounds)
    rng = f"[{str(hi).rjust(hi_w)}:{str(lo).rjust(lo_w)}]"
    if signed:
        return f"signed {rng}"
    return f"       {rng}" if pad else rng


def port_map(ports: Sequence[tuple[str, str]], indent: int = 8) -> str:
    """The port list of an instance, one `.port (net)` per line, the parens in one column.

    `ports` is a list of (port, net) pairs, in order. Every line but the last ends in
    a comma and no line ends in a newline; the caller writes the closing `);`.
    """
    if not ports:
        raise VerilogError("port_map: no ports")
    names = [p for p, _ in ports]
    dup = sorted({p for p in names if names.count(p) > 1})
    if dup:
        raise VerilogError(f"port_map: port {', '.join(dup)} connected more than once")
    w = max(len(p) for p in names) + 1
    lines = [f"{' ' * indent}{('.' + p).ljust(w)} ({n})" for p, n in ports]
    return ",\n".join(lines)


def idx(base: str, i: int, n: int, min_width: int = 1) -> str:
    """A numbered name from a family of n, zero-padded so the family sorts.

    The width comes from the family's total, not from the index, so every member
    of one family has the same width and a parent that connects by name builds the
    same string. min_width holds a small family to a wider name, for a module whose
    port names should not change shape with the family size; a family that needs
    more digits than that still gets them.
    """
    if n < 1:
        raise VerilogError(f"idx: family size must be at least 1, got {n}")
    if not 0 <= i < n:
        raise VerilogError(f"idx: index {i} outside 0 .. {n - 1}")
    if min_width < 1:
        raise VerilogError(f"idx: min_width must be at least 1, got {min_width}")
    return f"{base}{i:0{max(len(str(n - 1)), min_width)}d}"


def wrap_sum(head: str, expr: str, width: int = 100) -> list[str]:
    """Lines of head and a ' + '-joined sum, broken after a '+' near width columns.
    Continuation lines sit under the first term; a term is never split."""
    parts = expr.split(" + ")
    lines, cur = [], parts[0]
    for part in parts[1:]:
        # the joined line, and the " +" a later break appends to it, have to fit
        if len(head) + len(cur) + len(" + ") + len(part) + len(" +") > width:
            lines.append(cur + " +")
            cur = part
        else:
            cur = f"{cur} + {part}"
    lines.append(cur)
    pad = " " * len(head)
    return [head + lines[0]] + [pad + line for line in lines[1:]]


def parenthesize(terms: list[str], op: str = " + ", leaf: int = 2) -> str:
    """One expression from many terms, parenthesised into a balanced tree.

    Verilog parses a chain of additions left-associatively, which hands synthesis
    a ripple chain. Bisecting the term list until a group holds `leaf` terms or
    fewer gives it a balanced tree instead.

    This cannot change the value, because `op`, stripped, must be one of
    + * & | ^ ^~ ~^ && ||, and each is associative: + and * modulo the width of the net
    being assigned, at which every term already is, the bitwise operators bit by bit,
    and && and || on truth values. The grouping is a hint about structure and nothing
    more. Any other op raises, since its regrouping would be a different expression.
    """
    if op.strip() not in _ASSOCIATIVE_OPS:
        raise VerilogError(
            f"parenthesize: op ({op!r}) must be one of {' '.join(_ASSOCIATIVE_OPS)}"
        )
    if leaf < 1:
        raise VerilogError(f"parenthesize: leaf must be at least 1, got {leaf}")
    if not terms:
        raise VerilogError("parenthesize: no terms")
    if len(terms) <= leaf:
        return op.join(terms)
    mid = (len(terms) + 1) // 2
    return (
        f"({parenthesize(terms[:mid], op, leaf)})"
        f"{op}"
        f"({parenthesize(terms[mid:], op, leaf)})"
    )
