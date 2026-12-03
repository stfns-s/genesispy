"""Stable parameter signatures for module-deduplication.

The Perl Genesis2 implementation hashes the result of ``Data::Dumper`` over
a parameter dict with ``Digest::SHA``.  Here we use a canonical-JSON form
hashed with SHA-256.  The digests are **stable across Python runs** but are
*intentionally* NOT bit-equal to the Perl digests -- a name-translation map
is handled by the gold-diff harness (see Genesis2/test/glctest/).
"""

from __future__ import annotations

import decimal
import enum
import fractions
import hashlib
import json
from typing import Any, Optional


class _Opaque(Exception):
    """A value whose content has no canonical form, under ``strict``."""


def _canonical(v: Any, strict: bool = False, _active: Optional[set] = None) -> Any:
    """Return a JSON-serialisable, order-stable representation of ``v``.

    Tuples and lists collapse to the same form: Verilog parameters have
    no notion of tuple-vs-list, so ``unique_inst(F, x=(1,2))`` and
    ``unique_inst(F, x=[1,2])`` deliberately share a dedup signature.
    A ``UniqueModule`` is its instance path and unique module name. An
    ``IntEnum`` or ``StrEnum`` member is its value. Any other ``Enum`` member,
    ``Fraction``, ``Decimal``, ``bytes``, ``frozenset`` and
    ``range`` have a tagged content form. Any other object raises ``_Opaque``
    under ``strict``. A list or dict met again inside itself is such an object:
    it raises ``_Opaque`` under ``strict`` and is ``{"__cycle__": "list"}`` or
    ``{"__cycle__": "dict"}`` otherwise.
    """
    from .unique_module import UniqueModule

    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float, str)) or v is None:
        return v
    if isinstance(v, enum.Enum):
        return {"__enum__": type(v).__qualname__, "__member__": v.name}
    if isinstance(v, (list, tuple, dict)):
        if _active is None:
            _active = set()
        if id(v) in _active:
            if strict:
                raise _Opaque("cycle")
            return {"__cycle__": "dict" if isinstance(v, dict) else "list"}
        _active.add(id(v))
        try:
            return _canonical_container(v, strict, _active)
        finally:
            _active.discard(id(v))
    if isinstance(v, (fractions.Fraction, decimal.Decimal)):
        return {"__type__": type(v).__name__, "__text__": str(v)}
    if isinstance(v, bytes):
        return {"__bytes__": v.hex()}
    if isinstance(v, range):
        return {"__range__": [v.start, v.stop, v.step]}
    if isinstance(v, frozenset):
        items = [_canonical(x, strict, _active) for x in v]
        return {"__frozenset__": sorted(items, key=lambda x: json.dumps(x, sort_keys=True))}
    if isinstance(v, UniqueModule):
        # The interface-object idiom (demos/regfile/.../cfg_ifc.vpy): an
        # elaborated module does not change once its body has run.
        return {"__module__": v.get_instance_path(), "__unique__": v.get_unique_module_name()}
    if strict:
        raise _Opaque(type(v).__name__)
    # A tagged repr: an object never hashes equal to a string of the same
    # text. The repr can stay the same while the content changes, which is
    # why unique_inst goes through dedup_signature.
    return {"__object__": type(v).__name__, "__repr__": repr(v)}


def _canonical_container(v: Any, strict: bool, active: set) -> Any:
    if not isinstance(v, dict):
        return [_canonical(x, strict, active) for x in v]
    # str()-coerced keys must stay distinct: ``{1: ..., "1": ...}`` would
    # otherwise silently collide and lose one value.
    out: dict = {}
    for k in sorted(v, key=str):
        sk = str(k)
        if sk in out:
            raise TypeError(
                f"_canonical: dict keys collapse under str(): {k!r} vs "
                f"existing key with same str() form '{sk}'"
            )
        out[sk] = _canonical(v[k], strict, active)
    return out


def sha256_param_signature(module_name: str, params: dict) -> str:
    """Canonical-JSON SHA-256 hex digest, stable across Python runs."""
    return _digest(module_name, params, False)


def dedup_signature(module_name: str, params: dict) -> Optional[str]:
    """``sha256_param_signature``, or None when a value is an object other than a
    ``UniqueModule``: such a call takes no dedup hit and is not cached."""
    try:
        return _digest(module_name, params, True)
    except _Opaque:
        return None


def _canonical_param(v: Any, strict: bool) -> Any:
    try:
        return _canonical(v, strict)
    except RecursionError:
        # Nested past the recursion limit: no content form, like a cycle.
        if strict:
            raise _Opaque("depth") from None
        return {"__deep__": type(v).__name__}


def _digest(module_name: str, params: dict, strict: bool) -> str:
    canon = {
        "module": module_name,
        "params": {k: _canonical_param(params[k], strict) for k in sorted(params)},
    }
    blob = json.dumps(
        canon,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()
