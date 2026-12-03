"""A generated module loads from its source text, never from a bytecode file."""

from __future__ import annotations

import os
import py_compile
from pathlib import Path

from genesispy import cache
from genesispy.cli import main
from genesispy.template import emitter

TEMPLATE = "//; N = parameter('N', {n})\nmodule `mname` ();\n  wire [`N`:0] w;\nendmodule\n"


def test_edit_in_same_second_is_seen(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    argv = ["-i", "top.vpy", "-t", "top", "--raw-dir", "raw", "--out-dir", "out"]
    (tmp_path / "top.vpy").write_text(TEMPLATE.format(n=1))
    assert main(argv) == 0
    cache.clear_all()
    generated = tmp_path / "raw" / "top.py"
    old = generated.stat()
    # A bytecode file as an older version of the tool left it beside the source.
    py_compile.compile(str(generated), doraise=True)

    write_module = emitter.write_module

    def write_with_old_mtime(*args, **kwargs):
        out = write_module(*args, **kwargs)
        os.utime(out, ns=(old.st_atime_ns, old.st_mtime_ns))
        return out

    monkeypatch.setattr(emitter, "write_module", write_with_old_mtime)
    (tmp_path / "top.vpy").write_text(TEMPLATE.format(n=7))
    assert main(argv) == 0
    assert generated.stat().st_size == old.st_size
    assert "wire [7:0] w;" in (tmp_path / "out" / "top.v").read_text()


def test_no_pycache_in_raw_dir(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "top.vpy").write_text(TEMPLATE.format(n=1))
    assert main(["-i", "top.vpy", "-t", "top", "--raw-dir", "raw"]) == 0
    assert (tmp_path / "raw" / "top.py").is_file()
    assert not (tmp_path / "raw" / "__pycache__").exists()
