"""A second JSON config merges into the first by instance and parameter name."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from genesispy import config_handler
from genesispy.cli import parse_args
from genesispy.manager import Manager
from genesispy.reporting import ConfigError

from ._stubs import args_namespace

LEAF = (
    "//; W = parameter('W', 1)\n"
    "//; V = parameter('V', 1)\n"
    "module `mname` ();\n"
    "// `iname` W=`W` V=`V`\n"
    "endmodule\n"
)
TOP = (
    "module `mname` ();\n"
    "//; for n in ('a', 'b'):\n"
    "//;     u = unique_inst('leaf', n)\n"
    "   `u.instantiate()` ();\n"
    "//; # endfor\n"
    "endmodule\n"
)


def _tree(subs: dict[str, dict]) -> dict:
    return {"HierarchyTop": {"InstanceName": "top", "SubInstances": [
        {"InstanceName": inst, "Parameters": [{"Name": k, "__Val__": v} for k, v in ps.items()]}
        for inst, ps in subs.items()]}}


def _run(tmp_path: Path, monkeypatch, j1: dict, j2: dict) -> dict[str, str]:
    """Run with ``--json-cfg j1.json --cfg inc.cfg`` where inc.cfg includes j2.json;
    return the comment line of each leaf instance."""
    (tmp_path / "top.vpy").write_text(TOP)
    (tmp_path / "leaf.vpy").write_text(LEAF)
    (tmp_path / "j1.json").write_text(json.dumps(j1))
    (tmp_path / "j2.json").write_text(json.dumps(j2))
    (tmp_path / "inc.cfg").write_text('include("j2.json")\n')
    monkeypatch.chdir(tmp_path)
    argv = ["--input", "top.vpy", "--input", "leaf.vpy", "--top", "top", "--out-dir", "out",
            "--json-cfg", "j1.json", "--cfg", "inc.cfg"]
    assert Manager(parse_args(argv)).execute() == 0
    lines = {}
    for path in (tmp_path / "out").glob("leaf*.v"):
        for line in path.read_text().splitlines():
            if line.startswith("// ") and " W=" in line:
                inst, rest = line[3:].split(" ", 1)
                lines[inst] = rest
    return lines


def test_second_json_adds_value(tmp_path, monkeypatch, capsys):
    got = _run(tmp_path, monkeypatch, _tree({"a": {"W": 5}}), _tree({"a": {"V": 6}}))
    assert got["a"] == "W=5 V=6"
    assert "redefinition" not in capsys.readouterr().err


def test_second_json_overrides(tmp_path, monkeypatch, capsys):
    got = _run(tmp_path, monkeypatch, _tree({"a": {"W": 5}}), _tree({"a": {"V": 6, "W": 9}}))
    assert got["a"] == "W=9 V=6"
    assert ("warning: json config: redefinition of 'top.a.W' "
            "(was set at 'j1.json', now at 'j2.json')") in capsys.readouterr().err


def test_second_json_new_instance(tmp_path, monkeypatch):
    got = _run(tmp_path, monkeypatch, _tree({"a": {"W": 5}}), _tree({"b": {"V": 7}}))
    assert got["a"] == "W=5 V=1"
    assert got["b"] == "W=1 V=7"


def test_single_file_duplicate_is_error(tmp_path):
    path = tmp_path / "dup.json"
    path.write_text(json.dumps({"HierarchyTop": {"InstanceName": "top", "SubInstances": [
        {"InstanceName": "a", "Parameters": [{"Name": "W", "__Val__": 5},
                                             {"Name": "W", "__Val__": 6}]}]}}))
    ch = config_handler.ConfigHandler(args_namespace())
    with pytest.raises(ConfigError, match=r"HierarchyTop\.a: parameter 'W' defined more than once"):
        ch.read_json(str(path))


def test_second_read_json_drops_path_map(tmp_path):
    (tmp_path / "j1.json").write_text(json.dumps(_tree({"a": {"W": 5}})))
    (tmp_path / "j2.json").write_text(json.dumps(_tree({"a": {"V": 6}, "b": {"V": 7}})))
    ch = config_handler.ConfigHandler(args_namespace())
    ch.read_json(str(tmp_path / "j1.json"))
    assert sorted(ch.scoped_entries_below(("top",))) == [(("a",), "W", 5)]
    ch.read_json(str(tmp_path / "j2.json"))
    assert sorted(ch.scoped_entries_below(("top",))) == [
        (("a",), "V", 6), (("a",), "W", 5), (("b",), "V", 7)]
    assert ch.get_configuration("top.a.V") == 6
    assert ch.get_configuration("top.a.W") == 5


def test_top_name_mismatch_is_error(tmp_path):
    (tmp_path / "j1.json").write_text(json.dumps(_tree({"a": {"W": 5}})))
    other = _tree({"a": {"V": 6}})
    other["HierarchyTop"]["InstanceName"] = "chip"
    (tmp_path / "j2.json").write_text(json.dumps(other))
    ch = config_handler.ConfigHandler(args_namespace())
    ch.read_json(str(tmp_path / "j1.json"), shown="j1.json")
    with pytest.raises(ConfigError, match="j2.json: top InstanceName 'chip' does not match "
                                          "'top' of j1.json"):
        ch.read_json(str(tmp_path / "j2.json"), shown="j2.json")
