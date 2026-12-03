"""A second cli.main() in one process starts from empty caches."""

from __future__ import annotations

import sys
from pathlib import Path

from genesispy import cache
from genesispy.cli import main

BLK = (
    "//; width = parameter('WIDTH', 8)\n//; taps = parameter('TAPS', [1, 2])\n"
    "module `mname` (input [`width-1`:0] d);\n// taps: `taps`\nendmodule\n"
)
TOP = (
    "//; n = parameter('N', 2)\nmodule `mname` ();\n//; for i in range(n):\n"
    "//;     c = generate('blk', f'u{i}', WIDTH=4+i)\n  `c.instantiate()` ();\n"
    "//; # endfor\nendmodule\n"
)


def test_cli_main_twice(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "blk.vpy").write_text(BLK)
    (tmp_path / "top.vpy").write_text(TOP)
    assert main(["-i", "top.vpy", "-t", "top", "--out-dir", "o1", "-p", "top.N=2"]) == 0
    assert main(["-i", "blk.vpy", "-t", "blk", "--out-dir", "o2", "-p", "blk.WIDTH=4"]) == 0
    o2 = sorted(p.name for p in (tmp_path / "o2").iterdir())
    assert o2 == ["blk.depend", "blk.v", "blk.vlist", "blk.vlist.verif", "genesispy_clean.sh"]
    assert (tmp_path / "o2" / "blk.vlist").read_text() == "o2/blk.v\n"
    assert "warning" not in capsys.readouterr().err


LEAF = "//; import leafcount\n//; leafcount.runs += 1\nmodule `mname` ();\nendmodule\n"
NESTED = (
    "//; from genesispy import cli\nmodule `mname` ();\n"
    "//; a = generate('leaf', 'u0')\n  `a.instantiate()` ();\n"
    "{call}"
    "//; b = generate('leaf', 'u1')\n  `b.instantiate()` ();\nendmodule\n"
)


def test_nested_cli_main_keeps_running_caches(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "leafcount.py").write_text("runs = 0\n")
    (tmp_path / "leaf.vpy").write_text(LEAF)
    (tmp_path / "other.vpy").write_text("module `mname` ();\nendmodule\n")
    call = '//; cli.main(["-i", "other.vpy", "-t", "other", "--out-dir", "o2"])\n'
    (tmp_path / "top.vpy").write_text(NESTED.format(call=call))
    (tmp_path / "plain.vpy").write_text(NESTED.format(call=""))
    argv = ["-t", "top", "--py-path", ".", "--out-dir", "o1"]
    assert main(["-i", "top.vpy", *argv]) == 0
    assert sys.modules["leafcount"].runs == 1
    nested = (tmp_path / "o1" / "top.v").read_text()
    cache.clear_all()
    (tmp_path / "top.vpy").rename(tmp_path / "nested.vpy")
    (tmp_path / "plain.vpy").rename(tmp_path / "top.vpy")
    assert main(["-i", "top.vpy", *argv[:-1], "ref"]) == 0
    assert nested == (tmp_path / "ref" / "top.v").read_text()
