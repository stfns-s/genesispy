"""--clean and genesispy_clean.sh keep the templates and included files of the run."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from genesispy import cache
from genesispy.cli import main

TOP_INCLUDES = "module `mname` ();\n//; include('hdr/x.vpy')\nendmodule\n"
LEAF = "module `mname` ();\nendmodule\n"
TOP_GENERATES = (
    "module `mname` ();\n//; c = generate('leaf', 'u0')\n  `c.instantiate()` ();\nendmodule\n"
)
HDR_ARGV = ["-i", "top.vpy", "-t", "top", "--out-dir", "hdr"]


@pytest.fixture
def hdr(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "top.vpy").write_text(TOP_INCLUDES)
    (tmp_path / "hdr").mkdir()
    (tmp_path / "hdr" / "x.vpy").write_text("// header\n")
    return tmp_path


def _run(argv: list[str]) -> int:
    rc = main(argv)
    cache.clear_all()
    return rc


def _tree(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


def test_clean_script_keeps_included_source(hdr: Path) -> None:
    assert _run(HDR_ARGV) == 0
    assert (hdr / "hdr" / "top.v").is_file()
    r = subprocess.run(["sh", "hdr/genesispy_clean.sh"], cwd=hdr, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (hdr / "hdr" / "x.vpy").is_file()
    assert not (hdr / "hdr" / "top.v").exists()


def test_clean_flag_keeps_included_source(hdr: Path) -> None:
    assert _run(HDR_ARGV) == 0
    assert "hdr/x.vpy" in (hdr / "hdr" / "top.depend").read_text()
    assert _run([*HDR_ARGV, "--clean"]) == 0
    assert (hdr / "hdr" / "x.vpy").is_file()
    assert not (hdr / "hdr" / "top.v").exists()


def test_second_clean_flag_keeps_included_source(hdr: Path) -> None:
    (hdr / "hdr" / "notes.txt").write_text("notes\n")
    assert _run(HDR_ARGV) == 0
    assert _run([*HDR_ARGV, "--clean"]) == 0
    assert _run([*HDR_ARGV, "--clean"]) == 0
    assert _tree(hdr) == ["hdr", "hdr/notes.txt", "hdr/x.vpy", "top.vpy"]


def test_clean_script_then_clean_flag_keeps_included_source(hdr: Path) -> None:
    (hdr / "hdr" / "notes.txt").write_text("notes\n")
    assert _run(HDR_ARGV) == 0
    r = subprocess.run(["sh", "hdr/genesispy_clean.sh"], cwd=hdr, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert _run([*HDR_ARGV, "--clean"]) == 0
    assert _tree(hdr) == ["hdr", "hdr/notes.txt", "hdr/x.vpy", "top.vpy"]


def test_clean_flag_without_depend(hdr: Path) -> None:
    assert _run(HDR_ARGV) == 0
    (hdr / "hdr" / "top.depend").unlink()
    assert _run([*HDR_ARGV, "--clean"]) == 0
    # Without a .depend file --clean removes only the files the run names.
    assert _tree(hdr) == ["hdr", "hdr/x.vpy", "top.vpy"]


def test_clean_flag_removes_child_py(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    src = tmp_path / "src"
    src.mkdir()
    (src / "top.vpy").write_text(TOP_GENERATES)
    (src / "leaf.vpy").write_text(LEAF)
    argv = ["-i", "src/top.vpy", "--src-path", "src", "--top", "top", "--raw-dir", "src",
            "--synth-dir", "src", "--verif-dir", "src"]
    assert _run(argv) == 0
    assert (src / "leaf.py").is_file()
    assert _run([*argv, "--clean"]) == 0
    assert not (src / "leaf.py").exists()
    assert (src / "leaf.vpy").is_file()
    assert (src / "top.vpy").is_file()


def test_clean_flag_keeps_user_py_named_like_pyinclude(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "util.py").write_text("WIDTH = 4\n")
    src = tmp_path / "src"
    src.mkdir()
    (src / "util.py").write_text("# user file\n")
    (src / "top.vpy").write_text("//; pyinclude('lib/util.py')\nmodule `mname` ();\nendmodule\n")
    argv = ["-i", "src/top.vpy", "-t", "top", "--raw-dir", "src", "--synth-dir", "src",
            "--verif-dir", "src"]
    assert _run(argv) == 0
    assert _run([*argv, "--clean"]) == 0
    assert (src / "util.py").read_text() == "# user file\n"
    assert not (src / "top.py").exists()
    assert not (src / "top.v").exists()


def test_clean_flag_keeps_user_py_named_like_include(hdr: Path) -> None:
    (hdr / "raw").mkdir()
    (hdr / "raw" / "x.py").write_text("# user file\n")
    argv = [*HDR_ARGV, "--raw-dir", "raw", "--inc-path", "raw"]
    assert _run(argv) == 0
    assert (hdr / "raw" / "top.py").is_file()
    assert _run([*argv, "--clean"]) == 0
    assert (hdr / "raw" / "x.py").read_text() == "# user file\n"
    assert not (hdr / "raw" / "top.py").exists()
    assert (hdr / "hdr" / "x.vpy").is_file()


def test_clean_script_dash_path(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "top.vpy").write_text(LEAF)
    assert _run(["-i", "top.vpy", "-t", "top", "--out-dir=-o"]) == 0
    assert (tmp_path / "-o" / "top.v").is_file()
    body = (tmp_path / "-o" / "genesispy_clean.sh").read_text()
    rm_lines = [ln for ln in body.splitlines() if ln.startswith("rm ")]
    assert rm_lines
    assert all(" -- " in ln for ln in rm_lines), body
    r = subprocess.run(["sh", "./-o/genesispy_clean.sh"], cwd=tmp_path, capture_output=True,
                       text=True)
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / "-o").exists()


def test_clean_script_dash_path_shared_dir(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "-s").mkdir()
    (tmp_path / "-s" / "top.vpy").write_text(LEAF)
    assert _run(["--input=-s/top.vpy", "-t", "top", "--out-dir=-s"]) == 0
    body = (tmp_path / "-s" / "genesispy_clean.sh").read_text()
    assert "rmdir -- -s 2>/dev/null || true" in body.splitlines(), body
    assert all(" -- " in ln for ln in body.splitlines() if ln.startswith(("rm ", "rmdir "))), body
    r = subprocess.run(["sh", "./-s/genesispy_clean.sh"], cwd=tmp_path, capture_output=True,
                       text=True)
    assert r.returncode == 0, r.stderr
    assert sorted(p.name for p in (tmp_path / "-s").iterdir()) == ["top.vpy"]
