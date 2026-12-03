"""expand(path) and gvpy FILE read the file they are given before any search directory."""

from __future__ import annotations

from pathlib import Path

import pytest

import genesispy
from genesispy import gvpy_cli

BLK = (
    "//; taps = parameter('TAPS', [1, 2])\n"
    "module `mname` ();\n// {label} taps: `taps`\nendmodule\n"
)


@pytest.fixture
def work(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "inc").mkdir()
    (tmp_path / "inc" / "blk.vpy").write_text(BLK.format(label="SHADOW"))
    return tmp_path


def test_gvpy_given_path_wins(work: Path, capsys) -> None:
    (work / "blk.vpy").write_text(BLK.format(label="GIVEN"))
    assert gvpy_cli.main(["--inc-path", "inc", "./blk.vpy", "--no-param-footer"]) == 0
    out = capsys.readouterr().out
    assert "// GIVEN taps" in out and "SHADOW" not in out, out


def test_expand_given_path_wins(work: Path) -> None:
    (work / "blk.vpy").write_text(BLK.format(label="GIVEN"))
    text = genesispy.expand("blk.vpy", inc_path=["inc"], param_footer=False)
    assert "// GIVEN taps" in text and "SHADOW" not in text, text


def test_expand_searches_on_miss(work: Path) -> None:
    text = genesispy.expand("blk.vpy", inc_path=["inc"], param_footer=False)
    assert "// SHADOW taps" in text, text
