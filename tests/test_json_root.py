"""The root node of a ``--json-cfg`` file must name the top instance."""

from __future__ import annotations

from pathlib import Path

import pytest

from genesispy.cli import parse_args
from genesispy.config_handler import ConfigHandler
from genesispy.manager import Manager
from genesispy.reporting import ConfigError
from tests._stubs import args_namespace

LEAF = "//; W = parameter('W', 1)\nmodule `mname` ();\n// W=`W`\nendmodule\n"
TOP = (
    "//; T = parameter('T', 0)\n"
    "module `mname` ();\n"
    "//; u = unique_inst('leaf', 'a')\n"
    "   `u.instantiate()` ();\n"
    "// T=`T`\n"
    "endmodule\n"
)
NONAME = (
    '{"HierarchyTop": {"Parameters": [{"Name": "T", "__Val__": 5}],\n'
    ' "SubInstances": [{"InstanceName": "a", "Parameters": [{"Name": "W", "__Val__": 5}]}]}}\n'
)


def _manager(tmp_path: Path, monkeypatch, cfg: str) -> Manager:
    src = tmp_path / "src"
    src.mkdir()
    (src / "leaf.vpy").write_text(LEAF)
    (src / "top.vpy").write_text(TOP)
    (tmp_path / "c.json").write_text(cfg)
    monkeypatch.chdir(tmp_path)
    return Manager(parse_args([
        "--input", "top.vpy", "--input", "leaf.vpy", "--top", "top", "--src-path", "src",
        "--out-dir", "out", "--raw-dir", "out/raw", "--json-cfg", "c.json",
    ]))


def test_json_root_without_instance_name(tmp_path: Path) -> None:
    cfg = tmp_path / "c.json"
    cfg.write_text(NONAME)
    with pytest.raises(ConfigError) as exc:
        ConfigHandler(args_namespace()).read_json(str(cfg))
    assert "c.json" in str(exc.value) and "InstanceName" in str(exc.value)


def test_json_root_empty(tmp_path: Path, monkeypatch) -> None:
    m = _manager(tmp_path, monkeypatch, '{"HierarchyTop": {}}\n')
    assert m.execute() == 0
    assert "// T=0" in (tmp_path / "out" / "top.v").read_text()
    assert "// W=1" in (tmp_path / "out" / "leaf_unq1.v").read_text()
