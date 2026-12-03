"""JSON reader/writer for genesispy configuration trees.

JSON-native shape uses double-underscore-bracketed sentinels so user keys
cannot collide with wrapper marker names:

  * Arrays as native lists:   ``"__ArrayType__": [2, 5, 16]``
  * Hashes as native dicts:   ``"__HashType__": {"k": "v"}``
  * Scalar param values:      ``"__Val__": 8`` (``"Val"`` is accepted too)
  * Scalars keep their JSON type (int / float / bool / null / str); a
    string that spells a number is not coerced.

XML support has been factored out to :mod:`genesispy.tools.xml_json`;
convert legacy XML configs once via ``genesispy-xml2json`` before feeding
them to genesispy.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional


def read_json(path: str) -> dict:
    """Load ``path`` and return its contents as a dict.

    The JSON file's top-level object is expected to have a single root key
    (mirroring a Genesis2-style config root), e.g. ``{"HierarchyTop":
    {...}}``. The returned dict is stored as-is in
    ``ConfigHandler._param_db``; no structural translation is performed.
    """
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    with open(path, "r", encoding="utf-8") as fh:
        obj = json.load(fh)
    if not isinstance(obj, dict):
        raise ValueError(
            f"{path}: top-level JSON value must be an object, got "
            f"{type(obj).__name__}"
        )
    return obj


def write_json(tree: dict, path: str) -> None:
    """Serialise ``tree`` (JSON-native shape) to ``path``.

    Raises ValueError on ``_text`` keys or a cycle and TypeError on a value
    JSON cannot hold, naming the instance path and parameter when the cycle
    or value sits in a ``HierarchyTop`` parameter item. ``path`` is opened
    only after the whole tree has serialised, so a failed call leaves it
    untouched.
    """
    try:
        _check_no_text(tree)
        text = json.dumps(tree, indent=2, sort_keys=False)
    except (TypeError, ValueError) as exc:
        where = _locate_bad_param(tree.get("HierarchyTop"), ())
        if where is None:
            raise
        inst, name = where
        raise type(exc)(f"instance {inst!r}, parameter {name!r}: {exc}") from exc
    Path(path).write_text(text + "\n", encoding="utf-8")


def _locate_bad_param(node: Any, path: tuple[str, ...]) -> Optional[tuple[str, str]]:
    """``(dotted instance path, parameter name)`` of the first parameter item
    under ``node`` that JSON cannot hold, or None."""
    if not isinstance(node, dict):
        return None
    path = (*path, str(node.get("InstanceName", "")))
    for bucket in ("Parameters", "ImmutableParameters"):
        items = node.get(bucket)
        for item in items if isinstance(items, list) else ():
            try:
                json.dumps(item)
            except (TypeError, ValueError):
                name = item.get("Name") if isinstance(item, dict) else None
                return ".".join(path), str(name)
    subs = node.get("SubInstances")
    for sub in subs if isinstance(subs, list) else ():
        found = _locate_bad_param(sub, path)
        if found is not None:
            return found
    return None


def _check_no_text(value: Any, _seen: Optional[set] = None) -> None:
    if not isinstance(value, (dict, list)):
        return
    if _seen is None:
        _seen = set()
    if id(value) in _seen:
        raise ValueError("write_json: cyclic structure not representable as JSON")
    _seen.add(id(value))
    if isinstance(value, dict):
        if "_text" in value:
            raise ValueError(
                "write_json: '_text' keys are not representable in "
                "JSON-native shape"
            )
        for v in value.values():
            _check_no_text(v, _seen)
    else:
        for v in value:
            _check_no_text(v, _seen)
    _seen.discard(id(value))
