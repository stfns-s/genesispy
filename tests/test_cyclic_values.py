"""A list or dict that holds itself, as a ``unique_inst`` keyword or a signature input."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from genesispy.hashing import _canonical, _Opaque, dedup_signature, sha256_param_signature

SRC = str(Path(__file__).resolve().parents[1] / "src")


def _cycles() -> tuple[list, dict]:
    x: list = [1, 2]
    x.append(x)
    d: dict = {"k": 1}
    d["self"] = d
    return x, d


@pytest.mark.parametrize("which", [0, 1])
def test_cyclic_value_is_opaque_under_strict(which: int) -> None:
    v = _cycles()[which]
    with pytest.raises(_Opaque):
        _canonical(v, strict=True)
    assert dedup_signature("m", {"P": v}) is None


def test_cyclic_value_has_fixed_marker() -> None:
    x, d = _cycles()
    assert _canonical(x) == [1, 2, {"__cycle__": "list"}]
    assert _canonical(d) == {"k": 1, "self": {"__cycle__": "dict"}}
    assert sha256_param_signature("m", {"P": x}) == sha256_param_signature("m", {"P": _cycles()[0]})


def test_shared_value_is_no_cycle() -> None:
    s = [1]
    assert _canonical([s, s], strict=True) == [[1], [1]]


def test_cyclic_keyword_value(tmp_path: Path) -> None:
    (tmp_path / "leaf.vpy").write_text(
        "//; P = parameter('P', None)\n"
        "module `mname` ();\n"
        "endmodule\n"
    )
    (tmp_path / "top.vpy").write_text(
        "//; d = {'k': 1}\n"
        "//; d['self'] = d\n"
        "//; a = unique_inst('leaf', 'a', P=d)\n"
        "//; b = unique_inst('leaf', 'b', P=d)\n"
        "module `mname` ();\n"
        "   `a.instantiate()` ();\n"
        "   `b.instantiate()` ();\n"
        "endmodule\n"
    )
    r = subprocess.run(
        [sys.executable, "-m", "genesispy.cli", "-i", "top.vpy", "-i", "leaf.vpy",
         "-t", "top", "--out-dir", "o"],
        cwd=tmp_path, env={**os.environ, "PYTHONPATH": SRC}, capture_output=True, text=True,
    )
    assert "Traceback" not in r.stderr
    assert r.returncode == 0, r.stderr
    leaves = sorted(p.name for p in (tmp_path / "o").glob("leaf*.v"))
    assert len(leaves) == 2, leaves


def _deep(n: int) -> list:
    v: list = []
    for _ in range(n):
        v = [v]
    return v


def test_deep_value_is_opaque() -> None:
    v = _deep(sys.getrecursionlimit() + 100)
    assert dedup_signature("m", {"P": v}) is None
    assert sha256_param_signature("m", {"P": v}) == sha256_param_signature("m", {"P": _deep(5000)})


def _run_top(tmp_path: Path, body: str) -> subprocess.CompletedProcess:
    (tmp_path / "leaf.vpy").write_text(
        "//; P = parameter('P', None)\n"
        "module `mname` ();\n"
        "endmodule\n"
    )
    (tmp_path / "top.vpy").write_text(
        body
        + "//; a = unique_inst_param('leaf', 'a', P=v1)\n"
        "//; b = unique_inst_param('leaf', 'b', P=v2)\n"
        "module `mname` ();\n"
        "   `a.instantiate()` ();\n"
        "   `b.instantiate()` ();\n"
        "endmodule\n"
    )
    return subprocess.run(
        [sys.executable, "-m", "genesispy.cli", "-i", "top.vpy", "-i", "leaf.vpy",
         "-t", "top", "--out-dir", "o"],
        cwd=tmp_path, env={**os.environ, "PYTHONPATH": SRC}, capture_output=True, text=True,
    )


@pytest.mark.parametrize("body", [
    # A cycle against a user dict equal to the cycle's marker.
    "//; v1 = [1]\n//; v1.append(v1)\n//; v2 = [1, {'__cycle__': 'list'}]\n",
    "//; v1 = [1]\n//; v1.append(v1)\n//; v2 = v1\n",
    "//; v1 = v2 = object()\n",
], ids=["cycle_vs_marker", "same_cycle", "object"])
def test_param_value_without_content_form_gets_own_module(tmp_path: Path, body: str) -> None:
    r = _run_top(tmp_path, body)
    assert "Traceback" not in r.stderr
    assert r.returncode == 0, r.stderr
    assert "overwriting" not in r.stderr
    leaves = sorted(p.name for p in (tmp_path / "o").glob("leaf*.v"))
    assert len(leaves) == 2, leaves
