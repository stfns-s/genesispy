"""Object values in the banner and the parameter footer print without a memory address."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from genesispy.unique_module import UniqueModule

from ._stubs import StubManager

SRC = str(Path(__file__).resolve().parents[1] / "src")

_DESIGN = {
    "topa.vpy": (
        "//; x = generate('leaf', 'x', W=4)\n"
        "//; a = generate('user', 'a', IFC=x)\n"
        "module `mname` ();\n"
        "endmodule\n"
    ),
    "leaf.vpy": (
        "//; W = parameter('W', 8)\n"
        "module `mname` (input [`W-1`:0] d);\n"
        "endmodule\n"
    ),
    "user.vpy": (
        "//; ifc = parameter('IFC', None)\n"
        "module `mname` (); // uses `ifc.mname`\n"
        "endmodule\n"
    ),
}


def _gen(work: Path, out: str) -> Path:
    for name, text in _DESIGN.items():
        (work / name).write_text(text)
    r = subprocess.run(
        [sys.executable, "-m", "genesispy.cli", "-i", "topa.vpy", "-i", "leaf.vpy",
         "-i", "user.vpy", "-t", "topa", "--out-dir", out],
        cwd=work, env={**os.environ, "PYTHONPATH": SRC}, capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr
    return work / out


class Top(UniqueModule):
    pass


class Plain:
    pass


def _banner_of(mod: UniqueModule) -> str:
    mod.to_verilog()
    return mod._outfile_handle.getvalue()


def test_banner_instance_value_is_its_path(tmp_path: Path) -> None:
    text = (_gen(tmp_path, "oa1") / "user_unq1.v").read_text()
    assert "//   IFC = topa.x\n" in text
    assert "0x" not in text


def test_output_identical_across_runs(tmp_path: Path) -> None:
    first = (_gen(tmp_path, "oa1") / "user_unq1.v").read_bytes()
    second = (_gen(tmp_path, "oa2") / "user_unq1.v").read_bytes()
    assert first == second


def test_banner_plain_object() -> None:
    top = Top(StubManager())
    top.override_param("OBJ", Plain())
    text = _banner_of(top)
    assert f"OBJ = <{Plain.__module__}.Plain object>" in text
    assert "0x" not in text


def test_banner_nested_instance() -> None:
    top = Top(StubManager())
    leaf = top.unique_inst(type("leaf", (UniqueModule,), {}), "x")
    top.override_param("L", [leaf, 3])
    top.override_param("D", {"k": (leaf, Plain())})
    text = _banner_of(top)
    path = "Top.x"
    assert f"L = [{path}, 3]" in text
    assert f"D = {{'k': ({path}, <{Plain.__module__}.Plain object>)}}" in text
    assert "0x" not in text


def test_footer_prints_instance_path() -> None:
    top = Top(StubManager())
    leaf = top.unique_inst(type("leaf", (UniqueModule,), {}), "x")
    top.override_param("L", [leaf, Plain()])
    top.emit_param_footer()
    text = top._outfile_handle.getvalue()
    assert f"L : [Top.x, <{Plain.__module__}.Plain object>]" in text
    assert "0x" not in text


def test_instance_path_helper() -> None:
    from genesispy.unique_module import instance_path

    top = Top(StubManager())
    leaf = top.unique_inst(type("leaf", (UniqueModule,), {}), "x")
    assert instance_path(leaf) == "Top.x"
    assert instance_path(3) is None


class Zed:
    pass


def test_banner_object_keys_sort_by_text() -> None:
    # Pick a Zed below a Plain in memory so a sort by id would put it first. The pool stays
    # alive, so the allocator cannot hand the same two slots back on every try.
    pool = [cls() for _ in range(20) for cls in (Zed, Plain)]
    zed = min((o for o in pool if isinstance(o, Zed)), key=id)
    plain = max((o for o in pool if isinstance(o, Plain)), key=id)
    assert id(zed) < id(plain)
    top = Top(StubManager())
    top.override_param("D", {zed: 1, plain: 2})
    text = _banner_of(top)
    mod = Plain.__module__
    assert f"D = {{<{mod}.Plain object>: 2, <{mod}.Zed object>: 1}}" in text


def test_cyclic_value_prints_without_id(tmp_path: Path) -> None:
    (tmp_path / "cyc.vpy").write_text(
        "//; x = [1, 2]\n"
        "//; x.append(x)\n"
        "//; d = {'k': 1}\n"
        "//; d['self'] = d\n"
        "//; C = parameter('C', x)\n"
        "//; D = parameter('D', d)\n"
        "module `mname` ();\n"
        "endmodule\n"
    )
    texts = []
    for out in ("o", "o2"):
        r = subprocess.run(
            [sys.executable, "-m", "genesispy.cli", "-i", "cyc.vpy", "-t", "cyc", "--out-dir", out],
            cwd=tmp_path, env={**os.environ, "PYTHONPATH": SRC}, capture_output=True, text=True,
        )
        assert r.returncode == 0, r.stderr
        texts.append((tmp_path / out / "cyc.v").read_bytes())
    text = texts[0].decode()
    assert "//   C : [1, 2, <Recursion on list>]       <- declaration default\n" in text
    assert "//   D : {'k': 1, 'self': <Recursion on dict>}  <- declaration default\n" in text
    assert texts[0] == texts[1]
