"""The log file holds the messages of the last run only."""

from __future__ import annotations

import os
from pathlib import Path

from genesispy import cli, reporting

WARN = '//; self.warning("first-run warning")\nmodule `mname` (); endmodule\n'
GOOD = "//; N = parameter('N', 7)\nmodule `mname` ();\n  wire [`N`:0] w;\nendmodule\n"
BAD = "//; x = 1 / 0\nmodule `mname` (); endmodule\n"


def _run(tmp_path: Path, name: str, text: str) -> int:
    (tmp_path / f"{name}.vpy").write_text(text)
    return cli.main(["-i", f"{name}.vpy", "-t", name, "--log", "run.log"])


def test_clean_run_removes_old_log(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert _run(tmp_path, "warn", WARN) == 0
    assert "first-run warning" in (tmp_path / "run.log").read_text()
    assert _run(tmp_path, "good", GOOD) == 0
    assert not (tmp_path / "run.log").exists()


def test_failed_run_log_holds_only_new_traceback(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "run.log").write_text("old run text\n")
    assert _run(tmp_path, "bad", BAD) == 1
    text = (tmp_path / "run.log").read_text()
    assert "old run text" not in text
    assert "Traceback" in text


def test_template_traceback_in_log(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert _run(tmp_path, "bad", BAD) == 1
    assert (tmp_path / "run.log").is_file()
    assert (tmp_path / "run.log").read_text().rstrip("\n").endswith(
        "ZeroDivisionError: division by zero"
    )
    assert capsys.readouterr().err.rstrip("\n").endswith("ZeroDivisionError: division by zero")


def test_set_log_file_removes_old_log(tmp_path):
    log = tmp_path / "run.log"
    log.write_text("old run text\n")
    reporting.set_log_file(str(log))
    assert not log.exists()


def test_set_log_file_keeps_directory(tmp_path):
    target = tmp_path / "logdir"
    target.mkdir()
    (target / "inner").write_text("x\n")
    reporting.set_log_file(str(target))
    assert (target / "inner").read_text() == "x\n"


def test_set_log_file_keeps_devnull(capsys):
    reporting.set_log_file(os.devnull)
    reporting.warning("to the null device")
    assert Path(os.devnull).exists()
    assert not Path(os.devnull).is_file()
    assert "to the null device" in capsys.readouterr().err
