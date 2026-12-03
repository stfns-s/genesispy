"""A path-addressed value on any instance keeps the priority of its source (user guide 6.2:
``.cfg`` below JSON below the command line below a parent keyword), counts as used only when
the instance reads it, and ``define_param`` resolves and returns the configured value."""

from __future__ import annotations

import json
import os
from pathlib import Path

from genesispy import cache
from genesispy.cli import parse_args
from genesispy.manager import Manager

LEAF = (
    "//; W = parameter('W', 1)\n"
    "module `mname` ();\n"
    "// W=`W`\n"
    "endmodule\n"
)
LEAF_DEFINE = (
    "//; define_param('W', 1)\n"
    "module `mname` ();\n"
    "// W=`self.get_param('W')`\n"
    "endmodule\n"
)
TOP = (
    "//; T = parameter('T', 0)\n"
    "//; d = unique_inst('leaf', 'd'{kw})\n"
    "module `mname` ();\n"
    "`d.instantiate()` ();\n"
    "// T=`T`\n"
    "endmodule\n"
)
TOP_DEFINE = (
    "//; T = parameter('T', 0)\n"
    "//; ret = define_param('W', 8)\n"
    "//; d = unique_inst('leaf', 'd')\n"
    "module `mname` ();\n"
    "`d.instantiate()` ();\n"
    "// W=`self.get_param('W')` ret=`ret`\n"
    "endmodule\n"
)
ARGV = ["--input", "top.vpy", "--input", "leaf.vpy", "--top", "top", "--src-path", "src",
        "--out-dir", "out"]


def _design(tmp_path: Path, *, kw: str = "", top: str = TOP, leaf: str = LEAF) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "leaf.vpy").write_text(leaf)
    (tmp_path / "src" / "top.vpy").write_text(top.replace("{kw}", kw))


def _json(tmp_path: Path, name: str, top_params: list, d_params: list) -> None:
    (tmp_path / name).write_text(json.dumps({"HierarchyTop": {
        "InstanceName": "top",
        "Parameters": top_params,
        "SubInstances": [{"InstanceName": "d", "Parameters": d_params}],
    }}))


def _run(tmp_path: Path, extra: list[str]) -> int:
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        return Manager(parse_args([*ARGV, *extra])).execute()
    finally:
        os.chdir(cwd)


def _leaf_text(tmp_path: Path, out: str = "out") -> str:
    (path,) = (tmp_path / out).glob("leaf*.v")
    return path.read_text()


def _top_text(tmp_path: Path) -> str:
    return (tmp_path / "out" / "top.v").read_text()


def _node_d(tree: dict) -> dict:
    subs = tree["HierarchyTop"].get("SubInstances", [])
    return next(s for s in subs if s["InstanceName"] == "d")


def test_json_beats_cfg_on_child(tmp_path: Path) -> None:
    _design(tmp_path)
    (tmp_path / "a.cfg").write_text("configure('top.d.W', 11)\n")
    _json(tmp_path, "a.json", [], [{"Name": "W", "__Val__": 22}])
    assert _run(tmp_path, ["--cfg", "a.cfg", "--json-cfg", "a.json"]) == 0
    assert "// W=22\n" in _leaf_text(tmp_path)


def test_bare_cli_beats_cfg_on_child(tmp_path: Path) -> None:
    _design(tmp_path)
    (tmp_path / "a.cfg").write_text("configure('top.d.W', 11)\n")
    assert _run(tmp_path, ["--cfg", "a.cfg", "--params-global", "-p", "W=33"]) == 0
    assert "// W=33\n" in _leaf_text(tmp_path)


def test_scoped_cli_beats_json_on_child(tmp_path: Path) -> None:
    _design(tmp_path)
    _json(tmp_path, "a.json", [], [{"Name": "W", "__Val__": 22}])
    assert _run(tmp_path, ["--json-cfg", "a.json", "-p", "top.d.W=5"]) == 0
    assert "// W=5\n" in _leaf_text(tmp_path)


def test_keyword_beats_scoped_cli(tmp_path: Path, capsys) -> None:
    _design(tmp_path, kw=", W=7")
    rc = _run(tmp_path, ["-p", "top.d.W=5", "--strict-unused", "overrides"])
    err = capsys.readouterr().err
    assert rc == 3, err
    assert "override top.d.W was never used" in err
    # A strict failure writes no output, so a second run shows the value.
    cache.clear_all()
    assert _run(tmp_path, ["-p", "top.d.W=5"]) == 0
    assert "override top.d.W was never used" in capsys.readouterr().err
    assert "// W=7\n" in _leaf_text(tmp_path)


def test_scoped_cli_footer_names_source(tmp_path: Path) -> None:
    _design(tmp_path)
    assert _run(tmp_path, ["-p", "top.d.W=5"]) == 0
    lines = [ln for ln in _leaf_text(tmp_path).splitlines() if "<-" in ln and " W " in ln]
    assert len(lines) == 1, _leaf_text(tmp_path)
    assert lines[0].split(":", 1)[1].split() == ["5", "<-", "command", "line", "(--parameter)"]


def test_scoped_cli_in_json_out(tmp_path: Path) -> None:
    _design(tmp_path)
    assert _run(tmp_path, ["-p", "top.d.W=5", "--json-out", "h.json"]) == 0
    full = _node_d(json.loads((tmp_path / "h.json").read_text()))
    assert {p["Name"]: p["Val"] for p in full.get("Parameters", [])} == {"W": 5}
    assert "ImmutableParameters" not in full
    tiny = _node_d(json.loads((tmp_path / "h-tiny.json").read_text()))
    assert {p["Name"]: p["Val"] for p in tiny["Parameters"]} == {"W": 5}


def test_json_out_round_trip(tmp_path: Path) -> None:
    _design(tmp_path)
    assert _run(tmp_path, ["-p", "top.d.W=5", "--json-out", "h.json"]) == 0
    cache.clear_all()
    assert _run(tmp_path, ["--json-cfg", "h.json", "--out-dir", "again"]) == 0
    assert "// W=5\n" in _leaf_text(tmp_path, "again")


def test_misspelled_scoped_name_reported(tmp_path: Path, capsys) -> None:
    _design(tmp_path)
    rc = _run(tmp_path, ["-p", "top.d.WW=5", "--strict-unused", "overrides"])
    err = capsys.readouterr().err
    assert rc == 3, err
    assert "override top.d.WW was never used" in err


def test_define_param_reads_cli(tmp_path: Path, capsys) -> None:
    _design(tmp_path, top=TOP_DEFINE)
    assert _run(tmp_path, ["-p", "top.W=4"]) == 0
    assert "// W=4 ret=4\n" in _top_text(tmp_path)
    assert "warning" not in capsys.readouterr().err


def test_define_param_reads_json(tmp_path: Path) -> None:
    _design(tmp_path, top=TOP_DEFINE)
    _json(tmp_path, "a.json", [{"Name": "W", "__Val__": 4}], [])
    assert _run(tmp_path, ["--json-cfg", "a.json"]) == 0
    assert "// W=4 ret=4\n" in _top_text(tmp_path)


def test_define_param_on_child(tmp_path: Path) -> None:
    _design(tmp_path, leaf=LEAF_DEFINE)
    assert _run(tmp_path, ["-p", "top.d.W=4"]) == 0
    assert "// W=4\n" in _leaf_text(tmp_path)


TOP_AB = (
    "//; a = unique_inst('leaf', 'a')\n"
    "//; b = unique_inst('leaf', 'b')\n"
    "module `mname` ();\n"
    "`a.instantiate()` ();\n"
    "`b.instantiate()` ();\n"
    "endmodule\n"
)
TOP_MID = (
    "//; m0 = unique_inst('mid', 'm0')\n"
    "//; m1 = unique_inst('mid', 'm1')\n"
    "module `mname` ();\n"
    "`m0.instantiate()` ();\n"
    "`m1.instantiate()` ();\n"
    "endmodule\n"
)
MID = (
    "//; x = unique_inst('leaf', 'x')\n"
    "module `mname` ();\n"
    "`x.instantiate()` ();\n"
    "endmodule\n"
)
TOP_PARAM = (
    "//; d = unique_inst_param('leaf', 'd'{kw})\n"
    "module `mname` ();\n"
    "`d.instantiate()` ();\n"
    "endmodule\n"
)
STRICT = ["--strict-unused", "overrides"]


def _outputs(tmp_path: Path) -> set[str]:
    return {p.name for p in (tmp_path / "out").glob("*.v")}


def test_equal_scoped_cli_on_siblings_counts_as_used(tmp_path: Path, capsys) -> None:
    _design(tmp_path, top=TOP_AB)
    rc = _run(tmp_path, ["-p", "top.a.W=5", "-p", "top.b.W=5", *STRICT])
    assert rc == 0, capsys.readouterr().err


def test_json_and_scoped_cli_on_siblings_count_as_used(tmp_path: Path, capsys) -> None:
    _design(tmp_path, top=TOP_AB)
    (tmp_path / "a.json").write_text(json.dumps({"HierarchyTop": {
        "InstanceName": "top",
        "SubInstances": [{"InstanceName": "a", "Parameters": [{"Name": "W", "__Val__": 5}]}],
    }}))
    rc = _run(tmp_path, ["--json-cfg", "a.json", "-p", "top.b.W=5", *STRICT])
    assert rc == 0, capsys.readouterr().err


def test_equal_configure_on_siblings_counts_as_used(tmp_path: Path, capsys) -> None:
    _design(tmp_path, top=TOP_AB)
    (tmp_path / "a.cfg").write_text("configure('top.a.W', 5)\nconfigure('top.b.W', 5)\n")
    rc = _run(tmp_path, ["--cfg", "a.cfg", *STRICT])
    assert rc == 0, capsys.readouterr().err


def test_misspelled_name_on_second_sibling_reported(tmp_path: Path, capsys) -> None:
    _design(tmp_path, top=TOP_AB)
    rc = _run(tmp_path, ["-p", "top.a.W=5", "-p", "top.b.W=5", "-p", "top.b.WW=5", *STRICT])
    err = capsys.readouterr().err
    assert rc == 3, err
    assert [ln for ln in err.splitlines() if "never used" in ln] == [
        "error: override top.b.WW was never used (--parameter)"
    ]


def test_misspelled_name_under_clone_reported(tmp_path: Path, capsys) -> None:
    _design(tmp_path, top=TOP_AB)
    rc = _run(tmp_path, ["-p", "top.a.WW=5", "-p", "top.b.WW=5", *STRICT])
    err = capsys.readouterr().err
    assert rc == 3, err
    assert "override top.a.WW was never used" in err
    assert "override top.b.WW was never used" in err


def test_scoped_value_under_cloned_parent_counts_as_used(tmp_path: Path, capsys) -> None:
    _design(tmp_path, top=TOP_MID)
    (tmp_path / "src" / "mid.vpy").write_text(MID)
    argv = ["--input", "mid.vpy", "-p", "top.m0.x.W=5", "-p", "top.m1.x.W=5", *STRICT]
    rc = _run(tmp_path, argv)
    assert rc == 0, capsys.readouterr().err


def test_unique_inst_param_name_carries_scoped_value(tmp_path: Path) -> None:
    _design(tmp_path, top=TOP_PARAM)
    assert _run(tmp_path, ["-p", "top.d.W=5"]) == 0
    assert "leaf_W_5_unq1.v" in _outputs(tmp_path)
    assert "// W=5\n" in _leaf_text(tmp_path)


def test_unique_inst_param_name_keyword_wins(tmp_path: Path) -> None:
    _design(tmp_path, top=TOP_PARAM, kw=", W=7")
    assert _run(tmp_path, ["-p", "top.d.W=5"]) == 0
    (name,) = {n for n in _outputs(tmp_path) if n.startswith("leaf")}
    assert name.startswith("leaf_W_7_"), name
    assert "// W=7\n" in _leaf_text(tmp_path)


def test_param_name_follows_winning_value(tmp_path: Path) -> None:
    _design(tmp_path, top=TOP_PARAM)
    (tmp_path / "a.cfg").write_text("configure('top.d.W', 11)\n")
    _json(tmp_path, "a.json", [], [{"Name": "W", "__Val__": 22}])
    assert _run(tmp_path, ["--cfg", "a.cfg", "--json-cfg", "a.json"]) == 0
    assert {n for n in _outputs(tmp_path) if n.startswith("leaf")} == {"leaf_W_22_unq1.v"}
    assert "// W=22\n" in _leaf_text(tmp_path)


def test_param_name_keeps_unoutranked_cfg_value(tmp_path: Path) -> None:
    _design(tmp_path, top=TOP_PARAM)
    (tmp_path / "a.cfg").write_text("configure('top.d.W', 11)\n")
    assert _run(tmp_path, ["--cfg", "a.cfg"]) == 0
    assert {n for n in _outputs(tmp_path) if n.startswith("leaf")} == {"leaf_W_11_unq1.v"}
    assert "// W=11\n" in _leaf_text(tmp_path)


def test_param_name_follows_global_cli(tmp_path: Path) -> None:
    _design(tmp_path, top=TOP_PARAM)
    (tmp_path / "a.cfg").write_text("configure('top.d.W', 11)\n")
    assert _run(tmp_path, ["--cfg", "a.cfg", "--params-global", "-p", "W=33"]) == 0
    assert {n for n in _outputs(tmp_path) if n.startswith("leaf")} == {"leaf_W_33_unq1.v"}
    assert "// W=33\n" in _leaf_text(tmp_path)


def test_param_name_keeps_cfg_priority_above_json(tmp_path: Path) -> None:
    _design(tmp_path, top=TOP_PARAM)
    (tmp_path / "a.cfg").write_text("configure('top.d.W', 11, priority=25)\n")
    _json(tmp_path, "a.json", [], [{"Name": "W", "__Val__": 22}])
    assert _run(tmp_path, ["--cfg", "a.cfg", "--json-cfg", "a.json"]) == 0
    assert {n for n in _outputs(tmp_path) if n.startswith("leaf")} == {"leaf_W_11_unq1.v"}
    assert "// W=11\n" in _leaf_text(tmp_path)


def test_cfg_priority_above_json_keeps_siblings_apart(tmp_path: Path) -> None:
    _design(tmp_path, top=TOP_AB)
    (tmp_path / "a.cfg").write_text(
        "configure('top.a.W', 1, priority=25)\nconfigure('top.b.W', 2, priority=25)\n")
    (tmp_path / "a.json").write_text(json.dumps({"HierarchyTop": {
        "InstanceName": "top",
        "SubInstances": [{"InstanceName": n, "Parameters": [{"Name": "W", "__Val__": 5}]}
                         for n in ("a", "b")],
    }}))
    assert _run(tmp_path, ["--cfg", "a.cfg", "--json-cfg", "a.json"]) == 0
    texts = sorted(p.read_text() for p in (tmp_path / "out").glob("leaf*.v"))
    assert len(texts) == 2
    assert "// W=1\n" in texts[0] and "// W=2\n" in texts[1]
