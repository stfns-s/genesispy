"""Native Python values given through ``RunConfig.parameter_values``."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import pytest

from genesispy import reporting
from genesispy.cli import parse_args
from genesispy.manager import Manager


def _elaborate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    body: str,
    values: dict,
    extra: Optional[list] = None,
) -> Manager:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "blk.vpy").write_text(f"module blk;\n{body}\nendmodule\n")
    args = parse_args(
        ["-i", "blk.vpy", "-t", "blk", "--raw-dir", "raw", "--log", "/dev/null", *(extra or [])]
    )
    args.parameter_values = values
    mgr = Manager(args)
    mgr.parse_files()
    mgr.elaborate()
    return mgr


def test_native_list_reaches_template(tmp_path, monkeypatch):
    body = '//; T = parameter("TAPS", [1])\nwire [`len(T)`-1:0] t;'
    mgr = _elaborate(tmp_path, monkeypatch, body, {"blk.TAPS": [6, 6, 8]})
    assert "wire [3-1:0] t;" in mgr._top_inst.get_output_text()


def test_native_value_is_not_coerced(tmp_path, monkeypatch):
    body = '//; S = parameter("S", 1)\n//; assert S == "8" and isinstance(S, str)\nwire w;'
    mgr = _elaborate(tmp_path, monkeypatch, body, {"blk.S": "8"})
    assert "wire w;" in mgr._top_inst.get_output_text()


def test_native_bare_name_needs_params_global(tmp_path, monkeypatch):
    body = '//; W = parameter("W", 1)\nwire [`W`:0] w;'
    with pytest.raises(reporting.ParameterError, match="no instance path"):
        _elaborate(tmp_path, monkeypatch, body, {"W": 5})


def test_native_bare_name_error_names_the_key(tmp_path, monkeypatch):
    with pytest.raises(reporting.ParameterError) as info:
        _elaborate(tmp_path, monkeypatch, "wire w;", {"W": 5})
    assert str(info.value) == (
        "parameter_values key 'W' has no instance path: write PATH.NAME or set params_global"
    )


@pytest.mark.parametrize("key, why", [
    ("blk..W", "empty path segment or empty name"),
    ("blk.", "empty path segment or empty name"),
    ("  ", "empty name"),
    ("blk.W:int", "colon not allowed"),
])
def test_malformed_native_key(tmp_path, monkeypatch, key, why):
    with pytest.raises(reporting.ParameterError) as info:
        _elaborate(tmp_path, monkeypatch, "wire w;", {key: 1})
    assert str(info.value).startswith(f"Malformed parameter_values key {key!r}: {why}")


def test_native_bare_name_with_params_global(tmp_path, monkeypatch):
    body = '//; W = parameter("W", 1)\nwire [`W`:0] w;'
    mgr = _elaborate(tmp_path, monkeypatch, body, {"W": 5}, ["--params-global"])
    assert "wire [5:0] w;" in mgr._top_inst.get_output_text()


def test_native_bare_value_is_not_coerced(tmp_path, monkeypatch):
    body = '//; S = parameter("S", 1)\n//; assert S == "8" and isinstance(S, str)\nwire w;'
    mgr = _elaborate(tmp_path, monkeypatch, body, {"S": "8"}, ["--params-global"])
    assert "wire w;" in mgr._top_inst.get_output_text()


def test_native_value_reaches_child_instance(tmp_path, monkeypatch):
    (tmp_path / "kid.vpy").write_text(
        '//; W = parameter("W", 1)\nmodule `mname` ();\n  // W=`W`\nendmodule\n'
    )
    body = "//; k = unique_inst('kid', 'k')\n`k.instantiate()` ();"
    mgr = _elaborate(tmp_path, monkeypatch, body, {"blk.k.W": [1, 2]})
    kid = mgr._top_inst.get_subinst("k")
    assert "// W=[1, 2]" in kid.get_output_text()


def test_unused_native_value_is_reported(tmp_path, monkeypatch):
    mgr = _elaborate(tmp_path, monkeypatch, "wire w;", {"blk.NOPE": 1})
    assert mgr.cfg_handler.report_unused() == [
        ("overrides", "override blk.NOPE was never used (--parameter)")
    ]


def test_native_key_is_stripped(tmp_path, monkeypatch):
    body = '//; W = parameter("W", 1)\nwire [`W`:0] w;'
    mgr = _elaborate(tmp_path, monkeypatch, body, {" blk.W ": 5})
    assert "wire [5:0] w;" in mgr._top_inst.get_output_text()


def test_p_spec_name_is_stripped(tmp_path, monkeypatch):
    body = '//; W = parameter("W", 1)\nwire [`W`:0] w;'
    mgr = _elaborate(tmp_path, monkeypatch, body, {}, ["-p", " blk.W =5"])
    assert "wire [5:0] w;" in mgr._top_inst.get_output_text()


def test_duplicate_across_both_stores_raises(tmp_path, monkeypatch):
    body = '//; W = parameter("W", 1)\nwire w;'
    with pytest.raises(reporting.ParameterError, match="Duplicate command-line parameter"):
        _elaborate(tmp_path, monkeypatch, body, {"blk.W": 2}, ["-p", "blk.W=1"])


def test_native_value_is_copied(tmp_path, monkeypatch):
    """The handler stores a copy, so template mutation never reaches the caller's list."""
    taps = [6, 6, 8]
    body = '//; T = parameter("TAPS", [1])\n//; T.append(0)\nwire [`len(T)`-1:0] t;'
    mgr = _elaborate(tmp_path, monkeypatch, body, {"blk.TAPS": taps})
    assert "wire [4-1:0] t;" in mgr._top_inst.get_output_text()
    assert taps == [6, 6, 8]


def test_p_bare_name_error_precedes_later_malformed_spec(tmp_path, monkeypatch):
    """-p errors are raised in input order: a bare name before a later spec without '='."""
    with pytest.raises(reporting.ParameterError, match="no instance path"):
        _elaborate(tmp_path, monkeypatch, "wire w;", {}, ["-p", "W=8", "-p", "foo"])


def test_p_duplicate_error_precedes_later_colon_spec(tmp_path, monkeypatch):
    """-p errors are raised in input order: a duplicate before a later NAME:TYPE spec."""
    extra = ["-p", "top.W=1", "-p", "top.W=2", "-p", "X:int=3"]
    with pytest.raises(reporting.ParameterError, match="Duplicate"):
        _elaborate(tmp_path, monkeypatch, "wire w;", {}, extra)
