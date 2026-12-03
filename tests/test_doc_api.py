"""The settings table of the user guide's Python API section matches RunConfig and expand()."""

from __future__ import annotations

import re
from dataclasses import fields
from functools import cache
from pathlib import Path

import pytest

from genesispy import api, cli
from genesispy.run_config import OUTPUT_ONLY, WIDEN_FORMS, RunConfig

GUIDE = Path(__file__).resolve().parents[1] / "doc" / "user-guide.md"
REJECTED = OUTPUT_ONLY | {"input", "top", "top_name"}


@cache
def _rows() -> dict[str, dict[str, str]]:
    """The rows of the first table under ``### 16.3 Settings``, keyed by setting name."""
    lines = GUIDE.read_text().splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if ln.startswith("### 16.3 Settings"))
    except StopIteration:
        pytest.fail("the user guide has no heading '### 16.3 Settings'")
    table = []
    for line in lines[start + 1:]:
        if line.startswith("#"):
            break
        if line.startswith("|"):
            table.append(line)
        elif table:
            break
    cells = [[c.strip() for c in row.strip("|").split("|")] for row in table]
    header = [c.lower() for c in cells[0]]
    rows = {}
    for row in cells[2:]:
        entry = dict(zip(header, (c.strip("`") for c in row), strict=True))
        rows[entry["setting"]] = entry
    return rows


def _options() -> dict[str, set[str]]:
    """Option strings of the genesispy command per dest, deprecated spellings left out."""
    out: dict[str, set[str]] = {}
    for action in cli._build_parser()._actions:
        if action.help == "==SUPPRESS==":
            continue
        out.setdefault(action.dest, set()).update(action.option_strings)
    return out


NAMES = [f.name for f in fields(RunConfig)]


def test_every_setting_has_a_row() -> None:
    rows = set(_rows())
    assert rows == set(NAMES), (
        f"missing: {sorted(set(NAMES) - rows)}, extra: {sorted(rows - set(NAMES))}")


def test_rows_in_field_order() -> None:
    assert list(_rows()) == NAMES


@pytest.mark.parametrize("name", NAMES)
def test_accepted_mark(name: str) -> None:
    want = "no" if name in REJECTED else "yes"
    assert _rows()[name]["expand()"] == want, f"{name}: expand() column must be {want!r}"


@pytest.mark.parametrize("name", sorted(api.SETTING_TYPES))
def test_type_label(name: str) -> None:
    cell, want = _rows()[name]["type"], api.SETTING_TYPES[name]
    assert cell == want, f"{name}: type {cell!r}, SETTING_TYPES says {want!r}"


@pytest.mark.parametrize("name", NAMES)
def test_option(name: str) -> None:
    options = _options().get(name, set())
    cell = _rows()[name]["option"]
    if options:
        assert cell in options, f"{name}: option {cell!r} is not one of {sorted(options)}"
    else:
        assert cell == "-", f"{name}: no option has this dest, the cell must be '-'"


@pytest.mark.parametrize("name", NAMES)
def test_default(name: str) -> None:
    cell, want = _rows()[name]["default"], repr(getattr(RunConfig(), name))
    assert cell == want, f"{name}: default {cell!r}, want {want!r}"


def test_no_section_10a() -> None:
    text = GUIDE.read_text()
    assert not re.search(r"^## 10A", text, re.M)
    assert "10A" not in text


def test_widen_form_message_row() -> None:
    legal = ", ".join(repr(form) for form in WIDEN_FORMS)
    text = GUIDE.read_text()
    assert "`verilog_default_widen_form: VALUE is not one of CHOICES`" in text
    assert f"CHOICES is `{legal}`" in text
