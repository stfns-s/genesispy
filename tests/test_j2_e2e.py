"""End-to-end check: a j2-syntax template runs through write_module +
import + execute and produces the same Verilog as the genesis-syntax
equivalent.
"""

from __future__ import annotations

import importlib.util
import textwrap

import pytest

from genesispy.template import emitter, runtime


def _import_generated(py_path: str, mod_name: str) -> object:
    spec = importlib.util.spec_from_file_location(mod_name, py_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _reset_runtime_line_maps():
    """Line maps are keyed by path; a recycled tmp path must not inherit one."""
    runtime.clear_line_maps()
    yield
    runtime.clear_line_maps()


def test_j2_e2e_matches_genesis(tmp_path):
    """Same logical template in both flavours yields the same Verilog."""
    genesis_src = textwrap.dedent("""\
        //; W = 4
        module top;
        //; for i in range(W):
            wire r`i`;
        //; # endfor
        endmodule
        """)
    j2_src = textwrap.dedent("""\
        {% W = 4 %}
        module top;
        {% for i in range(W): %}
            wire r{{ i }};
        {% # endfor %}
        endmodule
        """)
    pg = tmp_path / "g.vpy"
    pg.write_text(genesis_src)
    pj = tmp_path / "j.vpy"
    pj.write_text(j2_src)

    out_g = tmp_path / "out_g"
    out_j = tmp_path / "out_j"
    py_g = emitter.write_module(str(pg), str(out_g), output_suffix=".v")
    py_j = emitter.write_module(
        str(pj), str(out_j), output_suffix=".v", syntax="j2"
    )

    mod_g = _import_generated(py_g, "_g_g")
    mod_j = _import_generated(py_j, "_g_j")

    # Each generated module exposes a class named after the input stem.
    cls_g = mod_g.g
    cls_j = mod_j.j

    # Construct each with no manager — the generated body uses
    # self.emit() which writes to an internal buffer; UniqueModule.execute()
    # initialises that buffer before our body runs.
    inst_g = cls_g(_StubMgr())
    inst_j = cls_j(_StubMgr())
    inst_g.execute()
    inst_j.execute()

    def _strip_banner(s: str) -> str:
        # The generated banner mentions the module name (g vs j); strip it.
        return "\n".join(
            ln for ln in s.splitlines() if "module: " not in ln and "Source class:" not in ln
        )

    g_out = inst_g._outfile_handle.getvalue()
    j_out = inst_j._outfile_handle.getvalue()
    g_stripped = _strip_banner(g_out)
    j_stripped = _strip_banner(j_out)
    # Equivalence-only assertion is degenerate if both sides emit nothing
    # (e.g. an emitter regression that drops every self.emit). Anchor with
    # positive content checks and a non-empty floor.
    assert "module top;" in j_stripped
    for i in range(4):
        assert f"wire r{i};" in j_stripped
    assert "endmodule" in j_stripped
    assert g_stripped == j_stripped


class _StubMgr:
    """Minimal manager stand-in for direct UniqueModule construction."""
    def __init__(self):
        self.cfg_handler = None
        self.debug = 0
        self.top = None
        self.synth_top = None
        self.out_type = "both"
        self.no_module_cache = True
        self.gen_raw = False
        self.touched_dirs: list = []


def _j2_body(tmp_path, src: str) -> list:
    """Verilog lines a j2 template emits, without the banner comments."""
    path = tmp_path / "top.vpy"
    path.write_text(src)
    py = emitter.write_module(str(path), str(tmp_path / "out"), output_suffix=".v", syntax="j2")
    inst = _import_generated(py, f"_g_{tmp_path.name}").top(_StubMgr())
    inst.execute()
    text = inst._outfile_handle.getvalue()
    return [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("//")]


@pytest.mark.parametrize(
    "src, body",
    [
        (
            """\
module top;
{% for i in range(2): %}
{%     if i == 0: %}
wire first;
{%     # end if %}
{% endfor %}
wire after;
endmodule
""",
            ["module top;", "wire first;", "wire after;", "endmodule"],
        ),
        (
            """\
module top;
{% for i in range(2): %}
{%     try: %}
wire t{{ i }};
{%     except ValueError: %}
{%         pass %}
{%     # endtry %}
{% endfor %}
wire after;
endmodule
""",
            ["module top;", "wire t0;", "wire t1;", "wire after;", "endmodule"],
        ),
        (
            """\
module top;
{% for i in range(2): %}
{%     if i == 0: %}
wire a;
{% endif %}
wire b{{ i }};
{% endfor %}
endmodule
""",
            ["module top;", "wire a;", "wire b0;", "wire b1;", "endmodule"],
        ),
        (
            """\
module top;
{% for i in range(2): %}
{%     if i == 0: %}
wire a;
{%     # the if ends here %}
{%     endif %}
wire b{{ i }};
{% endfor %}
endmodule
""",
            ["module top;", "wire a;", "wire b0;", "wire b1;", "endmodule"],
        ),
        (
            """\
module top;
{% for k in range(1): %}
{%     if k == 1: %}
{%         for j in range(2): %}
wire x{{ j }};
{%     else: %}
wire y;
{%     endif %}
wire z;
{% endfor %}
endmodule
""",
            ["module top;", "wire y;", "wire z;", "endmodule"],
        ),
        (
            """\
module top;
{% for i in range(2): %}
{%     for j in range(2): %}
wire w{{ i }}{{ j }};
{% endfor %}
wire m{{ i }};
{% endfor %}
endmodule
""",
            ["module top;", "wire w00;", "wire w01;", "wire m0;", "wire w10;", "wire w11;",
             "wire m1;", "endmodule"],
        ),
        (
            """\
module top;
{% for i in range(2): %}
{%
    x = i
%}
wire a{{ x }};
{% endfor %}
endmodule
""",
            ["module top;", "wire a0;", "wire a1;", "endmodule"],
        ),
        (
            """\
module top;
{% for i in range(2): %}
wire a{{ i }};
{%
    x = i
%}
{% endfor %}
wire after;
endmodule
""",
            ["module top;", "wire a0;", "wire a1;", "wire after;", "endmodule"],
        ),
    ],
    ids=["comment_close", "try_close", "endif_unindented", "comment_before_endif",
         "else_after_unclosed_for", "nested_for_unindented_closes", "multiline_leading_blank",
         "multiline_leading_blank_last"],
)
def test_j2_lower_indent_directive_closes_deeper_blocks(tmp_path, src, body):
    """A block closed by a lower-indent directive leaves the stack, so the
    keyword close after it ends the enclosing loop."""
    assert _j2_body(tmp_path, src) == body
