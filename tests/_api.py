"""Helpers shared by the in-process API tests."""

from __future__ import annotations

import shutil
from pathlib import Path

from genesispy import cli

BLK = (
    '//; W = parameter("WIDTH", 8)\n'
    "module `mname` ();\n"
    "  wire [`W`-1:0] x;\n"
    "endmodule\n"
)


def cli_text(tmp_path: Path, name: str, *argv: str) -> str:
    """Run the command in-process in the working directory and return the text of ``name``."""
    rc = cli.main([*argv, "--out-dir", "o", "--raw-dir", "r", "--log", "/dev/null"])
    assert rc == 0
    text = (tmp_path / "o" / f"{name}.v").read_text()
    shutil.rmtree(tmp_path / "o")
    shutil.rmtree(tmp_path / "r", ignore_errors=True)
    return text
