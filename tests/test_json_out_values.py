"""``--json-out`` on parameter values that are module instances or that JSON cannot hold."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from genesispy.cli import parse_args
from genesispy.manager import Manager

LEAF = "//; W = parameter('W', 1)\nmodule `mname` ();\nendmodule\n"
MID = (
    "//; P = parameter('PEER', None)\n"
    "//; K = parameter('K', None)\n"
    "//; TUP = parameter('TUP', None)\n"
    "module `mname` ();\n"
    "// peer=`P.iname if P else None` K=`K` TUP=`TUP`\n"
    "endmodule\n"
)
TOP = (
    "module `mname` ();\n"
    "//; a = unique_inst('leaf', 'a')\n"
    "//; b = unique_inst('mid', 'b', PEER=a, K={1: 'x', 2: 'y'}, TUP=(1, 2))\n"
    "   `a.instantiate()` ();\n"
    "   `b.instantiate()` ();\n"
    "endmodule\n"
)
SET_TOP = (
    "module `mname` ();\n"
    "//; b = unique_inst('mid', 'b', K={3, 1})\n"
    "   `b.instantiate()` ();\n"
    "endmodule\n"
)
NAMES = ("h.json", "h-small.json", "h-tiny.json")


def _design(tmp_path: Path, top: str = TOP) -> list[str]:
    src = tmp_path / "src"
    src.mkdir()
    (src / "leaf.vpy").write_text(LEAF)
    (src / "mid.vpy").write_text(MID)
    (src / "top.vpy").write_text(top)
    return ["--input", "top.vpy", "--input", "mid.vpy", "--input", "leaf.vpy",
            "--top", "top", "--src-path", "src"]


def _run(tmp_path: Path, monkeypatch, argv: list[str], out: str) -> int:
    monkeypatch.chdir(tmp_path)
    return Manager(parse_args([*argv, "--out-dir", out, "--raw-dir", f"{out}/raw"])).execute()


def _items(node: dict) -> dict[str, dict]:
    return {p["Name"]: p for key in ("Parameters", "ImmutableParameters")
            for p in node.get(key, [])}


def test_json_out_instance_value(tmp_path: Path, monkeypatch) -> None:
    argv = [*_design(tmp_path), "--json-out", "h.json"]
    assert _run(tmp_path, monkeypatch, argv, "out") == 0
    full = json.loads((tmp_path / "h.json").read_text())
    subs = {s["InstanceName"]: s for s in full["HierarchyTop"]["SubInstances"]}
    peer = _items(subs["b"])["PEER"]
    assert peer == {"Name": "PEER", "InstancePath": "top.a"}
    assert (tmp_path / "h-small.json").is_file()
    assert (tmp_path / "h-tiny.json").is_file()


def test_json_out_roundtrip_instance_value(tmp_path: Path, monkeypatch) -> None:
    argv = _design(tmp_path)
    assert _run(tmp_path, monkeypatch, [*argv, "--json-out", "h.json"], "out") == 0
    assert _run(tmp_path, monkeypatch, [*argv, "--json-cfg", "h.json"], "out2") == 0


def test_json_out_unserialisable_value(tmp_path: Path, monkeypatch, capsys) -> None:
    argv = [*_design(tmp_path, SET_TOP), "--json-out", "h.json"]
    assert _run(tmp_path, monkeypatch, argv, "out") == 1
    err = capsys.readouterr().err
    assert "top.b" in err and "'K'" in err
    assert not any((tmp_path / n).exists() for n in NAMES)


def test_json_out_keeps_old_file_on_error(tmp_path: Path, monkeypatch) -> None:
    argv = [*_design(tmp_path, SET_TOP), "--json-out", "h.json"]
    old = '{"HierarchyTop": {}}\n'
    for n in NAMES:
        (tmp_path / n).write_text(old)
    assert _run(tmp_path, monkeypatch, argv, "out") == 1
    assert all((tmp_path / n).read_text() == old for n in NAMES)


NESTED_TOP = (
    "module `mname` ();\n"
    "//; a = unique_inst('leaf', 'a')\n"
    "//; L = parameter('L', {value})\n"
    "// probe=`{probe}`\n"
    "   `a.instantiate()` ();\n"
    "endmodule\n"
)
REF = {"InstancePath": "top.a"}


def _round_trip(tmp_path: Path, monkeypatch, argv: list[str]) -> tuple[dict, dict]:
    """Run with ``--json-out h.json``, feed it back, return the full and tiny
    snapshots of the second run."""
    assert _run(tmp_path, monkeypatch, [*argv, "--json-out", "h.json"], "out") == 0
    argv2 = [*argv, "--json-cfg", "h.json", "--json-out", "h2.json"]
    assert _run(tmp_path, monkeypatch, argv2, "out2") == 0
    return (json.loads((tmp_path / "h2.json").read_text()),
            json.loads((tmp_path / "h2-tiny.json").read_text()))


def test_json_out_top_level_instance_in_parameters(tmp_path: Path, monkeypatch) -> None:
    argv = _design(tmp_path, NESTED_TOP.format(value="a", probe="L.iname"))
    full2, tiny2 = _round_trip(tmp_path, monkeypatch, argv)
    first = json.loads((tmp_path / "h.json").read_text())
    assert first["HierarchyTop"]["Parameters"] == [{"Name": "L", "InstancePath": "top.a"}]
    assert full2["HierarchyTop"]["Parameters"] == [{"Name": "L", "InstancePath": "top.a"}]
    assert "L" not in _items(tiny2["HierarchyTop"])
    assert "// probe=a" in (tmp_path / "out2" / "top.v").read_text()


@pytest.mark.parametrize("value, probe, written", [
    ("[a, 3]", "L[0].iname", [REF, 3]),
    ("{'k': a}", "L['k'].iname", {"k": REF}),
    ("{'k': [1, (a, {'m': a})]}", "L['k'][1][1]['m'].iname",
     {"k": [1, [REF, {"m": REF}]]}),
])
def test_json_out_nested_instance_value(
    tmp_path: Path, monkeypatch, value, probe, written
) -> None:
    argv = _design(tmp_path, NESTED_TOP.format(value=value, probe=probe))
    full2, tiny2 = _round_trip(tmp_path, monkeypatch, argv)
    first = json.loads((tmp_path / "h.json").read_text())
    assert _items(first["HierarchyTop"])["L"]["Val"] == written
    # Fed back, the entry has no effect: the template's value stays, and it is
    # not at config-file priority, so the tiny snapshot leaves it out.
    assert _items(full2["HierarchyTop"])["L"]["Val"] == written
    assert "L" not in _items(tiny2["HierarchyTop"])
    assert "// probe=a" in (tmp_path / "out2" / "top.v").read_text()


def test_json_out_cyclic_value_names_the_parameter(tmp_path: Path, monkeypatch, capsys) -> None:
    top = NESTED_TOP.format(value="x", probe="1").replace(
        "//; L =", "//; x = [1]\n//; x.append(x)\n//; L =")
    argv = [*_design(tmp_path, top), "--json-out", "h.json"]
    assert _run(tmp_path, monkeypatch, argv, "out") == 1
    err = capsys.readouterr().err
    assert "'top'" in err and "'L'" in err and "cyclic" in err
    assert not any((tmp_path / n).exists() for n in NAMES)


def test_json_out_set_inside_list_still_fails(tmp_path: Path, monkeypatch, capsys) -> None:
    top = NESTED_TOP.format(value="[a, {3}]", probe="1")
    argv = [*_design(tmp_path, top), "--json-out", "h.json"]
    assert _run(tmp_path, monkeypatch, argv, "out") == 1
    err = capsys.readouterr().err
    assert "'top'" in err and "'L'" in err and "set" in err
    assert not any((tmp_path / n).exists() for n in NAMES)
