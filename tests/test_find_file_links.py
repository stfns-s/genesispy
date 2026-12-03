"""A ``..`` after a symlink in an input or search path keeps its meaning."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from genesispy import cache
from genesispy.cli import main
from genesispy.output_writer import _MAX_LINK_HOPS, _path_dirs

TOP = "module `mname` ();\nendmodule\n"
MARKER = "// lexical-twin"


@pytest.fixture
def work(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.chdir(tmp_path)
    for d in ("real/deep", "real/x", "a"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "a" / "lnk").symlink_to("../real/deep")
    (tmp_path / "real" / "x" / "top.vpy").write_text(TOP)
    return tmp_path


def _run(argv: list[str]) -> int:
    rc = main(argv)
    cache.clear_all()
    return rc


def _prerequisites(depend: Path) -> list[str]:
    return [ln[:-1] for ln in depend.read_text().splitlines()[1:]]


def test_dotdot_after_link_reads_target(work: Path) -> None:
    (work / "a" / "x").mkdir()
    (work / "a" / "x" / "top.vpy").write_text(f"{MARKER}\n{TOP}")
    assert _run(["-i", "a/lnk/../x/top.vpy", "-t", "top"]) == 0
    assert MARKER not in (work / "genesis_verif" / "top.v").read_text()
    [prereq] = _prerequisites(work / "genesis_synth" / "top.depend")
    assert os.path.samefile(prereq, work / "real" / "x" / "top.vpy"), prereq


def test_dotdot_after_link_missing_lexical(work: Path) -> None:
    assert _run(["-i", "a/lnk/../x/top.vpy", "-t", "top"]) == 0
    assert (work / "genesis_verif" / "top.v").is_file()


def test_src_path_dotdot_after_link(work: Path) -> None:
    argv = ["--src-path", "a/lnk/../x", "-i", "top.vpy", "-t", "top", "--path", "dirs.txt"]
    assert _run(argv) == 0
    assert (work / "genesis_verif" / "top.v").is_file()
    for d in (work / "dirs.txt").read_text().splitlines():
        assert os.path.isdir(d), d


def test_cfg_dotdot_after_link(work: Path) -> None:
    (work / "real" / "x" / "top.vpy").write_text(
        "//; N = parameter('N', 1)\nmodule `mname` ();\n  wire [`N`:0] w;\nendmodule\n")
    (work / "real" / "x" / "c.cfg").write_text("configure('top.N', 7)\n")
    argv = ["-i", "real/x/top.vpy", "-t", "top", "--cfg", "a/lnk/../x/c.cfg"]
    assert _run(argv) == 0
    assert "wire [7:0] w;" in (work / "genesis_verif" / "top.v").read_text()


def test_plain_path_unchanged(work: Path) -> None:
    (work / "src").mkdir()
    (work / "src" / "top.vpy").write_text(TOP)
    assert _run(["-i", "src/top.vpy", "-t", "top"]) == 0
    depend = (work / "genesis_synth" / "top.depend").read_text()
    assert depend == "genesis_synth/top.vlist: src/top.vpy\nsrc/top.vpy:\n"


def _chain(base: Path, links: int) -> Path:
    """``l0 -> l1 -> ... -> l<links-1> -> target``, a directory."""
    (base / "target").mkdir()
    for i in range(links):
        nxt = f"l{i + 1}" if i + 1 < links else "target"
        (base / f"l{i}").symlink_to(nxt)
    return base / "l0" / "f"


def test_link_hops_cap(work: Path) -> None:
    base = work / "c"
    base.mkdir()
    # Up to the cap every link is followed, past it the next link is taken as a directory.
    within = _path_dirs(str(_chain(base, _MAX_LINK_HOPS)))
    assert within[-1] == str(base / "target")
    over = work / "d"
    over.mkdir()
    beyond = _path_dirs(str(_chain(over, _MAX_LINK_HOPS + 1)))
    assert beyond[-1] == str(over / f"l{_MAX_LINK_HOPS}")
    assert str(over / "target") not in beyond
