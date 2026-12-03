"""genesispy.expand: one template expanded in-process."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

import genesispy
from genesispy.reporting import GenesisPyError, ParameterError, ParseError, UnusedError
from tests._api import BLK, cli_text

TWO = (
    '//; A = parameter("A", 1)\n//; B = parameter("B", 1)\n'
    "module `mname` ();\n  // A=`A` B=`B`\nendmodule\n"
)
SRC = str(Path(__file__).resolve().parents[1] / "src")


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "blk.vpy").write_text(BLK)
    return tmp_path


def listing(path: Path) -> list[str]:
    return sorted(p.name for p in path.iterdir())


def test_matches_cli_with_p_json_and_cfg(work):
    (work / "blk.vpy").write_text(
        '//; A = parameter("A", 1)\n//; B = parameter("B", 1)\n//; C = parameter("C", 1)\n'
        "module `mname` ();\n  // A=`A` B=`B` C=`C`\nendmodule\n"
    )
    cli_text(work, "blk", "-i", "blk.vpy", "-t", "blk", "--json-out", "snap.json")
    snap = json.loads((work / "snap.json").read_text())
    params = snap["HierarchyTop"]["Parameters"]
    params[:] = [p for p in params if p["Name"] != "C"]
    for p in params:
        if p["Name"] == "B":
            p["Val"] = 5
    (work / "blk.json").write_text(json.dumps(snap))
    (work / "blk.cfg").write_text("configure('blk.C', 7)\n")
    want = cli_text(work, "blk", "-i", "blk.vpy", "-t", "blk", "-p", "blk.A=2",
                    "-j", "blk.json", "--cfg", "blk.cfg")
    got = genesispy.expand("blk.vpy", parameter=["blk.A=2"], json_cfg="blk.json",
                           cfg=["blk.cfg"])
    assert got == want
    assert "A=2 B=5 C=7" in got


def test_writes_nothing_in_cwd(work):
    before = listing(work)
    genesispy.expand("blk.vpy", parameter=["blk.NOPE=1"])
    assert listing(work) == before


def test_no_temp_dir_remains(tmp_path, monkeypatch):
    work = tmp_path / "work"
    tmp = tmp_path / "tmp"
    work.mkdir()
    tmp.mkdir()
    (work / "blk.vpy").write_text(BLK)
    monkeypatch.chdir(work)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp))
    genesispy.expand("blk.vpy")
    assert listing(tmp) == []


def test_raw_dir_keeps_generated_python(work):
    genesispy.expand("blk.vpy", raw_dir="raw")
    assert (work / "raw" / "blk.py").exists()


def test_bare_parameter_name_accepted(work):
    assert "[16-1:0]" in genesispy.expand("blk.vpy", parameter=["WIDTH=16"])


def test_params_global_false_rejects_bare_name(work):
    with pytest.raises(ParameterError):
        genesispy.expand("blk.vpy", parameter=["WIDTH=16"], params_global=False)


def test_native_values(work):
    assert "[16-1:0]" in genesispy.expand("blk.vpy", parameter_values={"WIDTH": 16})
    (work / "two.vpy").write_text(TWO)
    both = genesispy.expand("two.vpy", parameter=["A=4"], parameter_values={"B": [1, 2]})
    assert "A=4 B=[1, 2]" in both


def test_defaults_file_and_entry(work):
    (work / "d.py").write_text("BLOCK_PARAMS = {'other': {'WIDTH': 12}, 'blk': {'WIDTH': 3}}\n")
    text = genesispy.expand("blk.vpy", defaults=["d.py"], defaults_entry="other")
    assert "[12-1:0]" in text


def test_name_renames_top(work):
    assert "module blk_a" in genesispy.expand("blk.vpy", "blk_a")


def test_non_identifier_stem_names_the_module(work):
    (work / "my-blk.vpy").write_text(BLK)
    assert "module my_blk" in genesispy.expand("my-blk.vpy")


def test_unmapped_top_extension(work):
    (work / "top.rdlpy").write_text(BLK)
    assert "module top" in genesispy.expand("top.rdlpy")


def test_top_text_only_no_child_files(work):
    (work / "kid.vpy").write_text("module `mname` ();\nendmodule\n")
    (work / "top.vpy").write_text(
        "//; k = unique_inst('kid', 'k')\nmodule `mname` ();\n`k.instantiate()` ();\nendmodule\n"
    )
    text = genesispy.expand("top.vpy", src_path=["."])
    assert "module top" in text
    assert "module kid" not in text


def test_unknown_setting_raises_typeerror(work):
    with pytest.raises(TypeError):
        genesispy.expand("blk.vpy", bogus=1)


@pytest.mark.parametrize("field", ["out_dir", "vf_out", "log", "input", "top", "top_name"])
def test_rejected_setting_raises_typeerror(work, field):
    with pytest.raises(TypeError):
        genesispy.expand("blk.vpy", **{field: "x"})


def test_parameter_string_raises_typeerror(work):
    with pytest.raises(TypeError):
        genesispy.expand("blk.vpy", parameter="WIDTH=16")


def test_caller_objects_not_mutated(work):
    (work / "two.vpy").write_text(TWO)
    params = ["A=4"]
    strict = ["overrides"]
    values = {"B": 6}
    genesispy.expand("two.vpy", parameter=params, strict_unused=strict, parameter_values=values)
    assert (params, strict, values) == (["A=4"], ["overrides"], {"B": 6})


def test_syntax_error_is_parse_error(work):
    (work / "bad.vpy").write_text("module `mname` ();\n//; if W > 3\nendmodule\n")
    with pytest.raises(ParseError) as info:
        genesispy.expand("bad.vpy")
    assert "bad.vpy:2" in str(info.value)


def test_template_exception_keeps_type(work):
    (work / "boom.vpy").write_text('module `mname` ();\n//; x = {}["nokey"]\nendmodule\n')
    with pytest.raises(KeyError) as info:
        genesispy.expand("boom.vpy")
    assert any('boom.vpy", line 2' in n for n in info.value.__notes__)


def test_template_error_call(work):
    (work / "err.vpy").write_text('//; error("my message")\nmodule `mname` ();\nendmodule\n')
    with pytest.raises(GenesisPyError, match="my message"):
        genesispy.expand("err.vpy")


def test_strict_unused_notes(work):
    with pytest.raises(UnusedError) as info:
        genesispy.expand("blk.vpy", parameter=["NOPE=1"], strict_unused=["overrides"])
    assert any("NOPE" in n for n in info.value.__notes__)


def test_strict_unused_prints_held_warning_only(work, capsys):
    (work / "d.py").write_text("BLOCK_PARAMS = {'ghost': {'WIDTH': 3}}\n")
    with pytest.raises(UnusedError):
        genesispy.expand("blk.vpy", parameter=["NOPE=1"], defaults=["d.py"],
                         strict_unused=["overrides"])
    err = capsys.readouterr().err
    assert "warning:" in err and "ghost" in err
    assert "error:" not in err and "NOPE" not in err


def test_failing_call_prints_no_error_text(work, capsys):
    (work / "bad.vpy").write_text("module `mname` ();\n//; if W > 3\nendmodule\n")
    (work / "boom.vpy").write_text('module `mname` ();\n//; x = {}["nokey"]\nendmodule\n')
    (work / "err.vpy").write_text('//; error("my message")\nmodule `mname` ();\nendmodule\n')
    for name, kind in (("bad.vpy", ParseError), ("boom.vpy", KeyError),
                       ("err.vpy", GenesisPyError)):
        with pytest.raises(kind) as info:
            genesispy.expand(name)
        assert type(info.value) is kind
    assert capsys.readouterr().err == ""


def test_warning_creates_no_log_file(work, capsys):
    genesispy.expand("blk.vpy", parameter=["blk.NOPE=1"])
    assert "warning:" in capsys.readouterr().err
    assert "genesispy.log" not in listing(work)


def test_sys_path_unchanged(work):
    (work / "lib").mkdir()
    before = list(sys.path)
    genesispy.expand("blk.vpy", py_path=["lib"])
    assert list(sys.path) == before


def test_second_call_is_independent(work):
    genesispy.expand("blk.vpy", parameter=["WIDTH=4"])
    assert "[16-1:0]" in genesispy.expand("blk.vpy", parameter=["WIDTH=16"])


def test_helper_module_reimported_per_py_path(work):
    for d, v in (("lib_a", 1), ("lib_b", 2)):
        (work / d).mkdir()
        (work / d / "helper.py").write_text(f"VALUE = {v}\n")
    (work / "h.vpy").write_text(
        "//; import helper\nmodule `mname` ();\n  // V=`helper.VALUE`\nendmodule\n"
    )
    assert "V=1" in genesispy.expand("h.vpy", py_path=["lib_a"])
    assert "V=2" in genesispy.expand("h.vpy", py_path=["lib_b"])
    assert "helper" not in sys.modules


def test_nested_call_raises(work):
    (work / "nest.vpy").write_text(
        "//; import genesispy\n"
        '//; genesispy.expand("blk.vpy")\nmodule `mname` ();\nendmodule\n'
    )
    with pytest.raises(GenesisPyError, match="already running"):
        genesispy.expand("nest.vpy")
    assert "module blk" in genesispy.expand("blk.vpy")


def test_import_of_lib_does_not_load_engine():
    code = "import sys, genesispy.lib.verilog; print('genesispy.manager' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], env={"PYTHONPATH": SRC},
                         capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_absolute_path_from_other_directory(work):
    (work / "sub").mkdir()
    (work / "sub" / "blk.vpy").write_text(BLK.replace("8", "5"))
    path = str(work / "sub" / "blk.vpy")
    want = cli_text(work, "blk", "-i", path, "-t", "blk")
    assert "[5-1:0]" in want
    assert genesispy.expand(path) == want


def test_call_after_failure_succeeds(work):
    lib = work / "lib"
    lib.mkdir()
    (lib / "helper.py").write_text("VALUE = 1\n")
    (work / "h.vpy").write_text(
        '//; import helper\n//; raise KeyError("boom")\nmodule `mname` ();\nendmodule\n'
    )
    before = list(sys.path)
    with pytest.raises(KeyError):
        genesispy.expand("h.vpy", py_path=[str(lib)])
    assert list(sys.path) == before
    assert "helper" not in sys.modules
    assert "module blk" in genesispy.expand("blk.vpy")


def test_illegal_name_raises(work):
    with pytest.raises(GenesisPyError):
        genesispy.expand("blk.vpy", "1bad")


def test_callers_module_survives_name_clash(work, monkeypatch):
    import types

    (work / "lib").mkdir()
    (work / "lib" / "helper.py").write_text("VALUE = 1\n")
    # The caller's module claims a file in the call's own directory: only its presence before
    # the call keeps it.
    callers = types.ModuleType("helper")
    callers.__file__ = str(work / "lib" / "helper.py")
    callers.VALUE = 0
    monkeypatch.setitem(sys.modules, "helper", callers)
    (work / "h.vpy").write_text(HELPER_TOP)
    assert "// V=0" in genesispy.expand("h.vpy", py_path=["lib"])
    assert sys.modules["helper"] is callers


def test_refused_inside_running_command_leaves_state(work):
    from genesispy import cache

    cache.MODULE_CACHE["sentinel"] = object()
    cache.ELABORATING = True
    before = list(sys.path)
    try:
        with pytest.raises(GenesisPyError, match="a command run is active"):
            genesispy.expand("blk.vpy")
        assert "sentinel" in cache.MODULE_CACHE
        assert cache.ELABORATING is True
        assert list(sys.path) == before
    finally:
        cache.ELABORATING = False
    from genesispy import api
    assert not api._LOCK.locked()


def test_caught_refusal_does_not_change_command_output(work):
    from genesispy import cli

    (work / "kid.vpy").write_text(
        '//; N = parameter("N", 1)\nmodule `mname` ();\n  // N=`N`\nendmodule\n'
    )
    (work / "top.vpy").write_text(
        "//; k = unique_inst('kid', 'k', N=2)\n"
        "//; try:\n"
        "//;     import genesispy\n"
        "//;     genesispy.expand('blk.vpy')\n"
        "//; except Exception:\n"
        "//;     pass\n"
        "//; # endtry\n"
        "//; k2 = unique_inst('kid', 'k2', N=3)\n"
        "module `mname` ();\n`k.instantiate()` ();\n`k2.instantiate()` ();\nendmodule\n"
    )
    rc = cli.main(["-i", "top.vpy", "-t", "top", "--out-dir", "o", "--raw-dir", "r",
                   "--log", "/dev/null"])
    assert rc == 0
    top = (work / "o" / "top.v").read_text()
    assert "kid_unq1" in top and "kid_unq2" in top
    assert sorted(p.name for p in (work / "o").glob("kid*.v")) == ["kid_unq1.v", "kid_unq2.v"]


def test_bad_py_path_releases_lock(work):
    from genesispy import api

    with pytest.raises(TypeError):
        genesispy.expand("blk.vpy", py_path=[1])
    assert not api._LOCK.locked()
    assert "module blk" in genesispy.expand("blk.vpy")


def test_chdir_in_template_still_removes_helper(work):
    (work / "lib").mkdir()
    (work / "lib" / "helper.py").write_text("VALUE = 1\n")
    (work / "elsewhere").mkdir()
    (work / "h.vpy").write_text(
        "//; import os, helper\n"
        f"//; os.chdir({str(work / 'elsewhere')!r})\n"
        "module `mname` ();\nendmodule\n"
    )
    genesispy.expand("h.vpy", py_path=["lib"])
    assert "helper" not in sys.modules


def test_namespace_package_removed(work):
    (work / "lib" / "nspkg").mkdir(parents=True)
    (work / "lib" / "nspkg" / "mod.py").write_text("VALUE = 7\n")
    (work / "h.vpy").write_text(
        "//; import nspkg.mod\nmodule `mname` ();\n  // V=`nspkg.mod.VALUE`\nendmodule\n"
    )
    assert "// V=7" in genesispy.expand("h.vpy", py_path=["lib"])
    assert not {"nspkg", "nspkg.mod"} & set(sys.modules)


def test_non_string_sys_path_entry(work):
    (work / "t.vpy").write_text("//; import sys\n//; sys.path.append(3)\n" + BLK)
    assert "module t" in genesispy.expand("t.vpy")
    assert 3 not in sys.path


@pytest.mark.parametrize("entry", ["", ".", "lib"])
def test_relative_entry_added_by_a_template(work, monkeypatch, entry: str):
    for d, tag in (("a", "A"), ("b", "B")):
        home = work / d / entry
        home.mkdir(parents=True, exist_ok=True)
        (home / "hlp.py").write_text(f"TAG = {tag!r}\n")
        (work / d / "t.vpy").write_text(
            f"//; import sys\n//; sys.path.insert(0, {entry!r})\n//; import hlp\n"
            "// tag `hlp.TAG`\n" + BLK
        )
    try:
        monkeypatch.chdir(work / "a")
        assert "// tag A" in genesispy.expand("t.vpy")
        monkeypatch.chdir(work / "b")
        assert "// tag B" in genesispy.expand("t.vpy")
        assert "hlp" not in sys.modules
    finally:
        sys.modules.pop("hlp", None)


HOST_WITH_CWD_ENTRY = (
    "import os, sys\n"
    "import genesispy\n"
    "assert sys.path[0] == ''\n"
    "import hostmod\n"
    "for d in ('d1', 'd2'):\n"
    "    os.chdir(d)\n"
    "    print(genesispy.expand('t.vpy').splitlines()[2])\n"
    "    os.chdir('..')\n"
    "print('helper' in sys.modules, 'hostmod' in sys.modules)\n"
)


@pytest.mark.parametrize("insert", [True, False])
def test_relative_entry_already_in_sys_path_is_the_calls_own(tmp_path, insert):
    (tmp_path / "hostmod.py").write_text("")
    add = "//; sys.path.insert(0, '')\n" if insert else ""
    for d in ("d1", "d2"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "helper.py").write_text(f"VAL = {d!r}\n")
        (tmp_path / d / "t.vpy").write_text(
            f"//; import sys\n{add}//; import helper, hostmod\n"
            "module `mname` (); // `helper.VAL`\nendmodule\n"
        )
    out = subprocess.run([sys.executable, "-B", "-c", HOST_WITH_CWD_ENTRY], cwd=tmp_path,
                         env={"PYTHONPATH": SRC}, capture_output=True, text=True, check=True)
    assert out.stdout.splitlines() == [
        "module t (); // d1", "module t (); // d2", "False True"]


SW = (
    "//; from genesispy.lib.verilog import sext\n"
    "module `mname` (input [3:0] a, output [7:0] y);\n"
    '  assign y = `sext("a", 4, 8)`;\n'
    "endmodule\n"
)
CALLS_EXPAND = (
    "import sys\n"
    "import genesispy\n"
    "from genesispy.reporting import GenesisPyError\n"
    "try:\n"
    "    genesispy.expand('blk.vpy')\n"
    "    print('ran', file=sys.stderr)\n"
    "except GenesisPyError as exc:\n"
    "    print('refused:', exc, file=sys.stderr)\n"
)


def _cli_run(work, capsys, cfg):
    from genesispy import cache, cli

    cache.clear_all()
    rc = cli.main(["-i", "sw.vpy", "-t", "sw", "--verilog-default-widen-form", "cast",
                   "--cfg", cfg, "--log", "my.log", "-p", "sw.NOPE=1",
                   "--out-dir", "o", "--raw-dir", "r"])
    log = work / "my.log"
    got = (rc, capsys.readouterr(), (work / "o" / "sw.v").read_text(),
           log.read_text() if log.exists() else None)
    log.unlink(missing_ok=True)
    return got


def test_refused_in_command_cfg_leaves_command_unchanged(work, capsys):
    (work / "sw.vpy").write_text(SW)
    (work / "calls.cfg").write_text(CALLS_EXPAND)
    (work / "plain.cfg").write_text("import genesispy\n")
    rc, out, text, log = _cli_run(work, capsys, "calls.cfg")
    want_rc, want_out, want_text, want_log = _cli_run(work, capsys, "plain.cfg")
    assert "refused: genesispy: a command run is active" in out.err
    assert out.err.replace(out.err.splitlines()[0] + "\n", "", 1) == want_out.err
    assert (rc, out.out, text, log) == (want_rc, want_out.out, want_text, want_log)
    assert "8'(signed'(a))" in text and "sw.NOPE" in log


def test_refused_in_gvpy_defaults_file(work, capsys, monkeypatch):
    from genesispy import gvpy_cli

    monkeypatch.setattr(sys, "path", list(sys.path))
    (work / "calls.py").write_text(CALLS_EXPAND + "BLOCK_PARAMS = {'blk': {'WIDTH': 3}}\n")
    (work / "plain.py").write_text("BLOCK_PARAMS = {'blk': {'WIDTH': 3}}\n")
    rc = gvpy_cli.main(["--defaults", "calls.py", "blk.vpy"])
    got = capsys.readouterr()
    want_rc = gvpy_cli.main(["--defaults", "plain.py", "blk.vpy"])
    want = capsys.readouterr()
    assert got.err.startswith("refused: genesispy: a command run is active")
    assert (rc, got.out) == (want_rc, want.out)
    assert "[3-1:0]" in got.out


def test_refused_in_cfg_of_manager_execute(work, capsys):
    from genesispy import cache
    from genesispy.cli import parse_args
    from genesispy.manager import Manager

    (work / "calls.cfg").write_text(CALLS_EXPAND)
    argv = ["-i", "blk.vpy", "-t", "blk", "--cfg", "calls.cfg", "--log", "/dev/null",
            "--out-dir", "o", "--raw-dir", "r"]
    rc = Manager(parse_args(argv)).execute()
    assert rc == 0
    assert "refused: genesispy: a command run is active" in capsys.readouterr().err
    assert (work / "o" / "blk.v").is_file()
    assert not cache.RUN_ACTIVE


def test_refused_after_nested_gvpy_in_command_cfg(work, capsys, monkeypatch):
    from genesispy import cache, cli

    monkeypatch.setattr(sys, "path", list(sys.path))
    (work / "calls.cfg").write_text(
        "from genesispy import gvpy_cli\n"
        "gvpy_cli.main(['blk.vpy'])\n" + CALLS_EXPAND
    )
    rc = cli.main(["-i", "blk.vpy", "-t", "blk", "--cfg", "calls.cfg", "--log", "/dev/null",
                   "--out-dir", "o", "--raw-dir", "r"])
    assert rc == 0
    assert "refused: genesispy: a command run is active" in capsys.readouterr().err
    assert not cache.RUN_ACTIVE


def test_edited_helper_seen_by_next_call(work):
    import os

    # An absolute path: sys.path_importer_cache keeps a finder per relative entry across tests.
    lib = work / "lib"
    lib.mkdir()
    helper = lib / "helper.py"
    helper.write_text("VALUE = 1\n")
    (work / "h.vpy").write_text(
        "//; import helper\nmodule `mname` ();\n  // V=`helper.VALUE`\nendmodule\n"
    )
    assert "V=1" in genesispy.expand("h.vpy", py_path=[str(lib)])
    stamp = helper.stat().st_mtime_ns
    helper.write_text("VALUE = 2\n")
    os.utime(helper, ns=(stamp, stamp))
    assert "V=2" in genesispy.expand("h.vpy", py_path=[str(lib)])


def test_no_bytecode_written_in_cwd(work):
    (work / "lib_nopyc").mkdir()
    (work / "lib_nopyc" / "helper.py").write_text("VALUE = 1\n")
    (work / "h.vpy").write_text("//; import helper\nmodule `mname` ();\nendmodule\n")
    genesispy.expand("h.vpy", py_path=["lib_nopyc"])
    genesispy.expand("h.vpy", py_path=["lib_nopyc"], raw_dir="rawfix")
    assert list(work.rglob("__pycache__")) == []


def test_bytecode_flag_set_during_call_and_restored(work, monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    (work / "f.vpy").write_text(
        "//; import sys\nmodule `mname` ();\n  // B=`sys.dont_write_bytecode`\nendmodule\n"
    )
    assert "B=True" in genesispy.expand("f.vpy")
    assert sys.dont_write_bytecode is False
    (work / "err.vpy").write_text('//; error("my message")\nmodule `mname` ();\nendmodule\n')
    with pytest.raises(GenesisPyError):
        genesispy.expand("err.vpy")
    assert sys.dont_write_bytecode is False


@pytest.mark.parametrize("field", ["py_path", "parameter", "strict_unused", "parameter_values"])
def test_none_for_list_or_dict_setting_is_default(work, field):
    assert "module blk" in genesispy.expand("blk.vpy", **{field: None})


@pytest.mark.parametrize("kinds", [frozenset({"all"}), frozenset({"overrides,keys"})])
def test_frozenset_kinds_expanded(work, kinds):
    with pytest.raises(UnusedError):
        genesispy.expand("blk.vpy", parameter=["NOPE=1"], strict_unused=kinds)


def test_frozenset_unknown_kind_raises(work):
    with pytest.raises(GenesisPyError, match="unknown kind 'bogus'"):
        genesispy.expand("blk.vpy", strict_unused=frozenset({"bogus"}))


def test_defaultdict_parameter_values(work):
    from collections import defaultdict

    values = defaultdict(int, {"WIDTH": 16})
    assert "[16-1:0]" in genesispy.expand("blk.vpy", parameter_values=values)


@pytest.mark.parametrize("values, words", [
    ([("WIDTH", 16)], "mapping"),
    ({1: 2}, "str"),
    ({"WIDTH=16": 16}, "mapping"),
])
def test_bad_parameter_values_raises_typeerror(work, values, words):
    with pytest.raises(TypeError, match="parameter_values") as info:
        genesispy.expand("blk.vpy", parameter_values=values)
    assert words in str(info.value)


def test_unused_error_items_default_is_immutable():
    assert UnusedError("x").items == ()


HELPER_TOP = "//; import helper\nmodule `mname` ();\n  // V=`helper.VALUE`\nendmodule\n"


@pytest.fixture
def two_dirs(tmp_path):
    for value in (1, 2):
        lib = tmp_path / f"d{value}" / "lib"
        lib.mkdir(parents=True)
        (lib / "helper.py").write_text(f"VALUE = {value}\n")
        (tmp_path / f"d{value}" / "h.vpy").write_text(HELPER_TOP)
    return tmp_path


@pytest.mark.parametrize("entry", ["lib", "./lib", Path("lib")])
def test_relative_py_path_follows_working_directory(two_dirs, monkeypatch, entry):
    for key in ("lib", "./lib"):
        monkeypatch.delitem(sys.path_importer_cache, key, raising=False)
    start = list(sys.path)
    for value in (1, 2):
        monkeypatch.chdir(two_dirs / f"d{value}")
        assert f"// V={value}" in genesispy.expand("h.vpy", py_path=[entry])
        assert "helper" not in sys.modules
    assert sys.path == start
    assert not {"lib", "./lib"} & set(sys.path_importer_cache)


def test_missing_relative_py_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "blk.vpy").write_text(BLK)
    (tmp_path / "h.vpy").write_text(HELPER_TOP)
    start = list(sys.path)
    assert "module blk" in genesispy.expand("blk.vpy", py_path=["nope"])
    with pytest.raises(ModuleNotFoundError, match="helper"):
        genesispy.expand("h.vpy", py_path=["nope"])
    assert sys.path == start


def _counting_module(path: Path, counter: Path) -> None:
    path.write_text(f"open({str(counter)!r}, 'a').write('x')\nVALUE = 1\n")


def _drop_modules(*names):
    for name in names:
        sys.modules.pop(name, None)


def test_package_below_py_path_entry_survives(work, monkeypatch):
    site = work / "prefix" / "lib" / "site"
    (site / "sitepkg").mkdir(parents=True)
    counter = work / "count"
    _counting_module(site / "sitepkg" / "__init__.py", counter)
    monkeypatch.syspath_prepend(str(site))
    (work / "s.vpy").write_text("//; import sitepkg\nmodule `mname` ();\nendmodule\n")
    try:
        for _ in range(2):
            genesispy.expand("s.vpy", py_path=[str(work / "prefix")])
            assert "sitepkg" in sys.modules
        assert counter.read_text() == "x"
    finally:
        _drop_modules("sitepkg")


def test_vendored_module_below_working_directory_survives(work, monkeypatch):
    (work / "vendor").mkdir()
    (work / "lib").mkdir()
    counter = work / "count"
    _counting_module(work / "vendor" / "vendmod.py", counter)
    monkeypatch.syspath_prepend(str(work / "vendor"))
    (work / "v.vpy").write_text("//; import vendmod\nmodule `mname` ();\nendmodule\n")
    try:
        for _ in range(2):
            genesispy.expand("v.vpy", py_path=[".", "lib"])
            assert "vendmod" in sys.modules
        assert counter.read_text() == "x"
    finally:
        _drop_modules("vendmod")


def test_genesispy_modules_survive_py_path_above_them(tmp_path):
    import shutil

    proj = tmp_path / "proj"
    shutil.copytree(SRC, proj / "src", ignore=shutil.ignore_patterns("__pycache__"))
    (proj / "blk.vpy").write_text(BLK)
    code = (
        "import sys, genesispy\n"
        "def names():\n"
        "    return {m for m in sys.modules if m.startswith('genesispy')}\n"
        "genesispy.expand('blk.vpy', py_path=['.'])\n"
        "first = names()\n"
        "genesispy.expand('blk.vpy')\n"
        "print('genesispy.user_config' in first, first == names())\n"
    )
    out = subprocess.run([sys.executable, "-B", "-c", code], cwd=proj,
                         env={"PYTHONPATH": str(proj / "src")},
                         capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "True True"


@pytest.mark.parametrize("form", ["cwd", "py_path"])
def test_genesispy_modules_survive_their_own_directory(tmp_path, form):
    import shutil

    proj = tmp_path / "proj"
    shutil.copytree(SRC, proj / "src", ignore=shutil.ignore_patterns("__pycache__"))
    (proj / "blk.vpy").write_text(BLK)
    call = ("genesispy.expand('../blk.vpy')" if form == "cwd"
            else f"genesispy.expand('blk.vpy', py_path=[{str(proj / 'src')!r}])")
    code = (
        "import sys, genesispy\n"
        "assert sys.path[0] == ''\n"
        "before = 'genesispy.user_config' in sys.modules\n"
        f"{call}\n"
        "print(before, 'genesispy.user_config' in sys.modules)\n"
    )
    cwd = proj / "src" if form == "cwd" else proj
    # Another spelling of the directory, so the py_path entry is not already in sys.path.
    (tmp_path / "link").symlink_to(proj / "src")
    out = subprocess.run([sys.executable, "-B", "-c", code], cwd=cwd,
                         env={"PYTHONPATH": str(tmp_path / "link")},
                         capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False True"


def test_template_added_sys_path_entry_is_the_calls_own(two_dirs, monkeypatch):
    for value in (1, 2):
        (two_dirs / f"d{value}" / "myhelp.py").write_text(f"VALUE = {value}\n")
        (two_dirs / f"d{value}" / "m.vpy").write_text(
            "//; import os, sys\n//; sys.path.insert(0, os.getcwd())\n//; import myhelp\n"
            "module `mname` ();\n  // V=`myhelp.VALUE`\nendmodule\n"
        )
    try:
        for value in (1, 2):
            monkeypatch.chdir(two_dirs / f"d{value}")
            assert f"// V={value}" in genesispy.expand("m.vpy")
    finally:
        _drop_modules("myhelp")


def test_py_path_entry_already_in_sys_path_keeps_modules(work, monkeypatch):
    lib = work / "lib"
    lib.mkdir()
    (lib / "keephelp.py").write_text("VALUE = 1\n")
    monkeypatch.syspath_prepend(str(lib))
    (work / "k.vpy").write_text("//; import keephelp\nmodule `mname` ();\nendmodule\n")
    try:
        genesispy.expand("k.vpy", py_path=[str(lib)])
        assert "keephelp" in sys.modules
    finally:
        _drop_modules("keephelp")


def test_package_in_py_path_reimported_per_directory(work):
    for d, v in (("pa", 1), ("pb", 2)):
        (work / d / "hpkg").mkdir(parents=True)
        (work / d / "hpkg" / "__init__.py").write_text("")
        (work / d / "hpkg" / "sub.py").write_text(f"VALUE = {v}\n")
    (work / "p.vpy").write_text(
        "//; import hpkg.sub\nmodule `mname` ();\n  // V=`hpkg.sub.VALUE`\nendmodule\n"
    )
    assert "V=1" in genesispy.expand("p.vpy", py_path=[str(work / "pa")])
    assert "V=2" in genesispy.expand("p.vpy", py_path=[str(work / "pb")])
    assert not {"hpkg", "hpkg.sub"} & set(sys.modules)


def test_package_with_extension_module_is_kept(work):
    pkg = work / "lib" / "extpkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "fake.py").write_text(
        "from importlib.machinery import EXTENSION_SUFFIXES\n"
        "__file__ = __file__[:-3] + EXTENSION_SUFFIXES[0]\n"
    )
    (work / "e.vpy").write_text("//; import extpkg.fake\nmodule `mname` ();\nendmodule\n")
    try:
        genesispy.expand("e.vpy", py_path=["lib"])
        assert {"extpkg", "extpkg.fake"} <= set(sys.modules)
    finally:
        _drop_modules("extpkg", "extpkg.fake")


PARENT = (
    "//; k = unique_inst('kid', 'k')\nmodule `mname` ();\n`k.instantiate()` ();\nendmodule\n"
)


def test_two_calls_on_parent_print_nothing(work, capsys):
    (work / "kid.vpy").write_text("module `mname` ();\nendmodule\n")
    (work / "top.vpy").write_text(PARENT)
    first = genesispy.expand("top.vpy")
    assert genesispy.expand("top.vpy") == first
    assert capsys.readouterr().err == ""


def test_cfg_calling_expand_is_refused(work):
    (work / "calls.cfg").write_text("import genesispy\ngenesispy.expand('blk.vpy')\n")
    with pytest.raises(GenesisPyError, match="already running"):
        genesispy.expand("blk.vpy", cfg=["calls.cfg"])


def test_call_from_second_thread_is_refused(work, monkeypatch):
    import threading
    import types

    # The wait sits in a .cfg file because cfg files run before elaboration, so only the
    # lock can refuse the second call.
    gate = types.SimpleNamespace(inside=threading.Event(), release=threading.Event())
    monkeypatch.setitem(sys.modules, "_expand_gate", gate)
    (work / "wait.cfg").write_text(
        "import _expand_gate as g\ng.inside.set()\ng.release.wait(10)\n"
    )
    first = threading.Thread(target=genesispy.expand, args=("blk.vpy",),
                             kwargs={"cfg": ["wait.cfg"]})
    first.start()
    try:
        assert gate.inside.wait(10)
        with pytest.raises(GenesisPyError, match="already running"):
            genesispy.expand("blk.vpy")
    finally:
        gate.release.set()
        first.join(10)
    assert not first.is_alive()


@pytest.mark.parametrize("field", ["source_comment", "unq_style", "debug", "json_cfg"])
def test_none_for_any_setting_is_default(work, field):
    assert genesispy.expand("blk.vpy", **{field: None}) == genesispy.expand("blk.vpy")


def test_none_params_global_keeps_api_default(work):
    assert "[16-1:0]" in genesispy.expand("blk.vpy", parameter=["WIDTH=16"], params_global=None)


def test_list_setting_takes_list_or_tuple(work):
    assert "[16-1:0]" in genesispy.expand("blk.vpy", parameter=("WIDTH=16",))
    with pytest.raises(TypeError, match="^py_path takes a list, not a PosixPath$"):
        genesispy.expand("blk.vpy", py_path=Path("lib"))


def test_parameter_entry_must_be_str(work):
    with pytest.raises(TypeError, match="parameter"):
        genesispy.expand("blk.vpy", parameter=[5])


def test_path_list_entries_take_pathlike(work):
    (work / "blk.cfg").write_text("configure('blk.WIDTH', 5)\n")
    text = genesispy.expand("blk.vpy", cfg=[Path("blk.cfg")], cfg_path=[Path(".")],
                            src_path=[Path(".")], py_path=[Path(".")])
    assert "[5-1:0]" in text
    with pytest.raises(TypeError, match="src_path"):
        genesispy.expand("blk.vpy", src_path=[b"."])


def test_comment_settings_use_command_converters(work):
    text = genesispy.expand("blk.vpy", output_comment="/*,*/")
    assert text == cli_text(work, "blk", "-i", "blk.vpy", "-t", "blk", "--output-comment", "/*,*/")
    assert text.startswith("/*\n Genesis-Py generated module: blk\n")
    with pytest.raises(GenesisPyError, match="empty/whitespace-only comment prefix"):
        genesispy.expand("blk.vpy", source_comment=" ")


def test_extension_entry_must_be_str_or_spec(work):
    with pytest.raises(TypeError, match="extensions"):
        genesispy.expand("blk.vpy", extensions=[(".x", ".v")])


@pytest.mark.parametrize("path, given", [(b"blk.vpy", "a bytes"), (5, "an int")])
def test_path_must_be_str_or_pathlike(work, path, given):
    with pytest.raises(TypeError) as info:
        genesispy.expand(path)
    assert str(info.value) == f"path takes a str or os.PathLike, not {given}"


def test_illegal_name_names_the_argument(work):
    with pytest.raises(GenesisPyError, match="^name: 'a-b' is not a legal module name$"):
        genesispy.expand("blk.vpy", "a-b")


def test_setting_error_texts(work):
    with pytest.raises(TypeError, match="^unknown setting 'bogus'$"):
        genesispy.expand("blk.vpy", bogus=1)
    with pytest.raises(TypeError, match=r"^setting 'out_dir' is not supported by expand\(\)$"):
        genesispy.expand("blk.vpy", out_dir="o")


def test_refusal_names_a_command_run(work):
    from genesispy import cache

    with cache.run_active():
        with pytest.raises(GenesisPyError,
                           match="^genesispy: a command run is active in this process$"):
            genesispy.expand("blk.vpy")


SEXT = '//; from genesispy.lib.verilog import sext\n// `sext("a", 4, 8)`\n' + BLK


@pytest.mark.parametrize("template", ["blk.vpy", "sx.vpy"])
@pytest.mark.parametrize("value", ["zz", "", "CAST"])
def test_bad_widen_form_raises_before_the_template(work, template, value):
    (work / "sx.vpy").write_text(SEXT)
    want = f"verilog_default_widen_form: {value!r} is not one of 'concat', 'cast'"
    with pytest.raises(GenesisPyError) as info:
        genesispy.expand(template, verilog_default_widen_form=value)
    assert str(info.value) == want


def test_widen_form_choices_are_the_commands():
    from genesispy import cli
    from genesispy.lib import verilog
    from genesispy.run_config import WIDEN_FORMS

    action = next(a for a in cli._build_parser()._actions
                  if a.dest == "verilog_default_widen_form")
    assert action.choices is WIDEN_FORMS
    assert verilog._FORMS is WIDEN_FORMS


def test_bad_unq_style_raises_before_the_template(work):
    (work / "t.vpy").write_text("//; raise RuntimeError('ran')\n" + BLK)
    with pytest.raises(GenesisPyError) as info:
        genesispy.expand("t.vpy", unq_style="zz")
    assert str(info.value) == "Invalid unq_style 'zz'; expected 'numeric' or 'param'"


def test_empty_raw_dir_raises(work):
    with pytest.raises(GenesisPyError) as info:
        genesispy.expand("blk.vpy", raw_dir="")
    assert str(info.value) == "raw_dir: empty path"
    assert listing(work) == ["blk.vpy"]


@pytest.mark.parametrize("entry", ["", "  "])
def test_blank_py_import_entry_raises_before_the_template(work, entry):
    (work / "t.vpy").write_text("//; raise RuntimeError('ran')\n" + BLK)
    with pytest.raises(GenesisPyError) as info:
        genesispy.expand("t.vpy", py_import=["os", entry])
    assert str(info.value) == f"py_import: entry {entry!r} is empty"


def test_dotdot_after_symlink_reads_the_link_target(work):
    for d in ("a/x", "real/deep", "real/x"):
        (work / d).mkdir(parents=True)
    (work / "a" / "lnk").symlink_to("../real/deep")
    (work / "real" / "x" / "g.vpy").write_text("module g (); // real\nendmodule\n")
    (work / "a" / "x" / "g.vpy").write_text("module g (); // lexical twin\nendmodule\n")
    out = genesispy.expand("a/lnk/../x/g.vpy")
    assert "// real" in out
    assert "lexical twin" not in out
