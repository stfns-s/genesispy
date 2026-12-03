"""The settings of one genesispy run, and the one copy of their defaults."""

from __future__ import annotations

import keyword
import re
from argparse import ArgumentTypeError
from dataclasses import MISSING, dataclass, field, fields
from typing import Any

from genesispy.extensions import ExtensionSpec, parse_extension_spec

# report_unused() kinds, the values --strict-unused accepts besides "all".
UNUSED_KINDS = ("overrides", "entries", "keys")

# The forms of verilog.sext and verilog.pad_low, the values --verilog-default-widen-form accepts.
WIDEN_FORMS = ("concat", "cast")


def _list() -> Any:
    return field(default_factory=list)


def _out(default: Any) -> Any:
    return field(default=default, metadata={"output": True})


@dataclass
class RunConfig:
    """Every setting `genesispy` reads. Fields flagged output only steer the output files."""

    # Not a field, so neither an option nor an expand() setting: the path each --input-list
    # directive names before it is resolved, set by cli.parse_args for the cleanup rule.
    listfile_named = ()

    input: list = _list()
    input_list: list = field(default_factory=list, metadata={"output": True})
    top: str | None = None
    top_name: str | None = None
    synth_top: str | None = _out(None)
    parameter: list = _list()
    params_global: bool = False
    defaults: list = _list()
    defaults_entry: str | None = None
    strict_unused: Any = _list()
    ignore_unused: Any = _list()
    verilog_default_widen_form: str = "concat"
    json_cfg: str | None = None
    cfg: list = _list()
    cfg_path: list = _list()
    src_path: list = _list()
    inc_path: list = _list()
    py_path: list = _list()
    py_import: list = _list()
    out_type: str = _out("both")
    product: str | None = _out(None)
    vf_out: str | None = _out(None)
    depend: str | None = _out(None)
    path: str | None = _out(None)
    log: str | None = _out("genesispy.log")
    json_out: str | None = _out(None)
    out_dir: str | None = _out(None)
    synth_dir: str | None = _out(None)
    verif_dir: str | None = _out(None)
    raw_dir: str | None = None
    clean: bool = _out(False)
    parse_only: bool = _out(False)
    gen_only: bool = _out(False)
    no_module_cache: bool = False
    gen_raw: bool = _out(False)
    use_tmp: bool = _out(False)
    keep_tmp: bool = _out(False)
    extensions: list = _list()
    system_verilog: bool = _out(False)
    source_comment: str = "//"
    output_comment: Any = None
    param_footer: bool = True
    j2: bool = False
    unq_style: str = "numeric"
    debug: int = 0
    stdout: bool = _out(False)
    parameter_values: dict = field(default_factory=dict)


OUTPUT_ONLY = frozenset(f.name for f in fields(RunConfig) if f.metadata.get("output"))


def _unused_kinds(flag: str, specs: Any) -> frozenset[str]:
    """The UNUSED_KINDS named by ``flag``'s comma lists, ``all`` expanded."""
    kinds = {k for spec in specs for k in spec.split(",") if k}
    bad = sorted(kinds - {*UNUSED_KINDS, "all"})
    if bad:
        raise ValueError(f"{flag}: unknown kind {bad[0]!r}; "
                         f"expected {', '.join(UNUSED_KINDS)} or all")
    return frozenset(UNUSED_KINDS) if "all" in kinds else frozenset(kinds)


def check_module_name(flag: str, name: str) -> None:
    """Raise ValueError, naming ``flag``, when ``name`` is not a legal module name."""
    if not re.fullmatch(r"[A-Za-z_]\w*", name, re.ASCII) or keyword.iskeyword(name):
        raise ValueError(f"{flag}: {name!r} is not a legal module name")


def normalise(cfg: RunConfig) -> None:
    """Resolve the fields that take a second form. Raises ValueError on a bad value."""
    cfg.strict_unused = _unused_kinds("--strict-unused", cfg.strict_unused)
    cfg.ignore_unused = _unused_kinds("--ignore-unused", cfg.ignore_unused)
    if cfg.top_name is not None:
        check_module_name("--top-name", cfg.top_name)
    specs = []
    for entry in cfg.extensions:
        if isinstance(entry, str):
            try:
                entry = parse_extension_spec(entry)
            except ArgumentTypeError as exc:
                raise ValueError(str(exc)) from exc
        specs.append(entry)
    cfg.extensions = specs
    # -sv is shorthand for '--extension .vpy=.sv'. A different explicit .vpy mapping
    # conflicts, and exactly .vpy=.sv is a redundant no-op.
    if cfg.system_verilog:
        vpy_outs = [out for (in_ext, out, *_) in cfg.extensions if in_ext == ".vpy"]
        non_sv = [out for out in vpy_outs if out != ".sv"]
        if non_sv:
            raise ValueError(
                f"-sv requests '.vpy=.sv' but --extension .vpy={non_sv[0]} "
                f"was also given; mappings conflict."
            )
        if not vpy_outs:
            cfg.extensions.append(ExtensionSpec(".vpy", ".sv"))


def fill_missing(namespace: object) -> None:
    """Set each RunConfig field that ``namespace`` lacks to its default."""
    for f in fields(RunConfig):
        if not hasattr(namespace, f.name):
            default = f.default_factory() if f.default_factory is not MISSING else f.default
            setattr(namespace, f.name, default)
