"""A ``Parameters`` entry whose value holds ``{"InstancePath": ...}`` has no effect on read
and gives a warning that names the parameter."""

from __future__ import annotations

import json
from pathlib import Path

from genesispy.cli import parse_args
from genesispy.manager import Manager

LEAF = "//; W = parameter('W', 1)\nmodule `mname` ();\nendmodule\n"
MID = (
    "//; L = parameter('L', 5)\n"
    "module `mname` ();\n"
    "// L=`L`\n"
    "endmodule\n"
)
TOP = (
    "module `mname` ();\n"
    "//; a = unique_inst('leaf', 'a')\n"
    "//; b = unique_inst('mid', 'b')\n"
    "//; L = parameter('L', [a, 3])\n"
    "   `a.instantiate()` ();\n"
    "   `b.instantiate()` ();\n"
    "endmodule\n"
)


def _design(tmp_path: Path, top: str) -> list[str]:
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


def _warnings(err: str) -> list[str]:
    return [ln for ln in err.splitlines() if "warning:" in ln]


def test_instance_path_in_val_warns(tmp_path: Path, monkeypatch, capsys) -> None:
    argv = _design(tmp_path, TOP)
    assert _run(tmp_path, monkeypatch, [*argv, "--json-out", "h.json"], "out") == 0
    capsys.readouterr()
    assert _run(tmp_path, monkeypatch, [*argv, "--json-cfg", "h.json"], "out2") == 0
    hits = [w for w in _warnings(capsys.readouterr().err) if "'top.L'" in w]
    assert len(hits) == 1, hits


def test_handwritten_instance_path_warns(tmp_path: Path, monkeypatch, capsys) -> None:
    argv = _design(tmp_path, TOP)
    cfg = {"HierarchyTop": {
        "InstanceName": "top",
        "SubInstances": [{
            "InstanceName": "b",
            "Parameters": [{"Name": "L", "Val": {"k": [{"InstancePath": "top.a"}]}}],
        }],
    }}
    (tmp_path / "c.json").write_text(json.dumps(cfg))
    assert _run(tmp_path, monkeypatch, [*argv, "--json-cfg", "c.json"], "out") == 0
    hits = [w for w in _warnings(capsys.readouterr().err) if "'top.b.L'" in w]
    assert len(hits) == 1, hits
    # The entry has no effect: the template's default stays.
    assert "// L=5" in (tmp_path / "out" / "mid_unq1.v").read_text()


def test_bare_instance_path_item_warns(tmp_path: Path, monkeypatch, capsys) -> None:
    argv = _design(tmp_path, TOP)
    cfg = {"HierarchyTop": {
        "InstanceName": "top",
        "SubInstances": [{
            "InstanceName": "b",
            "Parameters": [{"Name": "L", "InstancePath": "top.a"}],
        }],
    }}
    (tmp_path / "c.json").write_text(json.dumps(cfg))
    assert _run(tmp_path, monkeypatch, [*argv, "--json-cfg", "c.json"], "out") == 0
    hits = [w for w in _warnings(capsys.readouterr().err) if "'top.b.L'" in w]
    assert len(hits) == 1, hits
    assert "// L=5" in (tmp_path / "out" / "mid_unq1.v").read_text()
