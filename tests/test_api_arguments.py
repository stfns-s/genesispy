"""genesispy.add_parameter_arguments and genesispy.parameter_kwargs."""

from __future__ import annotations

import argparse
import subprocess
import sys
import types
from dataclasses import fields
from pathlib import Path

import pytest

import genesispy
from genesispy import api, cli, cli_common
from genesispy.cli_common import PARAMETER_DESTS
from genesispy.reporting import GenesisPyError
from genesispy.run_config import OUTPUT_ONLY, RunConfig
from tests._api import BLK, cli_text

SRC = str(Path(__file__).resolve().parents[1] / "src")


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "blk.vpy").write_text(BLK)
    return tmp_path


def own_parser() -> argparse.ArgumentParser:
    own = argparse.ArgumentParser(allow_abbrev=False)
    genesispy.add_parameter_arguments(own)
    return own


def actions_by_dest(parser: argparse.ArgumentParser) -> dict:
    return {
        a.dest: a
        for a in parser._actions
        if a.dest in PARAMETER_DESTS and a.help is not argparse.SUPPRESS
    }


def test_same_options_as_the_command():
    own = actions_by_dest(own_parser())
    command = actions_by_dest(cli._build_parser())
    assert sorted(own) == sorted(PARAMETER_DESTS)
    assert sorted(command) == sorted(PARAMETER_DESTS)
    for dest in PARAMETER_DESTS:
        a, b = own[dest], command[dest]
        keys = ("option_strings", "help", "metavar", "default", "nargs", "type", "choices",
                "const", "required")
        if dest == "parameter":
            keys = tuple(k for k in keys if k not in ("help", "metavar"))
        assert type(a) is type(b), dest
        assert {k: getattr(a, k) for k in keys} == {k: getattr(b, k) for k in keys}, dest


def test_command_overrides_parameter_metavar_and_help():
    own = actions_by_dest(own_parser())["parameter"]
    command = actions_by_dest(cli._build_parser())["parameter"]
    assert own.metavar == "NAME=VALUE"
    assert command.metavar == "PATH.NAME=VALUE"
    assert "--params-global" not in own.help
    assert command.help.endswith("A bare NAME=VALUE needs --params-global.")


@pytest.mark.parametrize("flag", ["--params-global", "--extension", "--json", "--cfgpath"])
def test_no_params_global_extension_or_deprecated_option(flag):
    with pytest.raises(SystemExit):
        own_parser().parse_args([flag])


def test_kwargs_empty_without_options():
    assert genesispy.parameter_kwargs(own_parser().parse_args([])) == {}


def test_kwargs_hold_given_options():
    ns = own_parser().parse_args(
        ["-p", "blk.WIDTH=16", "-j", "blk.json", "--py-path", "lib"]
    )
    assert genesispy.parameter_kwargs(ns) == {
        "parameter": ["blk.WIDTH=16"],
        "json_cfg": "blk.json",
        "py_path": ["lib"],
    }


def test_kwargs_treat_a_missing_dest_as_not_given():
    assert genesispy.parameter_kwargs(argparse.Namespace(parameter=["a.B=1"])) == {
        "parameter": ["a.B=1"]
    }


def test_expand_through_kwargs_matches_command(work):
    argv = ["-p", "blk.WIDTH=16"]
    ns = own_parser().parse_args(argv)
    text = genesispy.expand("blk.vpy", **genesispy.parameter_kwargs(ns))
    assert text == cli_text(work, "blk", "-i", "blk.vpy", "-t", "blk", *argv)
    assert "[16-1:0]" in text


def test_paths_go_to_the_paths_group():
    parser = argparse.ArgumentParser()
    g_in = parser.add_argument_group("Inputs")
    g_path = parser.add_argument_group("Search paths")
    genesispy.add_parameter_arguments(g_in, paths=g_path)
    in_options = [o for a in g_in._group_actions for o in a.option_strings]
    path_options = [o for a in g_path._group_actions for o in a.option_strings]
    assert "--parameter" in in_options
    assert "--src-path" not in in_options
    assert {"--cfg-path", "--src-path", "--inc-path", "--py-path", "--py-import"} <= set(
        path_options
    )


def test_command_help_keeps_its_groups():
    text = cli._build_parser().format_help()
    paths = text.split("Search paths:")[1].split("\n\n")[0]
    assert "--src-path" in paths
    assert "--parameter" in text.split("Inputs:")[1].split("Search paths:")[0]


def test_adding_options_leaves_the_streams():
    code = (
        "import argparse, sys\n"
        "out, err = sys.stdout, sys.stderr\n"
        "import genesispy\n"
        "parser = argparse.ArgumentParser()\n"
        "genesispy.add_parameter_arguments(parser)\n"
        "genesispy.parameter_kwargs(parser.parse_args(['-p', 'a.B=1']))\n"
        "print(sys.stdout is out, sys.stderr is err)\n"
    )
    out = subprocess.run([sys.executable, "-c", code], env={"PYTHONPATH": SRC},
                         capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "True True"


def test_parameter_dests_are_the_added_options():
    parser = argparse.ArgumentParser(add_help=False)
    genesispy.add_parameter_arguments(parser)
    assert {a.dest for a in parser._actions} == set(PARAMETER_DESTS)


BAD = [
    ("j2", "yes"), ("j2", 1), ("param_footer", 0), ("debug", "x"), ("debug", True),
    ("raw_dir", 3), ("json_cfg", 3), ("unq_style", 3), ("source_comment", 3),
    ("output_comment", 3), ("output_comment", ["/*", "*/"]),
    ("strict_unused", [5]), ("strict_unused", "keys"), ("ignore_unused", {5}),
    ("py_import", [3]),
    ("defaults_entry", 3), ("verilog_default_widen_form", 3),
]


@pytest.mark.parametrize("key, value", BAD)
def test_wrong_type_is_a_type_error(work, key, value):
    with pytest.raises(TypeError, match=f"^{key}"):
        genesispy.expand("blk.vpy", **{key: value})


def test_name_must_be_a_str(work):
    with pytest.raises(TypeError, match="^name takes a str, not an int$"):
        genesispy.expand("blk.vpy", 5)


def test_every_accepted_setting_has_a_type():
    accepted = {f.name for f in fields(RunConfig)} - OUTPUT_ONLY - {"input", "top", "top_name"}
    assert set(api.SETTING_TYPES) == accepted


def test_setting_types_follow_field_order():
    order = [f.name for f in fields(RunConfig) if f.name in api.SETTING_TYPES]
    assert list(api.SETTING_TYPES) == order


def test_mapping_is_copied(work):
    values = types.MappingProxyType({"WIDTH": 4})
    assert "[4-1:0]" in genesispy.expand("blk.vpy", parameter_values=values)


def test_block_comment_tuple_is_accepted(work):
    form = cli_common._output_comment_arg("/*,*/")
    assert genesispy.expand("blk.vpy", output_comment=form).startswith("/*\n")


def test_int_message_has_its_article(work):
    with pytest.raises(TypeError, match="^debug takes an int, not a bool$"):
        genesispy.expand("blk.vpy", debug=True)
    with pytest.raises(TypeError, match="^j2 takes a bool, not an int$"):
        genesispy.expand("blk.vpy", j2=1)


@pytest.mark.parametrize("key, value, rest", [
    ("output_comment", " ", "' ': empty/whitespace-only comment prefix"),
    ("output_comment", "/*,", "'/*,': both OPEN and CLOSE must be non-empty"),
    ("source_comment", "", "'': empty/whitespace-only comment prefix"),
])
def test_bad_comment_str_names_the_setting(work, key, value, rest):
    with pytest.raises(GenesisPyError) as info:
        genesispy.expand("blk.vpy", **{key: value})
    assert str(info.value).startswith(f"{key} {rest}")


def test_dir_lists_the_lazy_names():
    assert {"expand", "add_parameter_arguments", "parameter_kwargs"} <= set(dir(genesispy))
    assert "__version__" in dir(genesispy)


@pytest.mark.parametrize("form", [("", "*/"), ("/*", "  ")])
def test_block_comment_tuple_needs_both_halves(work, form):
    with pytest.raises(GenesisPyError, match="both OPEN and CLOSE must be non-empty"):
        genesispy.expand("blk.vpy", output_comment=form)
