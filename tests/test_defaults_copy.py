"""A list or dict from --defaults or a bare command-line value is a fresh copy per instance."""

from __future__ import annotations

from pathlib import Path

import genesispy
from genesispy.cli import parse_args
from genesispy.manager import Manager

FIR = (
    "//; SHIFT = parameter('SHIFT', 0)\n"
    "//; TAPS = parameter('TAPS', [1, 2])\n"
    "//; TAPS.append(0)\n"
    "module `mname` ();\n"
    "// `iname` SHIFT=`SHIFT` TAPS=`TAPS`\n"
    "endmodule\n"
)
TOP = (
    "module `mname` ();\n"
    "//; for i, n in enumerate(('a', 'b', 'c')):\n"
    "//;     u = unique_inst('fir', n, SHIFT=i)\n"
    "   `u.instantiate()` ();\n"
    "// `n` TAPS=`u.get_param('TAPS')`\n"
    "//; # endfor\n"
    "endmodule\n"
)


def _write(tmp_path: Path) -> None:
    (tmp_path / "top.vpy").write_text(TOP)
    (tmp_path / "fir.vpy").write_text(FIR)


def test_defaults_list_not_shared(tmp_path, monkeypatch):
    _write(tmp_path)
    (tmp_path / "d.py").write_text('BLOCK_PARAMS = {"fir": {"TAPS": [1, 2, 0]}}\n')
    monkeypatch.chdir(tmp_path)
    argv = ["--input", "top.vpy", "--input", "fir.vpy", "--top", "top", "--out-dir", "out",
            "--defaults", "d.py"]
    assert Manager(parse_args(argv)).execute() == 0
    text = "".join(p.read_text() for p in sorted((tmp_path / "out").glob("fir*.v")))
    for i, n in enumerate("abc"):
        assert f"// {n} SHIFT={i} TAPS=[1, 2, 0, 0]\n" in text


def test_parameter_values_not_shared(tmp_path, monkeypatch):
    _write(tmp_path)
    monkeypatch.chdir(tmp_path)
    text = genesispy.expand("top.vpy", src_path=[str(tmp_path)],
                            parameter_values={"TAPS": [1, 2, 0]}, params_global=True)
    for n in "abc":
        assert f"// {n} TAPS=[1, 2, 0, 0]\n" in text
