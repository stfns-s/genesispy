"""Object-valued parameters: a clone keeps the source's value by reference, a
``UniqueModule`` value deduplicates by its instance path and module name, an immutable
standard value by its content, and any other object keyword never takes a dedup hit
(user guide 6.4)."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

from genesispy.cli import parse_args
from genesispy.manager import Manager
from genesispy.unique_module import UniqueModule

from ._stubs import StubManager


class _Top(UniqueModule):
    pass


class _Ifc(UniqueModule):
    pass


class _User(UniqueModule):
    def execute(self) -> None:  # type: ignore[override]
        self.parameter("IFC", None)
        super().execute()


def _users(n: int) -> tuple[UniqueModule, list[UniqueModule]]:
    top = _Top(StubManager())
    obj = top.unique_inst(_Ifc, "x")
    return obj, [top.unique_inst(_User, f"u{i}", IFC=obj) for i in range(n)]


def test_clone_shares_object_param() -> None:
    obj, users = _users(3)
    assert [u.get_param("IFC") is obj for u in users] == [True, True, True]


def test_object_param_scales() -> None:
    start = time.perf_counter()
    obj, users = _users(20)
    assert time.perf_counter() - start < 10.0
    assert all(u.get_param("IFC") is obj for u in users)


def test_module_valued_param_still_dedups() -> None:
    _, users = _users(3)
    assert {u.get_unique_module_name() for u in users} == {"_User_unq1"}


LEAF = (
    "//; cfg = parameter('CFG', None)\n"
    "module `mname` (input [`cfg.w-1`:0] d);\n"
    "endmodule\n"
)
TOP = (
    "//; class Cfg:\n"
    "//;     def __init__(self, w): self.w = w\n"
    "//; # endclass\n"
    "//; c = Cfg(4)\n"
    "//; a = generate('leaf', 'a', CFG=c)\n"
    "//; c.w = 16\n"
    "//; b = generate('leaf', 'b', CFG=c)\n"
    "module `mname` ();\n"
    "  `a.instantiate()` ();\n"
    "  `b.instantiate()` ();\n"
    "endmodule\n"
)


def test_mutated_object_not_deduped(tmp_path: Path) -> None:
    (tmp_path / "leaf.vpy").write_text(LEAF)
    (tmp_path / "top.vpy").write_text(TOP)
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        argv = ["-i", "top.vpy", "-i", "leaf.vpy", "-t", "top", "--out-dir", "out"]
        assert Manager(parse_args(argv)).execute() == 0
    finally:
        os.chdir(cwd)
    ports = {p.name: re.search(r"^module \w+ \((.*)\);", p.read_text(), re.M).group(1)
             for p in (tmp_path / "out").glob("leaf*.v")}
    assert ports == {"leaf_unq1.v": "input [3:0] d", "leaf_unq2.v": "input [15:0] d"}


def _leaf_files(tmp_path: Path, leaf: str, top: str) -> dict[str, str]:
    (tmp_path / "leaf.vpy").write_text(leaf)
    (tmp_path / "top.vpy").write_text(top)
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        argv = ["-i", "top.vpy", "-i", "leaf.vpy", "-t", "top", "--out-dir", "out"]
        assert Manager(parse_args(argv)).execute() == 0
    finally:
        os.chdir(cwd)
    return {p.name: p.read_text() for p in (tmp_path / "out").glob("leaf*.v")}


TOP_ABC = (
    "//; a = unique_inst('leaf', 'a'{kw_a})\n"
    "//; b = unique_inst('leaf', 'b'{kw_b})\n"
    "//; c = unique_inst('leaf', 'c'{kw_c})\n"
    "module `mname` ();\n"
    "`a.instantiate()` ();\n"
    "`b.instantiate()` ();\n"
    "`c.instantiate()` ();\n"
    "endmodule\n"
)


def _top_abc(head: str = "", kw_a: str = "", kw_b: str = "", kw_c: str = "") -> str:
    return head + TOP_ABC.format(kw_a=kw_a, kw_b=kw_b, kw_c=kw_c)


def test_fraction_default_dedups(tmp_path: Path) -> None:
    leaf = (
        "//; import fractions\n"
        "//; F = parameter('F', fractions.Fraction(1, 2))\n"
        "module `mname` ();\n"
        "// F=`F`\n"
        "endmodule\n"
    )
    assert sorted(_leaf_files(tmp_path, leaf, _top_abc())) == ["leaf_unq1.v"]


def test_object_default_dedups_on_equal_keywords(tmp_path: Path) -> None:
    leaf = (
        "//; class Opts:\n"
        "//;     pass\n"
        "//; # endclass\n"
        "//; O = parameter('O', Opts())\n"
        "//; W = parameter('W', 1)\n"
        "module `mname` ();\n"
        "// W=`W`\n"
        "endmodule\n"
    )
    files = _leaf_files(tmp_path, leaf, _top_abc(kw_a=", W=2", kw_b=", W=2", kw_c=", W=3"))
    assert sorted(files) == ["leaf_unq1.v", "leaf_unq2.v"]
    assert "// W=2\n" in files["leaf_unq1.v"] and "// W=3\n" in files["leaf_unq2.v"]


def test_enum_keyword_dedups_by_member(tmp_path: Path) -> None:
    leaf = (
        "//; M = parameter('M', None)\n"
        "module `mname` ();\n"
        "// M=`M.name`\n"
        "endmodule\n"
    )
    head = "//; import enum\n//; Mode = enum.Enum('Mode', 'FAST SLOW')\n"
    top = _top_abc(head, ", M=Mode.FAST", ", M=Mode.FAST", ", M=Mode.SLOW")
    files = _leaf_files(tmp_path, leaf, top)
    assert sorted(files) == ["leaf_unq1.v", "leaf_unq2.v"]
    assert "// M=FAST\n" in files["leaf_unq1.v"] and "// M=SLOW\n" in files["leaf_unq2.v"]


def test_int_enum_keyword_dedups_with_its_value(tmp_path: Path) -> None:
    leaf = (
        "//; M = parameter('M', 0)\n"
        "module `mname` ();\n"
        "// M=`int(M)`\n"
        "endmodule\n"
    )
    head = "//; import enum\n//; Lvl = enum.IntEnum('Lvl', 'LO HI')\n"
    top = _top_abc(head, ", M=Lvl.LO", ", M=1", ", M=Lvl.HI")
    files = _leaf_files(tmp_path, leaf, top)
    assert sorted(files) == ["leaf_unq1.v", "leaf_unq2.v"]
    assert "// M=1\n" in files["leaf_unq1.v"] and "// M=2\n" in files["leaf_unq2.v"]
