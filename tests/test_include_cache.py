"""include() parses and compiles a snippet once per run."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

import genesispy
from genesispy import cache, user_config
from genesispy.cli import parse_args
from genesispy.manager import Manager
from genesispy.template import parser

TOP = (
    "//; N = parameter('N', 32)\n"
    "module `mname` ();\n"
    "//; for i in range(N):\n"
    "//;     u = unique_inst('leaf', f'l{i}', W=i)\n"
    "   `u.instantiate()` ();\n"
    "//; # endfor\n"
    "endmodule\n"
)
LEAF = (
    "//; W = parameter('W', 0)\n"
    "module `mname` ();\n"
    "//; include('snip.vpy')\n"
    "endmodule\n"
)
SNIP = (
    "//; W = self.get_param('W')\n"
    "   wire [`W`:0] w;\n"
    "//; for k in range(3):\n"
    "   wire x`k`;\n"
    "//; # endfor\n"
)


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "top.vpy").write_text(TOP)
    (tmp_path / "leaf.vpy").write_text(LEAF)
    (tmp_path / "snip.vpy").write_text(SNIP)
    return tmp_path


@pytest.fixture
def snip_parses(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    real = parser.parse_vpy

    def counting(path, *args, **kwargs):
        if os.path.basename(path) == "snip.vpy":
            calls.append(path)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(parser, "parse_vpy", counting)
    return calls


def _generate() -> dict[str, str]:
    """Run once from a clean process state and return the output files by name."""
    cache.clear_all()
    shutil.rmtree("o", ignore_errors=True)
    argv = [
        "--top", "top", "--input", "top.vpy", "--input", "leaf.vpy",
        "--out-dir", "o", "--raw-dir", "o_raw",
    ]
    assert Manager(parse_args(argv)).execute() == 0
    return {p.name: p.read_text() for p in sorted(Path("o").iterdir()) if p.is_file()}


def test_include_parsed_once(work: Path, snip_parses: list[str]) -> None:
    files = _generate()
    assert sum(name.startswith("leaf_unq") for name in files) == 32
    assert len(snip_parses) == 1


def test_include_output_unchanged(work: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cached = _generate()
    real = user_config._include

    def uncached(path: str) -> None:
        user_config._INCLUDE_CODE.clear()
        real(path)

    monkeypatch.setattr(user_config, "_include", uncached)
    assert _generate() == cached


def test_include_cache_cleared_between_runs(work: Path) -> None:
    (work / "top.vpy").write_text(
        "module `mname` ();\n//; include('snip.vpy')\nendmodule\n"
    )
    (work / "snip.vpy").write_text("   // first text\n")
    assert "// first text" in genesispy.expand("top.vpy")
    (work / "snip.vpy").write_text("   // second text\n")
    text = genesispy.expand("top.vpy")
    assert "// second text" in text
    assert "// first text" not in text


def test_include_traceback_after_cache_hit(work: Path, snip_parses: list[str]) -> None:
    (work / "top.vpy").write_text(TOP.replace("32", "2"))
    (work / "snip.vpy").write_text(
        "   wire w;\n"
        "//; if self.get_param('W') == 1: raise ValueError('second include')\n"
    )
    with pytest.raises(ValueError, match="second include") as info:
        genesispy.expand("top.vpy")
    assert len(snip_parses) == 1
    assert any('snip.vpy", line 2' in note for note in info.value.__notes__)


def test_include_reparses_changed_snippet(work: Path) -> None:
    (work / "top.vpy").write_text(
        "//; import pathlib\n"
        "module `mname` ();\n"
        "//; for i in range(3):\n"
        "//;     pathlib.Path('gen_snip.vpy').write_text(f'  wire w{i};\\n')\n"
        "//;     include('gen_snip.vpy')\n"
        "//; # endfor\n"
        "endmodule\n"
    )
    text = genesispy.expand("top.vpy")
    assert [line.strip() for line in text.splitlines() if "wire" in line] == [
        "wire w0;", "wire w1;", "wire w2;",
    ]


def test_include_traceback_names_each_spelling(work: Path, snip_parses: list[str]) -> None:
    (work / "top.vpy").write_text(
        "module `mname` ();\n"
        "//; include('snip.vpy')\n"
        "//; include('./snip.vpy')\n"
        "endmodule\n"
    )
    (work / "snip.vpy").write_text(
        "   wire w;\n"
        "//; if getattr(self, '_seen', False): raise ValueError('second include')\n"
        "//; self._seen = True\n"
    )
    with pytest.raises(ValueError, match="second include") as info:
        genesispy.expand("top.vpy")
    assert len(snip_parses) == 1
    assert any('"./snip.vpy", line 2' in note for note in info.value.__notes__)
