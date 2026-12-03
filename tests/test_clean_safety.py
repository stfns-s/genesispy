"""--clean, --stdout and genesispy_clean.sh keep user files in a directory the run shares."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from genesispy import cache
from genesispy.cli import main

TOP = "//; N = parameter('N', 1)\nmodule `mname` ();\n  wire [`N`:0] w;\nendmodule\n"


@pytest.fixture
def work(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "top.vpy").write_text(TOP)
    return tmp_path


def _run(argv: list[str]) -> int:
    rc = main(argv)
    cache.clear_all()
    return rc


def test_clean_out_dir_cwd_keeps_sources(work: Path) -> None:
    argv = ["-i", "top.vpy", "-t", "top", "--out-dir", "."]
    assert _run(argv) == 0
    assert (work / "top.v").is_file()
    assert _run([*argv, "--clean"]) == 0
    assert (work / "top.vpy").is_file()
    assert not (work / "top.v").exists()


def test_stdout_raw_dir_cwd_keeps_sources(work: Path, capsys) -> None:
    assert _run(["-i", "top.vpy", "-t", "top", "--raw-dir", ".", "--stdout"]) == 0
    assert "module top" in capsys.readouterr().out
    assert (work / "top.vpy").is_file()
    assert not (work / "top.py").exists()


def test_clean_dir_holding_input(work: Path) -> None:
    (work / "src").mkdir()
    (work / "top.vpy").rename(work / "src" / "top.vpy")
    argv = ["-i", "src/top.vpy", "-t", "top", "--out-dir", "src"]
    assert _run(argv) == 0
    assert (work / "src" / "top.v").is_file()
    assert _run([*argv, "--clean"]) == 0
    assert (work / "src" / "top.vpy").is_file()
    assert not (work / "src" / "top.v").exists()


@pytest.mark.parametrize("out_dir", ["link", "sub/.."])
def test_clean_symlink_and_dotdot(work: Path, out_dir: str) -> None:
    (work / "link").symlink_to(".")
    (work / "sub").mkdir()
    argv = ["-i", "top.vpy", "-t", "top", "--out-dir", out_dir]
    assert _run(argv) == 0
    assert _run([*argv, "--clean"]) == 0
    assert (work / "top.vpy").is_file()
    assert not (work / "top.v").exists()


def test_clean_script_unsafe_dir(work: Path) -> None:
    assert _run(["-i", "top.vpy", "-t", "top", "--out-dir", "."]) == 0
    body = (work / "genesispy_clean.sh").read_text()
    assert "rm -rf -- ." not in body.splitlines(), body
    r = subprocess.run(["sh", "genesispy_clean.sh"], cwd=work, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (work / "top.vpy").is_file()
    assert not (work / "top.v").exists()


def test_clean_dedicated_dir_removed(work: Path) -> None:
    argv = ["-i", "top.vpy", "-t", "top", "--out-dir", "out"]
    assert _run(argv) == 0
    (work / "out" / "keep.txt").write_text("x\n")
    assert _run([*argv, "--clean"]) == 0
    assert not (work / "out").exists()
    assert sorted(os.listdir(work)) == ["top.vpy"]


def test_clean_ancestor_of_input_dir(work: Path) -> None:
    (work / "src" / "sub").mkdir(parents=True)
    (work / "top.vpy").rename(work / "src" / "sub" / "top.vpy")
    argv = ["-i", "src/sub/top.vpy", "-t", "top", "--out-dir", "src"]
    assert _run(argv) == 0
    assert _run([*argv, "--clean"]) == 0
    assert (work / "src" / "sub" / "top.vpy").is_file()
    assert not (work / "src" / "top.v").exists()


def test_clean_script_ancestor_of_input_dir(work: Path) -> None:
    (work / "src" / "sub").mkdir(parents=True)
    (work / "top.vpy").rename(work / "src" / "sub" / "top.vpy")
    assert _run(["-i", "src/sub/top.vpy", "-t", "top", "--out-dir", "src"]) == 0
    body = (work / "src" / "genesispy_clean.sh").read_text()
    assert "rm -rf -- src" not in body.splitlines(), body
    r = subprocess.run(["sh", "src/genesispy_clean.sh"], cwd=work, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (work / "src" / "sub" / "top.vpy").is_file()
    assert not (work / "src" / "top.v").exists()


def test_clean_src_path_dir_keeps_child_template(work: Path) -> None:
    (work / "lib").mkdir()
    (work / "lib" / "leaf.vpy").write_text("module `mname` ();\nendmodule\n")
    (work / "top.vpy").write_text(
        "module `mname` ();\n//; c = generate('leaf', 'u0')\n  `c.instantiate()` ();\nendmodule\n"
    )
    argv = ["-i", "top.vpy", "-t", "top", "--src-path", "lib", "--out-dir", "lib"]
    assert _run(argv) == 0
    assert (work / "lib" / "leaf_unq1.v").is_file()
    assert _run([*argv, "--clean"]) == 0
    assert (work / "lib" / "leaf.vpy").is_file()
    assert sorted(p.name for p in (work / "lib").iterdir()) == ["leaf.vpy"]


def test_stdout_raw_dir_inc_path_keeps_include(work: Path, capsys) -> None:
    (work / "inc").mkdir()
    (work / "inc" / "snip.vpy").write_text("// snippet\n")
    (work / "top.vpy").write_text("module `mname` ();\n//; include('snip.vpy')\nendmodule\n")
    argv = ["-i", "top.vpy", "-t", "top", "--inc-path", "inc", "--raw-dir", "inc", "--stdout"]
    assert _run(argv) == 0
    assert "// snippet" in capsys.readouterr().out
    assert (work / "inc" / "snip.vpy").is_file()
    assert not (work / "inc" / "top.py").exists()


def test_clean_list_entries_outside_or_not_files_stay(work: Path) -> None:
    (work / "src").mkdir()
    (work / "top.vpy").rename(work / "src" / "top.vpy")
    argv = ["-i", "src/top.vpy", "-t", "top", "--out-dir", "src"]
    assert _run(argv) == 0
    (work / "keep.v").write_text("// mine\n")
    (work / "src" / "dir.v").mkdir()
    with (work / "src" / "top.vlist").open("a") as fh:
        fh.write("src/../keep.v\nsrc/dir.v\n")
    assert _run([*argv, "--clean"]) == 0
    assert (work / "keep.v").is_file()
    assert (work / "src" / "dir.v").is_dir()
    assert not (work / "src" / "top.v").exists()


def _symlinked_input(work: Path) -> list[str]:
    (work / "real").mkdir()
    (work / "src").mkdir()
    (work / "top.vpy").rename(work / "real" / "top.vpy")
    (work / "src" / "top.vpy").symlink_to("../real/top.vpy")
    (work / "src" / "notes.txt").write_text("mine\n")
    (work / "src" / "hand.vh").write_text("// mine\n")
    return ["-i", "src/top.vpy", "-t", "top", "--out-dir", "src"]


def _user_files_stay(work: Path) -> None:
    assert (work / "src" / "top.vpy").is_symlink()
    assert (work / "real" / "top.vpy").is_file()
    assert (work / "src" / "notes.txt").is_file()
    assert (work / "src" / "hand.vh").is_file()
    assert not (work / "src" / "top.v").exists()


def test_clean_symlinked_input_keeps_named_dir(work: Path) -> None:
    argv = _symlinked_input(work)
    assert _run(argv) == 0
    assert _run([*argv, "--clean"]) == 0
    _user_files_stay(work)


def test_clean_script_symlinked_input_keeps_named_dir(work: Path) -> None:
    assert _run(_symlinked_input(work)) == 0
    body = (work / "src" / "genesispy_clean.sh").read_text()
    assert "rm -rf -- src" not in body.splitlines(), body
    r = subprocess.run(["sh", "src/genesispy_clean.sh"], cwd=work, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    _user_files_stay(work)


def test_clean_symlinked_src_path_keeps_link_dir(work: Path) -> None:
    (work / "reallib").mkdir()
    (work / "reallib" / "leaf.vpy").write_text("module `mname` ();\nendmodule\n")
    (work / "a").mkdir()
    (work / "a" / "lib").symlink_to("../reallib")
    (work / "a" / "notes.txt").write_text("mine\n")
    (work / "top.vpy").write_text(
        "module `mname` ();\n//; c = generate('leaf', 'u0')\n  `c.instantiate()` ();\nendmodule\n"
    )
    argv = ["-i", "top.vpy", "-t", "top", "--src-path", "a/lib", "--out-dir", "a"]
    assert _run(argv) == 0
    assert _run([*argv, "--clean"]) == 0
    assert (work / "a" / "lib").is_symlink()
    assert (work / "a" / "notes.txt").is_file()
    assert (work / "reallib" / "leaf.vpy").is_file()
    assert not (work / "a" / "top.v").exists()


def test_clean_list_entry_without_output_extension_stays(work: Path) -> None:
    (work / "src").mkdir()
    (work / "top.vpy").rename(work / "src" / "top.vpy")
    argv = ["-i", "src/top.vpy", "-t", "top", "--out-dir", "src"]
    assert _run(argv) == 0
    (work / "src" / "notes.txt").write_text("mine\n")
    with (work / "src" / "top.vlist").open("a") as fh:
        fh.write("src/notes.txt\n")
    assert _run([*argv, "--clean"]) == 0
    assert (work / "src" / "notes.txt").is_file()
    assert not (work / "src" / "top.v").exists()


def test_clean_input_from_input_list_keeps_dir(work: Path) -> None:
    (work / "src").mkdir()
    (work / "top.vpy").rename(work / "src" / "top.vpy")
    (work / "src" / "notes.txt").write_text("mine\n")
    (work / "l.f").write_text("src/top.vpy\n")
    argv = ["-f", "l.f", "-t", "top", "--out-dir", "src"]
    assert _run(argv) == 0
    assert _run([*argv, "--clean"]) == 0
    assert (work / "src" / "top.vpy").is_file()
    assert (work / "src" / "notes.txt").is_file()
    assert not (work / "src" / "top.v").exists()


def _link_in_middle(work: Path) -> list[str]:
    (work / "real").mkdir()
    (work / "a").mkdir()
    (work / "top.vpy").rename(work / "real" / "top.vpy")
    (work / "a" / "lnk").symlink_to("../real")
    (work / "a" / "notes.txt").write_text("mine\n")
    return ["-i", "a/lnk/top.vpy", "-t", "top", "--out-dir", "a"]


def _link_dir_stays(work: Path) -> None:
    assert (work / "a" / "lnk").is_symlink()
    assert (work / "a" / "notes.txt").is_file()
    assert (work / "real" / "top.vpy").is_file()
    assert not (work / "a" / "top.v").exists()


def test_clean_link_in_middle_of_input_path(work: Path) -> None:
    argv = _link_in_middle(work)
    assert _run(argv) == 0
    assert _run([*argv, "--clean"]) == 0
    _link_dir_stays(work)


def test_clean_script_link_in_middle_of_input_path(work: Path) -> None:
    assert _run(_link_in_middle(work)) == 0
    body = (work / "a" / "genesispy_clean.sh").read_text()
    assert "rm -rf -- a" not in body.splitlines(), body
    r = subprocess.run(["sh", "a/genesispy_clean.sh"], cwd=work, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    _link_dir_stays(work)


def test_clean_link_in_middle_of_src_path(work: Path) -> None:
    (work / "reallib" / "sub").mkdir(parents=True)
    (work / "reallib" / "sub" / "leaf.vpy").write_text("module `mname` ();\nendmodule\n")
    (work / "a").mkdir()
    (work / "a" / "lnk").symlink_to("../reallib")
    (work / "a" / "notes.txt").write_text("mine\n")
    (work / "top.vpy").write_text(
        "module `mname` ();\n//; c = generate('leaf', 'u0')\n  `c.instantiate()` ();\nendmodule\n"
    )
    argv = ["-i", "top.vpy", "-t", "top", "--src-path", "a/lnk/sub", "--out-dir", "a"]
    assert _run(argv) == 0
    assert _run([*argv, "--clean"]) == 0
    assert (work / "a" / "lnk").is_symlink()
    assert (work / "a" / "notes.txt").is_file()
    assert (work / "reallib" / "sub" / "leaf.vpy").is_file()
    assert not (work / "a" / "top.v").exists()


@pytest.mark.parametrize("out_dir", ["a", "x", "real"])
def test_clean_dotdot_after_link_in_input_path(work: Path, out_dir: str) -> None:
    for d in ("a", "x", "real"):
        (work / d).mkdir()
        (work / d / "notes.txt").write_text("mine\n")
    (work / "top.vpy").rename(work / "x" / "top.vpy")
    (work / "a" / "lnk").symlink_to("../real")
    flags = ["-t", "top", "--out-dir", out_dir]
    assert _run(["-i", "x/top.vpy", *flags]) == 0
    assert (work / out_dir / "top.v").is_file()
    assert _run(["-i", "a/lnk/../x/top.vpy", *flags, "--clean"]) == 0
    for d in ("a", "x", "real"):
        assert (work / d / "notes.txt").is_file(), d
    assert (work / "a" / "lnk").is_symlink()
    assert (work / "x" / "top.vpy").is_file()
    assert not (work / out_dir / "top.v").exists()


def _read_through_lexical_collapse(work: Path) -> list[str]:
    for d in ("real", "x", "a/x"):
        (work / d).mkdir(parents=True)
    (work / "a" / "lnk").symlink_to("../real")
    (work / "x" / "top.vpy").write_text(TOP)
    (work / "top.vpy").rename(work / "a" / "x" / "top.vpy")
    (work / "x" / "notes.txt").write_text("mine\n")
    return ["-i", "a/lnk/../x/top.vpy", "-t", "top", "--out-dir", "x"]


def _read_file_stays(work: Path) -> None:
    assert (work / "x" / "top.vpy").is_file()
    assert (work / "x" / "notes.txt").is_file()
    assert (work / "a" / "x" / "top.vpy").is_file()
    assert not (work / "x" / "top.v").exists()


def test_clean_keeps_the_file_the_run_reads(work: Path) -> None:
    argv = _read_through_lexical_collapse(work)
    assert _run(argv) == 0
    assert _run([*argv, "--clean"]) == 0
    _read_file_stays(work)


def test_clean_script_keeps_the_file_the_run_reads(work: Path) -> None:
    assert _run(_read_through_lexical_collapse(work)) == 0
    body = (work / "x" / "genesispy_clean.sh").read_text()
    assert "rm -rf -- x" not in body.splitlines(), body
    r = subprocess.run(["sh", "x/genesispy_clean.sh"], cwd=work, capture_output=True,
                       text=True)
    assert r.returncode == 0, r.stderr
    _read_file_stays(work)


def _cfg_through_link(work: Path, out_dir: str) -> list[str]:
    for d in ("real/deep", "real/x", "a/x"):
        (work / d).mkdir(parents=True)
    (work / "a" / "lnk").symlink_to("../real/deep")
    (work / "real" / "x" / "c.cfg").write_text("configure('top.N', 7)\n")
    (work / "a" / "x" / "c.cfg").write_text("configure('top.N', 5)\n")
    (work / out_dir / "notes.txt").write_text("mine\n")
    argv = ["-i", "top.vpy", "-t", "top", "--cfg", "a/lnk/../x/c.cfg", "--out-dir", out_dir]
    assert _run(argv) == 0
    assert "wire [7:0] w;" in (work / out_dir / "top.v").read_text()
    return argv


def _clean_cfg_through_link(work: Path, out_dir: str, by_script: bool) -> None:
    argv = _cfg_through_link(work, out_dir)
    if by_script:
        r = subprocess.run(["sh", f"{out_dir}/genesispy_clean.sh"], cwd=work,
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    else:
        assert _run([*argv, "--clean"]) == 0
    assert (work / "real" / "x" / "c.cfg").is_file()


# The run reads real/x/c.cfg, so a/x is an unrelated output directory and goes whole.
@pytest.mark.parametrize("by_script", [False, True], ids=["clean", "script"])
def test_clean_cfg_twin_dir_through_link_removed(work: Path, by_script: bool) -> None:
    _clean_cfg_through_link(work, "a/x", by_script)
    assert not (work / "a" / "x").exists()


@pytest.mark.parametrize("by_script", [False, True], ids=["clean", "script"])
def test_clean_keeps_cfg_dir_through_link(work: Path, by_script: bool) -> None:
    _clean_cfg_through_link(work, "real/x", by_script)
    assert (work / "real" / "x" / "notes.txt").is_file()
    assert (work / "a" / "x" / "c.cfg").is_file()
    assert not (work / "real" / "x" / "top.v").exists()


def _listfile_input_through_link(work: Path) -> list[str]:
    _link_in_middle(work)
    (work / "l.f").write_text("--input a/lnk/top.vpy\n")
    return ["-f", "l.f", "-t", "top", "--out-dir", "a"]


def test_clean_listfile_input_through_link(work: Path) -> None:
    argv = _listfile_input_through_link(work)
    assert _run(argv) == 0
    assert _run([*argv, "--clean"]) == 0
    _link_dir_stays(work)


def test_clean_script_listfile_input_through_link(work: Path) -> None:
    assert _run(_listfile_input_through_link(work)) == 0
    body = (work / "a" / "genesispy_clean.sh").read_text()
    assert "rm -rf -- a" not in body.splitlines(), body
    r = subprocess.run(["sh", "a/genesispy_clean.sh"], cwd=work, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    _link_dir_stays(work)


def test_clean_listfile_src_path_through_link(work: Path) -> None:
    (work / "reallib" / "sub").mkdir(parents=True)
    (work / "reallib" / "sub" / "leaf.vpy").write_text("module `mname` ();\nendmodule\n")
    (work / "a").mkdir()
    (work / "a" / "lnk").symlink_to("../reallib")
    (work / "a" / "notes.txt").write_text("mine\n")
    (work / "top.vpy").write_text(
        "module `mname` ();\n//; c = generate('leaf', 'u0')\n  `c.instantiate()` ();\nendmodule\n"
    )
    (work / "l.f").write_text("--src-path a/lnk/sub\n--input top.vpy\n")
    argv = ["-f", "l.f", "-t", "top", "--out-dir", "a"]
    assert _run(argv) == 0
    assert _run([*argv, "--clean"]) == 0
    assert (work / "a" / "lnk").is_symlink()
    assert (work / "a" / "notes.txt").is_file()
    assert (work / "reallib" / "sub" / "leaf.vpy").is_file()
    assert not (work / "a" / "top.v").exists()


def test_clean_nested_listfile_through_link(work: Path) -> None:
    _link_in_middle(work)
    (work / "real" / "sub.f").write_text("--input top.vpy\n")
    (work / "l.f").write_text("--input-list a/lnk/sub.f\n")
    argv = ["-f", "l.f", "-t", "top", "--out-dir", "a"]
    assert _run(argv) == 0
    assert _run([*argv, "--clean"]) == 0
    _link_dir_stays(work)


# Path forms: (dirs, links, token, real, keep). ``token`` names the directory
# ``real`` that holds the input, ``keep`` lists the directories on the way, each tried as
# --out-dir. ``{base}`` is the absolute directory the tree is built in.
_FORMS = {
    "plain": (["k"], [], "k", "k", ["k"]),
    "link_last": (["k", "real"], [("k/lnk", "../real")], "k/lnk", "real", ["k", "real"]),
    "link_mid": (["k", "real/sub"], [("k/lnk", "../real")], "k/lnk/sub", "real/sub",
                 ["k", "real/sub"]),
    "link_first": (["real/k"], [("lnk", "real")], "lnk/k", "real/k", ["real/k"]),
    "leaf_link": (["k", "real"], [], "k", "real", ["k", "real"]),
    "dotdot_before_link": (["k/sub", "real"], [("k/lnk", "../real")], "k/sub/../lnk", "real",
                           ["k/sub", "k"]),
    "dotdot_after_link": (["a", "real/deep", "real/x"], [("a/lnk", "../real/deep")],
                          "a/lnk/../x", "real/x", ["a", "real/deep", "real/x"]),
    "link_chain": (["a", "k", "real"], [("a/lnk", "../k/lnk2"), ("k/lnk2", "../real")],
                   "a/lnk", "real", ["a", "k", "real"]),
    "abs_token": (["k", "real/sub"], [("k/lnk", "../real")], "{base}/k/lnk/sub", "real/sub",
                  ["k", "real/sub"]),
    "abs_link_target": (["k", "real"], [("k/lnk", "{base}/real")], "k/lnk", "real",
                        ["k", "real"]),
}

# How a path enters the run: (files in the named directory, arguments or listfile lines).
# ``{t}`` is the token of the form. A kind without top.vpy reads the one in the working
# directory.
_KINDS = {
    "input": ({"top.vpy": TOP}, ["-i", "{t}/top.vpy"]),
    "src_path": ({"top.vpy": TOP}, ["--src-path", "{t}", "-i", "top.vpy"]),
    "inc_path": ({"inc.vph": "// inc\n"}, ["--inc-path", "{t}", "-i", "top.vpy"]),
    "py_path": ({"helper.py": "X = 1\n"}, ["--py-path", "{t}", "-i", "top.vpy"]),
    "cfg_path": ({"c.cfg": ""}, ["--cfg-path", "{t}", "-i", "top.vpy"]),
    "cfg_through_cfg_path": ({"c.cfg": ""},
                             ["--cfg-path", "{t}", "--cfg", "c.cfg", "-i", "top.vpy"]),
    "cfg": ({"c.cfg": ""}, ["--cfg", "{t}/c.cfg", "-i", "top.vpy"]),
    "json_cfg": ({"c.json": '{"HierarchyTop": {}}\n'},
                 ["--json-cfg", "{t}/c.json", "-i", "top.vpy"]),
    "defaults": ({"d.json": "{}\n"}, ["--defaults", "{t}/d.json", "-i", "top.vpy"]),
    "lf_bare": ({"top.vpy": TOP}, ["{t}/top.vpy"]),
    "lf_input": ({"top.vpy": TOP}, ["--input {t}/top.vpy"]),
    "lf_src_path": ({"top.vpy": TOP}, ["--src-path {t}", "top.vpy"]),
    "lf_inc_path": ({"inc.vph": "// inc\n"}, ["--inc-path {t}", "top.vpy"]),
    "lf_nested": ({"sub.f": "--input top.vpy\n", "top.vpy": TOP}, ["--input-list {t}/sub.f"]),
}

# Listfile directives, which the run resolves with realpath against the listfile.
_KERNEL_KINDS = {"lf_input", "lf_src_path", "lf_inc_path", "lf_nested"}

# Kinds that name a directory only. A link inside it is no path the run names.
_DIR_ONLY_KINDS = {"inc_path", "py_path", "cfg_path", "lf_inc_path"}

# How the listfile is reached: (file, links, the -f argument). Directives join to the
# directory of the real file, a bare line to the working directory.
_REACHES = {
    "cwd": ("l.f", [], "l.f"),
    "subdir": ("lists/l.f", [], "lists/l.f"),
    "listfile_is_link": ("lists/real.f", [("l.f", "lists/real.f")], "l.f"),
    "link_before_listfile": ("lists/real.f", [("ll", "lists")], "ll/real.f"),
}
_REACH_FORMS = ("plain", "link_mid", "dotdot_after_link", "link_chain")


def _form_cases() -> list:
    cases = []
    for kind in _KINDS:
        for reach in (_REACHES if kind.startswith("lf_") else [None]):
            for form, spec in _FORMS.items():
                if reach not in (None, "cwd") and form not in _REACH_FORMS:
                    continue
                if form == "leaf_link" and kind in _DIR_ONLY_KINDS:
                    continue
                for keep in spec[4]:
                    name = f"{kind}-{reach}-{form}-{keep}" if reach else f"{kind}-{form}-{keep}"
                    cases.append(pytest.param(kind, reach, form, keep, id=name))
    return cases


def _tree_paths(root: Path) -> list[str]:
    found = []
    for cur, dirs, files in os.walk(root):
        found.extend(os.path.join(cur, n) for n in (*dirs, *files))
    return found


@pytest.mark.parametrize(("kind", "reach", "form", "keep"), _form_cases())
def test_clean_keeps_dir_on_named_path(work: Path, kind: str, reach, form: str,
                                       keep: str) -> None:
    dirs, links, token, real, _keeps = _FORMS[form]
    leaves, entry = _KINDS[kind]
    lf_file, lf_links, lf_arg = _REACHES[reach] if reach else (None, [], None)
    # A directive joins to the listfile's directory, anything else to the working directory.
    base = work / os.path.dirname(lf_file) if kind in _KERNEL_KINDS else work
    if "top.vpy" in leaves:
        (work / "top.vpy").unlink()
    for d in dirs:
        (base / d).mkdir(parents=True, exist_ok=True)
    for link, target in links:
        (base / link).symlink_to(target.format(base=base))
    for name, text in leaves.items():
        (base / real / name).write_text(text)
        if form == "leaf_link":
            (base / "k" / name).symlink_to(f"../real/{name}")
    if lf_file:
        (work / lf_file).parent.mkdir(exist_ok=True)
    for link, target in lf_links:
        (work / link).symlink_to(target)
    (base / keep / "notes.txt").write_text("mine\n")
    out_dir = os.path.relpath(base / keep, work)

    def argv(tok: str) -> list[str]:
        args = [a.format(t=tok.format(base=base)) for a in entry]
        if lf_file:
            (work / lf_file).write_text("\n".join(args) + "\n")
            args = ["-f", lf_arg]
        return [*args, "-t", "top", "--out-dir", out_dir]

    def kept() -> None:
        missing = [p for p in before if not os.path.lexists(p)]
        assert not missing, missing
        assert not (work / out_dir / "top.v").exists()

    gen = argv(token)
    before = _tree_paths(work)
    assert _run(gen) == 0
    assert (work / out_dir / "top.v").is_file()
    script = os.path.join(out_dir, "genesispy_clean.sh")
    r = subprocess.run(["sh", script], cwd=work, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    kept()
    assert _run(gen) == 0
    assert (work / out_dir / "top.v").is_file()
    assert _run([*argv(token), "--clean"]) == 0
    kept()
