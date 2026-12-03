"""The file lists and the path file describe the last run."""

from __future__ import annotations

import os
from pathlib import Path

from genesispy import cli

TOP = "//; N = parameter('N', 7)\nmodule `mname` ();\n  wire [`N`:0] w;\nendmodule\n"


def _gen(*extra: str) -> int:
    return cli.main(["-i", "top.vpy", "-t", "top", "--log", os.devnull, *extra])


def _check_target_touched(tmp_path: Path, target: Path, *extra: str) -> None:
    (tmp_path / "top.vpy").write_text(TOP)
    assert _gen(*extra) == 0
    top_v = tmp_path / "genesis_verif" / "top.v"
    old = target.stat().st_mtime_ns - 10_000_000_000
    os.utime(target, ns=(old, old))
    os.utime(tmp_path / "top.vpy")
    body = target.read_text()
    top_v_mtime = top_v.stat().st_mtime_ns
    assert _gen(*extra) == 0
    assert target.stat().st_mtime_ns > (tmp_path / "top.vpy").stat().st_mtime_ns
    assert target.read_text() == body
    assert top_v.stat().st_mtime_ns == top_v_mtime


def test_depend_target_touched(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _check_target_touched(tmp_path, tmp_path / "genesis_synth" / "top.vlist")


def test_depend_target_with_vf_out(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _check_target_touched(tmp_path, tmp_path / "x.vf", "--vf-out", "x.vf")


def test_stale_verif_list_removed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "top.vpy").write_text(TOP)
    verif = tmp_path / "genesis_synth" / "top.vlist.verif"
    assert _gen() == 0
    assert verif.is_file()
    assert _gen("--synth-top", "top") == 0
    assert not verif.exists()


def test_path_file_absolute(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "child.vpy").write_text("module `mname` (); endmodule\n")
    (tmp_path / "top.vpy").write_text(
        "//; c = generate('child', 'u_c')\nmodule `mname` ();\n  `c.instantiate()`;\nendmodule\n"
    )
    assert _gen("--src-path", "src", "--path", "paths.txt") == 0
    lines = (tmp_path / "paths.txt").read_text().splitlines()
    assert lines
    for line in lines:
        assert Path(line).is_absolute(), line
        assert Path(line).is_dir(), line


def test_failed_json_out_keeps_target_mtime(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "top.vpy").write_text(TOP)
    target = tmp_path / "genesis_synth" / "top.vlist"
    assert _gen() == 0
    old = target.stat().st_mtime_ns - 3600 * 1_000_000_000
    os.utime(target, ns=(old, old))
    (tmp_path / "top.vpy").write_text(
        "//; S = parameter('S', {1, 2})\nmodule `mname` ();\nendmodule\n"
    )
    assert _gen("--json-out", "h.json") == 1
    assert target.stat().st_mtime_ns == old
