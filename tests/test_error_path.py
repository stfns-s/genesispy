"""A fatal error is raised without printing, and the top level prints it once."""

from __future__ import annotations

import re

import pytest

from genesispy import cli, gvpy_cli, reporting
from genesispy.manager import Manager

BLK = "//; w = parameter('WIDTH', 4)\nmodule `mname`;\n// W=`w`\nendmodule\n"
STRICT = ["--params-global", "-p", "NOPE=1", "--strict-unused", "overrides"]


def _write(tmp_path, name, text):
    (tmp_path / name).write_text(text)


def test_fatal_error_raises_and_prints_nothing(capsys):
    with pytest.raises(reporting.ParseError):
        reporting.error("boom", cls=reporting.ParseError)
    assert capsys.readouterr().err == ""


def test_nonfatal_error_prints(capsys):
    reporting.error("boom", fatal=False)
    assert "error:" in capsys.readouterr().err


def test_no_reported_attribute():
    assert not hasattr(reporting.GenesisPyError("x"), "reported")


def test_cli_prints_template_error_once(tmp_path, monkeypatch, capsys):
    _write(tmp_path, "err.vpy", '//; error("my message")\nmodule `mname`; endmodule\n')
    monkeypatch.chdir(tmp_path)
    assert cli.main(["-i", "err.vpy", "-t", "err", "--log", "/dev/null"]) == 1
    assert capsys.readouterr().err.count("my message") == 1


def test_cli_strict_unused_prints_items_and_exits_3(tmp_path, monkeypatch, capsys):
    _write(tmp_path, "blk.vpy", BLK)
    monkeypatch.chdir(tmp_path)
    assert cli.main(["-i", "blk.vpy", "-t", "blk", "--log", "/dev/null", *STRICT]) == 3
    err = capsys.readouterr().err
    assert err.count("NOPE") == 1
    assert "unused item(s)" not in err


def test_unused_error_carries_item_notes(tmp_path, monkeypatch, capsys):
    _write(tmp_path, "blk.vpy", BLK)
    monkeypatch.chdir(tmp_path)
    mgr = Manager(cli.parse_args(["-i", "blk.vpy", "-t", "blk", "--log", "/dev/null", *STRICT]))
    mgr.parse_files()
    with pytest.raises(reporting.UnusedError) as e:
        mgr.gen_verilog()
    assert any("NOPE" in n for n in e.value.__notes__)
    assert [(lv, m) for lv, m in e.value.items if "NOPE" in m] == [
        ("error", "override NOPE was never used (--parameter)")
    ]
    assert capsys.readouterr().err == ""


def test_gvpy_prints_a_fatal_error_raised_while_its_manager_is_built(
    tmp_path, monkeypatch, capsys
):
    # gvpy has no --cfg. A --defaults .py runs inside ConfigHandler.__init__ and can raise
    # a base GenesisPyError, which reaches the same except site as a .cfg error() would.
    _write(tmp_path, "d.py",
           "from genesispy import reporting\nreporting.error('defaults message')\n")
    _write(tmp_path, "blk.vpy", BLK)
    monkeypatch.chdir(tmp_path)
    assert gvpy_cli.main(["--defaults", "d.py", "blk.vpy"]) == 1
    err = capsys.readouterr().err
    assert err.count("defaults message") == 1
    assert "Traceback" not in err


def test_strict_and_warned_unused_items_keep_report_order(tmp_path, monkeypatch, capsys):
    _write(tmp_path, "blk.vpy", BLK)
    _write(tmp_path, "d.py", "BLOCK_PARAMS = {'ghost': {'N': 1}}\n")
    monkeypatch.chdir(tmp_path)
    argv = ["-i", "blk.vpy", "-t", "blk", "--log", "gen.log", "--defaults", "d.py", *STRICT]
    assert cli.main(argv) == 3
    err = capsys.readouterr().err
    log = (tmp_path / "gen.log").read_text()
    for text in (err, log):
        assert text.index("NOPE") < text.index("ghost")
    assert "error:" in err.splitlines()[0]
    assert "warning:" in err.splitlines()[1]


def test_warned_item_before_strict_item_keeps_report_order(tmp_path, monkeypatch, capsys):
    _write(tmp_path, "blk.vpy", BLK)
    _write(tmp_path, "d.py", "BLOCK_PARAMS = {'blk': {'N': 1}}\n")
    monkeypatch.chdir(tmp_path)
    argv = ["-i", "blk.vpy", "-t", "blk", "--log", "gen.log", "--defaults", "d.py",
            "--params-global", "-p", "NOPE=1", "--strict-unused", "keys"]
    assert cli.main(argv) == 3
    want = ["warning: override NOPE was never used (--parameter)",
            "error: default blk.N was never used (--defaults d.py)"]
    err = re.sub(r"\x1b\[[0-9;]*m", "", capsys.readouterr().err)
    assert err.splitlines() == want
    assert (tmp_path / "gen.log").read_text().splitlines() == want


def test_fatal_error_reaches_log_file(tmp_path, monkeypatch, capsys):
    _write(tmp_path, "err.vpy", '//; error("my message")\nmodule `mname`; endmodule\n')
    monkeypatch.chdir(tmp_path)
    assert cli.main(["-i", "err.vpy", "-t", "err", "--log", "gen.log"]) == 1
    log = (tmp_path / "gen.log").read_text().splitlines()
    assert [line for line in log if line.startswith("error:")] == ["error: err@err: my message"]
