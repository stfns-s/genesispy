"""RunConfig: one copy of the defaults, filled by argparse."""

import argparse
import dataclasses
import re
from pathlib import Path
from argparse import _StoreFalseAction, _StoreTrueAction
from types import SimpleNamespace

import pytest

from genesispy import cli
from genesispy.extensions import ExtensionSpec
from genesispy.run_config import OUTPUT_ONLY, UNUSED_KINDS, RunConfig, fill_missing, normalise

SRC = Path(__file__).resolve().parent.parent / "src" / "genesispy"


def test_parse_args_empty_equals_normalised_default():
    expected = RunConfig()
    normalise(expected)
    assert cli.parse_args([]) == expected


def test_every_parser_dest_has_a_field():
    names = {f.name for f in dataclasses.fields(RunConfig)}
    dests = {a.dest for a in cli._build_parser()._actions} - {"help", "version"}
    assert dests <= names


def test_parser_holds_no_default_for_a_field():
    names = {f.name for f in dataclasses.fields(RunConfig)}
    for a in cli._build_parser()._actions:
        if a.dest in names and not isinstance(a, (_StoreTrueAction, _StoreFalseAction)):
            assert a.default in (None, argparse.SUPPRESS), a.dest


def test_flags_fill_fields():
    c = cli.parse_args(["-i", "a.vpy", "-t", "a", "-p", "a.W=1", "-p", "a.N=2", "--use-tmp"])
    assert (c.input, c.top, c.parameter, c.use_tmp) == (["a.vpy"], "a", ["a.W=1", "a.N=2"], True)
    assert isinstance(c, RunConfig)


def test_instances_share_no_list():
    a, b = RunConfig(), RunConfig()
    for f in dataclasses.fields(RunConfig):
        if f.default_factory is not dataclasses.MISSING:
            assert getattr(a, f.name) is not getattr(b, f.name), f.name


def test_output_only_names():
    assert OUTPUT_ONLY == {
        "input_list", "synth_top", "out_type", "product", "vf_out", "depend", "path", "log",
        "json_out", "out_dir", "synth_dir", "verif_dir", "clean", "parse_only", "gen_only",
        "gen_raw", "use_tmp", "keep_tmp", "system_verilog", "stdout",
    }


def test_normalise_unused_kinds():
    c = RunConfig(strict_unused=["keys,overrides"], ignore_unused=["all"])
    normalise(c)
    assert c.strict_unused == frozenset({"keys", "overrides"})
    assert c.ignore_unused == frozenset(UNUSED_KINDS)


def test_normalise_twice_keeps_the_result():
    c = RunConfig(strict_unused=["keys,overrides"], ignore_unused=["all"], system_verilog=True,
                  extensions=[".rdlpy=.rdl"])
    normalise(c)
    once = dataclasses.replace(c, extensions=list(c.extensions))
    normalise(c)
    assert c == once


def test_normalise_rejects_unknown_kind():
    with pytest.raises(ValueError, match="--strict-unused: unknown kind 'x'"):
        normalise(RunConfig(strict_unused=["x"]))


@pytest.mark.parametrize("name", ["1a", "a-b", "class", "é"])
def test_normalise_rejects_bad_top_name(name):
    with pytest.raises(ValueError, match="--top-name: .* is not a legal module name"):
        normalise(RunConfig(top_name=name))


def test_normalise_parses_extension_strings():
    c = RunConfig(extensions=[".rdlpy=.rdl"])
    normalise(c)
    assert c.extensions == [ExtensionSpec(".rdlpy", ".rdl")]


def test_normalise_reraises_bad_extension_as_value_error():
    with pytest.raises(ValueError):
        normalise(RunConfig(extensions=["nonsense"]))


def test_normalise_system_verilog():
    c = RunConfig(system_verilog=True)
    normalise(c)
    assert c.extensions == [ExtensionSpec(".vpy", ".sv")]
    with pytest.raises(ValueError, match="mappings conflict"):
        normalise(RunConfig(system_verilog=True, extensions=[ExtensionSpec(".vpy", ".v")]))


def test_fill_missing_keeps_present_attributes():
    ns = SimpleNamespace(parameter=["x"])
    fill_missing(ns)
    assert ns.parameter == ["x"]
    assert ns.defaults_entry is None
    assert ns.parameter_values == {}


def test_engine_reads_args_without_getattr():
    for mod in ("manager.py", "config_handler.py", "gvpy_cli.py"):
        text = (SRC / mod).read_text()
        assert not re.search(r"getattr\(\s*(self\.)?(manager\.)?args\b", text), mod
