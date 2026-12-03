"""Color of the reporting tags: decided at each write, no stream replaced."""

from __future__ import annotations

import importlib.util
import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from genesispy import reporting

SRC = str(Path(__file__).resolve().parents[1] / "src")
HAS_COLORAMA = importlib.util.find_spec("colorama") is not None


def _run_on_pty(no_color: bool, block_colorama: bool = False) -> str:
    """Run a child that warns with its stderr on a pty; return what the pty received."""
    pty = pytest.importorskip("pty")
    code = (
        ('import sys; sys.modules["colorama"] = None\n' if block_colorama else "")
        + "from genesispy import reporting; reporting.warning('w')\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "NO_COLOR"}
    env["PYTHONPATH"] = SRC
    if no_color:
        env["NO_COLOR"] = "1"
    master, slave = pty.openpty()
    try:
        r = subprocess.run([sys.executable, "-c", code], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=slave, env=env, timeout=30)
    finally:
        os.close(slave)
    out = b""
    try:
        while chunk := os.read(master, 4096):
            out += chunk
    except OSError:
        pass
    finally:
        os.close(master)
    assert r.returncode == 0, out
    return out.decode()


def test_import_and_expand_leave_the_streams(tmp_path: Path) -> None:
    (tmp_path / "blk.vpy").write_text('//; warning("w")\nmodule `mname` ();\nendmodule\n')
    code = (
        "import sys; o, e = sys.stdout, sys.stderr\n"
        "import genesispy.reporting\n"
        "assert sys.stdout is o and sys.stderr is e, 'import'\n"
        "import genesispy\n"
        f"genesispy.expand({str(tmp_path / 'blk.vpy')!r})\n"
        "assert sys.stdout is o and sys.stderr is e, 'expand'\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": SRC}, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "warning: blk@blk: w\n" in r.stderr


def test_warning_to_a_host_stream_is_plain(monkeypatch) -> None:
    buf = io.StringIO()
    monkeypatch.setattr(sys, "stderr", buf)
    reporting.warning("w")
    assert buf.getvalue() == "warning: w\n"
    assert sys.stderr is buf


@pytest.mark.skipif(not HAS_COLORAMA, reason="colorama not installed")
@pytest.mark.parametrize("no_color, colored", [(False, True), (True, False)])
def test_color_on_a_terminal(no_color: bool, colored: bool) -> None:
    out = _run_on_pty(no_color)
    assert ("\x1b[" in out) is colored
    assert "warning:" in out and " w" in out
    if colored:
        assert out == "\x1b[33mwarning:\x1b[0m w\r\n"


def test_no_color_without_colorama() -> None:
    out = _run_on_pty(False, block_colorama=True)
    assert "\x1b[" not in out
    assert out == "warning: w\r\n"


def test_fix_console_calls_colorama(monkeypatch) -> None:
    calls = []
    stub = type("Stub", (), {"just_fix_windows_console": staticmethod(lambda: calls.append(1))})
    monkeypatch.setattr(reporting, "colorama", stub)
    reporting.fix_console()
    assert calls == [1]
    monkeypatch.setattr(reporting, "colorama", None)
    reporting.fix_console()
    assert calls == [1]
