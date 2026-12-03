"""Regression tests for clone_inst / synonym / dedup semantics.

References (Genesis2/PerlLibs/Genesis2/UniqueModule.pm):

* ``clone_inst``  ~ line 1480 -- emits no per-clone file; the clone is
  purely an instance-level alias of the source's UniqueModuleName.
* ``new_as_clone`` ~ line 269 -- shares the source's OutfileHandle/Name.
* ``synonym``     ~ line 1724 -- alternate filename for the same content.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from genesispy import cache, config_handler
from genesispy.cli import parse_args
from genesispy.manager import Manager
from genesispy.reporting import ElaborationError
from genesispy.unique_module import UniqueModule

from ._stubs import StubManager

FIXTURES = Path(__file__).parent / "fixtures"
UNREG = FIXTURES / "side_outputs"


def _run(
    tmp_path: Path, vpy_path: Path, top: str, extra_args: tuple = ()
) -> Manager:
    """Construct a Manager rooted at ``tmp_path`` and run execute()."""
    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        args = parse_args(["--input", str(vpy_path), "--top", top, *extra_args])
        m = Manager(args)
        rc = m.execute()
        assert rc == 0, "Manager.execute() should succeed"
        return m
    finally:
        os.chdir(cwd)


class _Top(UniqueModule):
    pass


class _Leaf(UniqueModule):
    pass


def test_clone_inst_emits_no_per_clone_file() -> None:
    """Perl parity: clone_inst is an instance-level alias only.

    The parent module's Verilog instantiates the clone using the source's
    UniqueModuleName; no additional ``<clone_instance_name>.v`` file is
    written to OUTFILE_CONTENT_CACHE.
    """
    top = _Top(StubManager())
    src = top.unique_inst(_Leaf, "u_src", WIDTH=8)
    clone = top.clone_inst(src, "u_clone")

    src_file = f"{src.get_unique_module_name()}.v"
    assert src_file in cache.OUTFILE_CONTENT_CACHE
    clone_file = f"{clone.get_instance_name()}.v"
    assert clone_file not in cache.OUTFILE_CONTENT_CACHE


def test_synonym_after_execute_publishes_outfile() -> None:
    top = _Top(StubManager())
    leaf = top.unique_inst(_Leaf, "u_leaf", WIDTH=8)
    leaf.synonym("LeafAlt")
    assert "LeafAlt.v" in cache.OUTFILE_CONTENT_CACHE
    src_file = f"{leaf.get_unique_module_name()}.v"
    assert (
        cache.OUTFILE_CONTENT_CACHE["LeafAlt.v"]
        == cache.OUTFILE_CONTENT_CACHE[src_file]
    )


class _LeafWithDefault(UniqueModule):
    """Leaf with an internal default; calling without WIDTH should be
    equivalent to passing WIDTH=8."""

    def execute(self) -> None:  # type: ignore[override]
        self.parameter("WIDTH", 8)
        super().execute()


class _Mid(UniqueModule):
    pass


def test_clone_inst_rejects_antecessor_cycle() -> None:
    """Perl parity (UniqueModule.pm:1521): cloning self or any ancestor
    must raise rather than silently producing a hierarchy cycle."""
    top = _Top(StubManager())
    mid = top.unique_inst(_Mid, "u_mid")

    with pytest.raises(ElaborationError) as excinfo:
        mid.clone_inst(top, "u_loop")

    msg = str(excinfo.value)
    assert "antecessor" in msg
    assert top.get_instance_path() in msg


def test_clone_inst_rejects_self_clone() -> None:
    """Cloning self is the degenerate antecessor case; must also raise."""
    top = _Top(StubManager())
    with pytest.raises(ElaborationError):
        top.clone_inst(top, "u_self")


def test_unique_inst_dedup_via_default_vs_explicit() -> None:
    top = _Top(StubManager())
    a = top.unique_inst(_LeafWithDefault, "u_a")          # no override
    b = top.unique_inst(_LeafWithDefault, "u_b", WIDTH=8)  # explicit, same value
    assert a.get_unique_module_name() == b.get_unique_module_name()


# ----------------------------------------------------- Cluster E: ununique_inst


def test_ununique_inst_preserves_bare_base_name() -> None:
    """First ununique_inst('Leaf', ...) emits 'Leaf', not 'Leaf_unq1'.

    Mirrors Perl ``ununique_inst`` (UniqueModule.pm:1545): the whole
    point is to keep the bare base name so PNR/synthesis tools can
    swap the module out for a macro.
    """
    top = _Top(StubManager())
    inst = top.ununique_inst(_Leaf, "u_analog", WIDTH=8)

    assert inst.get_unique_module_name() == "_Leaf"
    assert f"{_Leaf.__name__}.v" in cache.OUTFILE_CONTENT_CACHE
    # No _unqN file should be emitted.
    assert "_Leaf_unq1.v" not in cache.OUTFILE_CONTENT_CACHE


def test_ununique_inst_second_call_matching_params_aliases() -> None:
    """Second call with identical resolved params aliases the first instance.

    Both instances share the same _unique_module_name (the bare base).
    """
    top = _Top(StubManager())
    a = top.ununique_inst(_Leaf, "u_a", WIDTH=8)
    b = top.ununique_inst(_Leaf, "u_b", WIDTH=8)

    assert a.get_unique_module_name() == b.get_unique_module_name() == "_Leaf"
    # Only one Verilog file written.
    keys = [k for k in cache.OUTFILE_CONTENT_CACHE if k.startswith("_Leaf")]
    assert keys == ["_Leaf.v"], keys


def test_ununique_inst_second_call_differing_params_raises() -> None:
    """Second call with different resolved params must raise (Perl parity).

    Per UniqueModule.pm:1660-1661: "Will generate two different
    UN-uniquified ... modules!"
    """
    top = _Top(StubManager())
    top.ununique_inst(_Leaf, "u_a", WIDTH=8)
    with pytest.raises(ElaborationError) as excinfo:
        top.ununique_inst(_Leaf, "u_b", WIDTH=16)
    msg = str(excinfo.value)
    assert "two different UN-uniquified" in msg
    assert "WIDTH" in msg


def test_ununique_inst_registers_in_cache() -> None:
    """The bare base name is registered in MODULE_CACHE so
    subsequent string-form resolves find it."""
    top = _Top(StubManager())
    top.ununique_inst(_Leaf, "u_analog", WIDTH=8)
    assert "_Leaf" in cache.MODULE_CACHE


def _unreg_inputs(case: str) -> tuple:
    return (
        "--input", str(UNREG / case / "blk.vpy"),
        "--input", str(UNREG / case / "cell.vpy"),
    )


def test_unreg_discarded_duplicate_equal_w(tmp_path):
    m = _run(tmp_path, UNREG / "unreg_eq" / "top.vpy", "top", _unreg_inputs("unreg_eq"))
    assert "blk_unq2_cell.v" in cache.OUTFILE_CONTENT_CACHE
    vlist = (tmp_path / m.output_dir / "top.vlist").read_text()
    assert "blk_unq2_cell.v" in vlist


def test_unreg_discarded_duplicate_w_from_n(tmp_path):
    _run(tmp_path, UNREG / "unreg_n" / "top.vpy", "top", _unreg_inputs("unreg_n"))
    assert "input logic [2:0] d" in cache.OUTFILE_CONTENT_CACHE["blk_unq2_cell.v"]


# ------------------------------------- clones share sub-instances, dedup cost


class _MidWithLeaf(UniqueModule):
    def execute(self) -> None:  # type: ignore[override]
        self.unique_inst(_Leaf, "x")
        super().execute()


def test_dedup_hit_has_subinstances() -> None:
    top = _Top(StubManager())
    a = top.unique_inst(_MidWithLeaf, "a")
    b = top.unique_inst(_MidWithLeaf, "b")
    assert b.get_subinst("x") is a.get_subinst("x")
    assert b.exists_subinst("x")


def test_clone_of_dedup_hit_subinst() -> None:
    top = _Top(StubManager())
    a = top.unique_inst(_MidWithLeaf, "a")
    b = top.unique_inst(_MidWithLeaf, "b")
    c = top.clone_inst(b, "c")
    assert c.get_subinst("x") is a.get_subinst("x")


def test_synth_top_on_clone_of_clone(tmp_path: Path) -> None:
    (tmp_path / "leaf.vpy").write_text(
        "//; W = parameter('W', 8)\nmodule `mname` (input [`W-1`:0] d);\nendmodule\n"
    )
    (tmp_path / "mid.vpy").write_text(
        "//; x = generate('leaf', 'x')\nmodule `mname` ();\n  `x.instantiate()` ();\nendmodule\n"
    )
    (tmp_path / "topa.vpy").write_text(
        "//; a = generate('mid', 'a')\n//; b = clone_inst(a, 'b')\n//; c = clone_inst(b, 'c')\n"
        "module `mname` ();\nendmodule\n"
    )
    _run(tmp_path, tmp_path / "topa.vpy", "topa", (
        "--input", str(tmp_path / "mid.vpy"), "--input", str(tmp_path / "leaf.vpy"),
        "--synth-top", "topa.c", "--synth-dir", "s", "--verif-dir", "v",
    ))
    assert sorted(p.name for p in (tmp_path / "s").glob("*.v")) == ["leaf_unq1.v", "mid_unq1.v"]


class _Cell(UniqueModule):
    runs = 0

    def execute(self) -> None:  # type: ignore[override]
        type(self).runs += 1
        self.parameter("W", 8)
        super().execute()


def test_post_key_hit_records_pre_key() -> None:
    _Cell.runs = 0
    top = _Top(StubManager())
    top.generate(_Cell, "c0")
    for i in range(1, 21):
        top.generate(_Cell, f"c{i}", W=8)
    assert _Cell.runs <= 2


_LEAF_W = "//; W = parameter('W', 1)\nmodule `mname` ();\n// W=`W`\nendmodule\n"


def _json_design(tmp_path: Path, top_body: str, tree: dict) -> tuple:
    (tmp_path / "leaf.vpy").write_text(_LEAF_W)
    (tmp_path / "mid.vpy").write_text(
        "//; x = generate('leaf', 'x')\nmodule `mname` ();\nendmodule\n"
    )
    (tmp_path / "top.vpy").write_text(top_body + "module `mname` ();\nendmodule\n")
    (tmp_path / "c.json").write_text(json.dumps({"HierarchyTop": tree}))
    return (
        "--input", str(tmp_path / "leaf.vpy"), "--input", str(tmp_path / "mid.vpy"),
        "--json-cfg", str(tmp_path / "c.json"), "--out-dir", "out",
    )


def test_path_map_built_once(tmp_path: Path, monkeypatch) -> None:
    calls = []
    real = config_handler._json_scoped_entries

    def counting(db):
        calls.append(1)
        return real(db)

    monkeypatch.setattr(config_handler, "_json_scoped_entries", counting)
    tree = {"InstanceName": "top", "SubInstances": [
        {"InstanceName": f"u{i}", "Parameters": [{"Name": "W", "Val": i}]} for i in range(30)
    ]}
    body = "//; us = [generate('leaf', f'u{i}') for i in range(30)]\n"
    _run(tmp_path, tmp_path / "top.vpy", "top", _json_design(tmp_path, body, tree))
    assert len(calls) == 1
    assert len(list((tmp_path / "out").glob("leaf_unq*.v"))) == 30


def test_two_parents_grandchild_json(tmp_path: Path) -> None:
    tree = {"InstanceName": "top", "SubInstances": [{"InstanceName": "b", "SubInstances": [
        {"InstanceName": "x", "Parameters": [{"Name": "W", "Val": 4}]}
    ]}]}
    body = "//; a = generate('mid', 'a')\n//; b = generate('mid', 'b')\n"
    _run(tmp_path, tmp_path / "top.vpy", "top", _json_design(tmp_path, body, tree))
    assert sorted(p.name for p in (tmp_path / "out").glob("mid*.v")) == [
        "mid_unq1.v", "mid_unq2.v"
    ]


def test_cache_hit_mirrors_only_its_subtree(tmp_path: Path, monkeypatch) -> None:
    seen = []
    real = config_handler.ConfigHandler._reads_below

    def counting(self, path):
        found = real(self, path)
        seen.append(len(found))
        return found

    monkeypatch.setattr(config_handler.ConfigHandler, "_reads_below", counting)
    tree = {"InstanceName": "top", "SubInstances": [
        {"InstanceName": f"u{i}", "Parameters": [{"Name": "W", "Val": 4}]} for i in range(30)
    ]}
    body = "//; us = [generate('leaf', f'u{i}') for i in range(30)]\n"
    _run(tmp_path, tmp_path / "top.vpy", "top", _json_design(tmp_path, body, tree))
    assert seen == [1] * 29
    assert len(list((tmp_path / "out").glob("leaf_unq*.v"))) == 1


def test_shared_child_reports_source_path() -> None:
    top = type("top", (UniqueModule,), {})(StubManager())
    a = top.unique_inst(_MidWithLeaf, "a")
    b = top.unique_inst(_MidWithLeaf, "b")
    x = b.get_subinst("x")
    assert x is a.get_subinst("x")
    assert x.get_instance_path() == "top.a.x"
    assert top.get_instance_obj("top.b.x") is x
    assert [n.get_instance_path() for n in top.search_subinst()] == [
        "top", "top.a", "top.a.x", "top.b", "top.a.x"
    ]


class _Ifc(UniqueModule):
    pass


class _IfcUser(UniqueModule):
    def execute(self) -> None:  # type: ignore[override]
        self.parameter("IFC", None)
        super().execute()


def _param_name_with_module_value() -> tuple:
    top = _Top(StubManager())
    ifc = top.unique_inst(_Ifc, "ifc")
    return top, top.unique_inst_param(_IfcUser, "u", IFC=ifc).get_unique_module_name()


def test_unique_inst_param_module_value_name_is_stable() -> None:
    first, name1 = _param_name_with_module_value()
    cache.clear_all()
    # The first run stays alive, so the second run's objects sit at other addresses.
    second, name2 = _param_name_with_module_value()
    assert first is not second
    assert name1 == name2


def _scoped_values(ch: config_handler.ConfigHandler) -> list:
    return sorted(ch.scoped_entries_below(("top",)))


def test_path_map_dropped_on_write(tmp_path: Path) -> None:
    from ._stubs import args_namespace

    ch = config_handler.ConfigHandler(args_namespace(parameter=["top.c.W=3"]))
    assert _scoped_values(ch) == [(("c",), "W", 3)]
    ch.configure("top.a.W", 2)
    assert _scoped_values(ch) == [(("a",), "W", 2), (("c",), "W", 3)]
    (tmp_path / "c.json").write_text(json.dumps({"HierarchyTop": {
        "InstanceName": "top",
        "SubInstances": [{"InstanceName": "b", "Parameters": [{"Name": "W", "Val": 5}]}],
    }}))
    ch.read_json(str(tmp_path / "c.json"))
    assert _scoped_values(ch) == [(("a",), "W", 2), (("b",), "W", 5), (("c",), "W", 3)]
    ch.remove_configuration("top.a.W")
    assert _scoped_values(ch) == [(("b",), "W", 5), (("c",), "W", 3)]


def test_ununique_synonym_no_warning(tmp_path: Path, capfd) -> None:
    (tmp_path / "leaf.vpy").write_text(
        "//; N = parameter('N', 0)\n//; X = parameter('X', 7)\n"
        "module `mname` (); // N=`N` X=`X`\nendmodule\n"
    )
    (tmp_path / "mid.vpy").write_text(
        "//; l = generate_base('leaf', 'l')\n//; synonym('mid_alias')\n"
        "module `mname` (); `l.instantiate()` ();\nendmodule\n"
    )
    (tmp_path / "top.vpy").write_text(
        "//; a = generate_base('mid', 'a')\n//; b = generate_base('mid', 'b')\n"
        "module `mname` ();\n  `a.instantiate()` (); `b.instantiate()` ();\nendmodule\n"
    )
    inputs = ("--input", "mid.vpy", "--input", "leaf.vpy")
    _run(tmp_path, Path("top.vpy"), "top", (*inputs, "--out-dir", "o8", "--json-out", "k.json"))
    cache.clear_all()
    capfd.readouterr()
    _run(tmp_path, Path("top.vpy"), "top", (*inputs, "--out-dir", "o9", "-j", "k.json"))
    assert "already bound" not in capfd.readouterr().err
    assert not (tmp_path / "genesispy.log").exists()
    first = (tmp_path / "o8" / "mid_alias.v").read_text()
    second = (tmp_path / "o9" / "mid_alias.v").read_text()
    assert "\nmodule mid (" in first
    assert "\nmodule mid (" in second
    assert "mid_tmp" not in second
