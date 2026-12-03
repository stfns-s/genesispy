"""``parameter(..., force=True)`` combined with a range on a name no keyword created."""

from __future__ import annotations

import os
from pathlib import Path

from genesispy.cli import parse_args
from genesispy.manager import Manager


def _gen_f1(tmp_path: Path, value: int) -> int:
    (tmp_path / "f1.vpy").write_text(
        f"//; N = parameter('N', {value}, force=True, min=1, max=8)\n"
        "module `mname` (); // `N`\n"
        "endmodule\n"
    )
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        args = parse_args(["-i", "f1.vpy", "-t", "f1", "--out-dir", "o1"])
        return Manager(args).execute()
    finally:
        os.chdir(cwd)


def test_force_with_min_on_new_name(tmp_path: Path) -> None:
    assert _gen_f1(tmp_path, 4) == 0
    assert "module f1 (); // 4" in (tmp_path / "o1" / "f1.v").read_text()


def test_force_out_of_range(tmp_path: Path, capfd) -> None:
    assert _gen_f1(tmp_path, 9) != 0
    err = capfd.readouterr().err
    assert "parameter 'N' value 9 above max 8" in err
    assert "KeyError" not in err
