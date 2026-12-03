"""Matching a template file against the registered extensions by longest suffix."""

from __future__ import annotations

from pathlib import Path

import pytest

from genesispy import cli, gvpy_cli
from genesispy.extensions import match_suffix


BODY = "module `mname` ();\nendmodule\n"


@pytest.mark.parametrize("name, registered, expected", [
    ("b.x.foo", [".x.foo"], ".x.foo"),
    ("b.x.foo", [".foo", ".x.foo"], ".x.foo"),
    ("b.x.foo", [".x.foo", ".foo"], ".x.foo"),
    ("b.foo", [".foo", ".x.foo"], ".foo"),
    ("B.X.FOO", [".x.foo"], ".x.foo"),
    ("dir.x.foo/b.foo", [".x.foo", ".foo"], ".foo"),
    ("b.bar", [".foo", ".x.foo"], None),
    (".foo", [".foo"], None),
])
def test_match_suffix(name, registered, expected):
    assert match_suffix(name, registered) == expected


def test_multidot_extension_alone_gvpy(tmp_path, monkeypatch, capsys):
    (tmp_path / "b.x.foo").write_text(BODY)
    monkeypatch.chdir(tmp_path)
    assert gvpy_cli.main(["--extension", ".x.foo=.v", "b.x.foo"]) == 0
    assert "module b ();" in capsys.readouterr().out


def test_multidot_extension_alone_input(tmp_path, monkeypatch):
    (tmp_path / "sp").mkdir()
    (tmp_path / "sp" / "b.x.foo").write_text(BODY)
    monkeypatch.chdir(tmp_path)
    rc = cli.main(["-i", "sp/b.x.foo", "--extension", ".x.foo=.v", "-t", "b",
                   "--out-dir", "ox", "--log", "/dev/null"])
    assert rc == 0
    assert "module b ();" in (tmp_path / "ox" / "b.v").read_text()


def test_multidot_extension_alone_src_path(tmp_path, monkeypatch):
    (tmp_path / "sp").mkdir()
    (tmp_path / "sp" / "b.x.foo").write_text(BODY)
    (tmp_path / "top.vpy").write_text(
        "//; W = parameter('W', 'my_blk')\n"
        "//; a = generate(W, 'a')\n"
        "module `mname` (); `a.instantiate()` ();\n"
        "endmodule\n"
    )
    monkeypatch.chdir(tmp_path)
    rc = cli.main(["-i", "top.vpy", "--src-path", "sp", "--extension", ".x.foo=.v", "-t", "top",
                   "-p", "top.W=b", "--out-dir", "oy", "--log", "/dev/null"])
    assert rc == 0
    assert "module b_unq1 ();" in (tmp_path / "oy" / "b_unq1.v").read_text()
    assert "b_unq1 a ();" in (tmp_path / "oy" / "top.v").read_text()


BOTH = ["--extension", ".x.foo=.xv:comment=#", "--extension", ".foo=.fv"]


@pytest.mark.parametrize("fname, banner", [("b.x.foo", "# Genesis-Py"), ("b.foo", "// Genesis-Py")])
def test_both_extensions_gvpy(tmp_path, monkeypatch, capsys, fname, banner):
    (tmp_path / fname).write_text(BODY)
    monkeypatch.chdir(tmp_path)
    assert gvpy_cli.main([*BOTH, fname]) == 0
    out = capsys.readouterr().out
    assert out.startswith(banner)
    assert "module b ();" in out


@pytest.mark.parametrize("top, product, banner", [
    ("b", "b.fv", "// Genesis-Py"),
    ("b_x", "b_x.xv", "# Genesis-Py"),
])
def test_both_extensions_genesispy(tmp_path: Path, monkeypatch, top, product, banner):
    (tmp_path / "b.foo").write_text(BODY)
    (tmp_path / "b.x.foo").write_text(BODY)
    monkeypatch.chdir(tmp_path)
    rc = cli.main(["-i", "b.foo", "-i", "b.x.foo", *BOTH, "-t", top, "--out-dir", "o",
                   "--log", "/dev/null"])
    assert rc == 0
    text = (tmp_path / "o" / product).read_text()
    assert text.startswith(banner)
    assert f"module {top} ();" in text


def test_clean_removes_the_raw_module_of_a_multidot_template(tmp_path, monkeypatch):
    (tmp_path / "b.x.foo").write_text(BODY)
    monkeypatch.chdir(tmp_path)
    argv = ["-i", "b.x.foo", "--extension", ".x.foo=.v", "-t", "b", "--out-dir", ".",
            "--raw-dir", ".", "--log", "/dev/null"]
    assert cli.main(argv) == 0
    assert (tmp_path / "b.py").is_file()
    assert "b.py" in (tmp_path / "genesispy_clean.sh").read_text()
    assert cli.main([*argv, "--clean"]) == 0
    assert not (tmp_path / "b.py").exists()
    assert (tmp_path / "b.x.foo").is_file()


def test_multidot_extension_expand(tmp_path):
    import genesispy

    src = tmp_path / "b.x.foo"
    src.write_text(BODY)
    text = genesispy.expand(src, extensions=[".x.foo=.v"], param_footer=False)
    assert "module b ();" in text


def test_pyinclude_rejects_a_multidot_template(tmp_path, monkeypatch, capsys):
    (tmp_path / "h.x.foo").write_text("x = 1\n")
    (tmp_path / "top.vpy").write_text("//; pyinclude('h.x.foo')\nmodule `mname` ();\nendmodule\n")
    monkeypatch.chdir(tmp_path)
    rc = cli.main(["-i", "top.vpy", "--extension", ".x.foo=.v", "-t", "top",
                   "--out-dir", "o", "--log", "/dev/null"])
    assert rc != 0
    assert "pyinclude: 'h.x.foo' is a template (.x.foo)" in capsys.readouterr().err
