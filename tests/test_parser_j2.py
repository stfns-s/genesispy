"""Tests for parse_vpy(syntax='j2'): Jinja2-like delimiters with full-Python
semantics. Behaviour mirrors the genesis-mode parser; only delimiters change.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from genesispy.reporting import ParseError
from genesispy.template.parser import parse_vpy


def _vpy(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "t.vpy"
    p.write_text(body)
    return p


def _exec_body(src: str, **bindings) -> str:
    """Compile + exec a parsed body with a stub `self` that captures
    self.emit("...") calls and returns the joined output."""
    captured: list[str] = []

    class _Self:
        def emit(self, line):
            captured.append(line)

    # Wrap as a function so 'self' is a parameter.
    wrapped = "def _exec(self):\n" + "\n".join(
        ("    " + ln if ln.strip() else "") for ln in src.splitlines()
    ) + "\n"
    ns: dict = dict(bindings)
    code = compile(wrapped, "<test>", "exec")
    exec(code, ns)
    ns["_exec"](_Self())
    return "\n".join(captured)


# ---------------------------------------------------------------------------
# Single-line directive forms
# ---------------------------------------------------------------------------

def test_plain_text_passthrough(tmp_path):
    p = _vpy(tmp_path, "module foo;\nendmodule\n")
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    assert out == "module foo;\nendmodule"


def test_inline_expression(tmp_path):
    p = _vpy(tmp_path, "wire [{{ N - 1 }}:0] foo;\n")
    out = _exec_body(parse_vpy(str(p), syntax="j2"), N=8)
    assert out == "wire [7:0] foo;"


def test_directive_assignment_and_use(tmp_path):
    p = _vpy(tmp_path, "{% N = 4 %}\nwire [{{ N - 1 }}:0] foo;\n")
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    assert out == "wire [3:0] foo;"


def test_for_loop_with_sentinel_close(tmp_path):
    src = textwrap.dedent("""\
        {% for i in range(3): %}
        foo[{{ i }}]
        {% # endfor %}
        """)
    p = _vpy(tmp_path, src)
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    assert out == "foo[0]\nfoo[1]\nfoo[2]"


def test_if_else(tmp_path):
    src = textwrap.dedent("""\
        {% if N > 0: %}
        big
        {% else: %}
        zero
        {% # endif %}
        """)
    p = _vpy(tmp_path, src)
    assert _exec_body(parse_vpy(str(p), syntax="j2"), N=1) == "big"
    assert _exec_body(parse_vpy(str(p), syntax="j2"), N=0) == "zero"


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------

def test_comment_whole_line_acts_like_blank(tmp_path):
    p = _vpy(tmp_path, "before\n{# this is a comment #}\nafter\n")
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    # Whole-line comment behaves like a blank input line: emit("").
    assert out == "before\n\nafter"


def test_comment_inline_stripped(tmp_path):
    p = _vpy(tmp_path, "x = {{ 1 }} {# c #} y\n")
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    assert out == "x = 1  y"


def test_comment_multiline_consumes_lines(tmp_path):
    src = "before\n{# multi\nline comment\nspans #}after\n"
    p = _vpy(tmp_path, src)
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    # The two intervening lines inside the comment are consumed; the closer
    # line picks up "after" as its plain text.
    assert out == "before\nafter"


# ---------------------------------------------------------------------------
# Multi-line forms
# ---------------------------------------------------------------------------

def test_multiline_directive_parenthesised(tmp_path):
    src = textwrap.dedent("""\
        {% foo = (
            1 + 2 +
            3
        ) %}
        x = {{ foo }}
        """)
    p = _vpy(tmp_path, src)
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    assert out == "x = 6"


def test_multiline_expression(tmp_path):
    src = "wire [{{ N\n  - 1 }}:0] x;\n"
    p = _vpy(tmp_path, src)
    out = _exec_body(parse_vpy(str(p), syntax="j2"), N=8)
    assert out == "wire [7:0] x;"


# ---------------------------------------------------------------------------
# Whitespace modifiers (no-op)
# ---------------------------------------------------------------------------

def test_dash_modifiers_noop(tmp_path):
    src_a = "{%- N = 4 -%}\n{{- N -}}\n"
    src_b = "{% N = 4 %}\n{{ N }}\n"
    pa = tmp_path / "a.vpy"
    pa.write_text(src_a)
    pb = tmp_path / "b.vpy"
    pb.write_text(src_b)
    out_a = _exec_body(parse_vpy(str(pa), syntax="j2"))
    out_b = _exec_body(parse_vpy(str(pb), syntax="j2"))
    assert out_a == out_b == "4"


# ---------------------------------------------------------------------------
# Full-Python expressions inside {{ ... }}
# ---------------------------------------------------------------------------

def test_dict_literal_in_expr(tmp_path):
    p = _vpy(tmp_path, "{{ {0: 'a', 1: 'b'}[k] }}\n")
    out = _exec_body(parse_vpy(str(p), syntax="j2"), k=1)
    assert out == "b"


def test_fstring_in_expr(tmp_path):
    p = _vpy(tmp_path, "{{ f'x={x}' }}\n")
    out = _exec_body(parse_vpy(str(p), syntax="j2"), x=42)
    assert out == "x=42"


def test_brace_escape_in_text(tmp_path):
    # `\{{` is a literal `{{` in plain text.
    p = _vpy(tmp_path, r"x = \{{ literal" + "\n")
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    assert out == "x = {{ literal"


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------

def test_unterminated_directive(tmp_path):
    p = _vpy(tmp_path, "{% x = 1\n")
    with pytest.raises(ParseError, match="unterminated"):
        parse_vpy(str(p), syntax="j2")


def test_unterminated_expression(tmp_path):
    p = _vpy(tmp_path, "x = {{ 1 + 2\n")
    with pytest.raises(ParseError, match="unterminated"):
        parse_vpy(str(p), syntax="j2")


@pytest.mark.parametrize("opener, message", [
    ("{% x = 1\n", "unterminated {% ... %}"),
    ("// {{ unterminated\n", "unterminated {{ ... }}"),
])
def test_unterminated_messages(tmp_path, opener, message):
    p = _vpy(tmp_path, "module top;\n" + opener + "endmodule\n")
    with pytest.raises(ParseError) as ei:
        parse_vpy(str(p), syntax="j2")
    assert ei.value.msg == f"{p}:2: {message}"


@pytest.mark.parametrize("comment", ["# don't change", "# width (bits", '# a "quote', "# [x {"])
def test_directive_comment_holds_quotes_and_brackets(tmp_path, comment):
    template = "{% W = 4  COMMENT %}\nwire [{{ W-1 }}:0] a = 4'b0;\n{# x #}\nendmodule\n"
    plain = _exec_body(parse_vpy(str(_vpy(tmp_path, template.replace("  COMMENT", ""))),
                                 syntax="j2"))
    out = _exec_body(parse_vpy(str(_vpy(tmp_path, template.replace("COMMENT", comment))),
                               syntax="j2"))
    assert out == plain == "wire [3:0] a = 4'b0;\n\nendmodule"


def test_expression_comment_ends_at_line_end(tmp_path):
    p = _vpy(tmp_path, "x = {{ 1 +  # it's (\n 2 }} y\n")
    assert _exec_body(parse_vpy(str(p), syntax="j2")) == "x = 3 y"


def test_j2_hash_inside_string(tmp_path):
    p = _vpy(tmp_path, '// {{ "a#b" }}\n')
    assert _exec_body(parse_vpy(str(p), syntax="j2")) == "// a#b"


def test_unterminated_comment(tmp_path):
    p = _vpy(tmp_path, "x = {# stuff\n")
    with pytest.raises(ParseError, match="unterminated"):
        parse_vpy(str(p), syntax="j2")


def test_directive_must_start_line(tmp_path):
    p = _vpy(tmp_path, "x = 1 {% y = 2 %}\n")
    with pytest.raises(ParseError) as exc:
        parse_vpy(str(p), syntax="j2")
    msg = str(exc.value)
    assert "must start the line" in msg
    # Distinguish from the must-end-the-line error: a buggy parser that
    # raised both messages on every input would still match the first
    # substring; require this error not also bear the other path's hint.
    assert "must end the line" not in msg


def test_directive_must_end_line(tmp_path):
    p = _vpy(tmp_path, "{% x = 1 %} trailing\n")
    with pytest.raises(ParseError) as exc:
        parse_vpy(str(p), syntax="j2")
    msg = str(exc.value)
    assert "must end the line" in msg
    assert "must start the line" not in msg


def test_aligned_directive_indent_is_accepted(tmp_path):
    # 4 spaces inside the directive (one optional leading space dropped, 3 left)
    # is rejected below; a full multiple of 4 after the drop parses.
    p = _vpy(tmp_path, "{%     x = 1 %}\n")  # 5 spaces -> 4 after the drop
    parse_vpy(str(p), syntax="j2")


def test_misaligned_directive_indent(tmp_path):
    p = _vpy(tmp_path, "{%   x = 1 %}\n")  # 3 spaces inside (after the drop, 2)
    with pytest.raises(ParseError, match="misaligned"):
        parse_vpy(str(p), syntax="j2")


def test_tab_in_directive_indent(tmp_path):
    p = _vpy(tmp_path, "{%\tx = 1 %}\n")
    with pytest.raises(ParseError, match="tab character"):
        parse_vpy(str(p), syntax="j2")


@pytest.mark.parametrize("indent, msg", [("\t", "tab character"), ("  ", "misaligned")])
def test_leading_blank_directive_indent_error_names_its_line(tmp_path, indent, msg):
    p = _vpy(tmp_path, f"module top;\n{{%\n\n{indent}x = 1\n%}}\nendmodule\n")
    with pytest.raises(ParseError, match=f":4: {msg}"):
        parse_vpy(str(p), syntax="j2")


def test_block_of_unknown_kind_matches_only_on_top():
    from genesispy.template.parser import _j2_match, _j2_opener_kind

    kind = _j2_opener_kind(["    x = (1 +", "  2):"], 4)
    assert _j2_match([(0, "for"), (1, kind)], "for") == 1
    assert _j2_match([(0, "for"), (1, kind), (2, "if")], "for") == 0
    assert _j2_match([(0, kind), (1, "if")], "for") is None


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

def test_unknown_syntax_raises(tmp_path):
    p = _vpy(tmp_path, "module foo;\n")
    with pytest.raises(ValueError, match="unknown syntax"):
        parse_vpy(str(p), syntax="bogus")


def test_genesis_default_unchanged(tmp_path):
    """Default syntax='genesis' gives the same output as before."""
    p = _vpy(tmp_path, "//; for i in range(2):\nfoo[`i`]\n//; # endfor\n")
    out = _exec_body(parse_vpy(str(p)))  # default
    assert out == "foo[0]\nfoo[1]"


# ---------------------------------------------------------------------------
# Round-trip equivalence: same logic in both flavours produces same output.
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Bare end-keyword block close ({% endfor %} / {% endif %} / {% endwhile %})
# ---------------------------------------------------------------------------

def test_for_loop_with_bare_endfor(tmp_path):
    src = textwrap.dedent("""\
        {% for i in range(3): %}
        foo[{{ i }}]
        {% endfor %}
        """)
    p = _vpy(tmp_path, src)
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    assert out == "foo[0]\nfoo[1]\nfoo[2]"


def test_if_with_bare_endif(tmp_path):
    src = textwrap.dedent("""\
        {% if N > 0: %}
        big
        {% endif %}
        """)
    p = _vpy(tmp_path, src)
    assert _exec_body(parse_vpy(str(p), syntax="j2"), N=1) == "big"
    assert _exec_body(parse_vpy(str(p), syntax="j2"), N=0) == ""


def test_if_else_with_bare_endif(tmp_path):
    src = textwrap.dedent("""\
        {% if N > 0: %}
        big
        {% else: %}
        zero
        {% endif %}
        """)
    p = _vpy(tmp_path, src)
    assert _exec_body(parse_vpy(str(p), syntax="j2"), N=1) == "big"
    assert _exec_body(parse_vpy(str(p), syntax="j2"), N=0) == "zero"


def test_while_with_bare_endwhile(tmp_path):
    src = textwrap.dedent("""\
        {% i = 0 %}
        {% while i < 3: %}
        x{{ i }}
        {%     i += 1 %}
        {% endwhile %}
        """)
    p = _vpy(tmp_path, src)
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    assert out == "x0\nx1\nx2"


def test_nested_loops_bare_keywords(tmp_path):
    src = textwrap.dedent("""\
        {% for i in range(2): %}
        {%     for j in range(2): %}
        c[{{ i }}][{{ j }}]
        {%     endfor %}
        {% endfor %}
        """)
    p = _vpy(tmp_path, src)
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    assert out == "c[0][0]\nc[0][1]\nc[1][0]\nc[1][1]"


def test_mixed_sentinel_and_bare(tmp_path):
    # Outer: bare; inner: sentinel.
    src1 = textwrap.dedent("""\
        {% for i in range(2): %}
        {%     for j in range(2): %}
        a[{{ i }}][{{ j }}]
        {%     # endfor %}
        {% endfor %}
        """)
    # Outer: sentinel; inner: bare.
    src2 = textwrap.dedent("""\
        {% for i in range(2): %}
        {%     for j in range(2): %}
        a[{{ i }}][{{ j }}]
        {%     endfor %}
        {% # endfor %}
        """)
    p1 = _vpy(tmp_path, src1)
    p2 = tmp_path / "t2.vpy"
    p2.write_text(src2)
    out1 = _exec_body(parse_vpy(str(p1), syntax="j2"))
    out2 = _exec_body(parse_vpy(str(p2), syntax="j2"))
    expected = "a[0][0]\na[0][1]\na[1][0]\na[1][1]"
    assert out1 == expected
    assert out2 == expected


def test_bare_endfor_without_opener_errors(tmp_path):
    src = "{% endfor %}\n"
    p = _vpy(tmp_path, src)
    with pytest.raises(ParseError, match="without matching opener"):
        parse_vpy(str(p), syntax="j2")


def test_bare_endif_without_opener_errors(tmp_path):
    src = "{% endif %}\n"
    p = _vpy(tmp_path, src)
    with pytest.raises(ParseError, match="without matching opener"):
        parse_vpy(str(p), syntax="j2")


def test_sentinel_endfor_without_opener_errors(tmp_path):
    # Sentinel-comment close form must error on unmatched-opener too,
    # symmetric with the bare-keyword form.
    src = "{% # endfor %}\n"
    p = _vpy(tmp_path, src)
    with pytest.raises(ParseError, match="without matching opener"):
        parse_vpy(str(p), syntax="j2")


def test_double_close_sentinel_then_bare_errors(tmp_path):
    # `{% # endfor %}` already closes the for-block; the trailing bare
    # `{% endfor %}` is then unmatched and must error.
    src = textwrap.dedent("""\
        {% for i in range(2): %}
        hello
        {% # endfor %}
        between
        {% endfor %}
        """)
    p = _vpy(tmp_path, src)
    with pytest.raises(ParseError, match="without matching opener"):
        parse_vpy(str(p), syntax="j2")


def test_second_bare_endfor_errors(tmp_path):
    src = textwrap.dedent("""\
        module top;
        {% for i in range(2): %}
        wire a;
        {% endfor %}
        {% endfor %}
        """)
    p = _vpy(tmp_path, src)
    with pytest.raises(ParseError, match="without matching opener"):
        parse_vpy(str(p), syntax="j2")


def test_endfor_closes_a_for_in_its_else_branch(tmp_path):
    src = textwrap.dedent("""\
        {% for i in range(2): %}
        x{{ i }}
        {% else: %}
        done
        {% endfor %}
        after
        """)
    p = _vpy(tmp_path, src)
    assert _exec_body(parse_vpy(str(p), syntax="j2")) == "x0\nx1\ndone\nafter"


def test_end_comment_with_no_open_block_of_its_kind_is_a_comment(tmp_path):
    src = textwrap.dedent("""\
        {% for i in range(2): %}
        x{{ i }}
        {%     # end try %}
        {% endfor %}
        after
        """)
    p = _vpy(tmp_path, src)
    assert _exec_body(parse_vpy(str(p), syntax="j2")) == "x0\nx1\nafter"


def test_genesis_directive_passes_through_in_j2_mode(tmp_path):
    # `//;` is the genesis-mode directive sentinel; in j2 mode it has
    # no special meaning and must round-trip as plain Verilog text. Guards
    # against a regression where the parser silently recognises both
    # delimiter sets.
    src = textwrap.dedent("""\
        //; for i in range(3):
        wire foo;
        //; # endfor
        """)
    p = _vpy(tmp_path, src)
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    # Each input line emerges verbatim — no loop unroll, no directive
    # consumption.
    assert out == "//; for i in range(3):\nwire foo;\n//; # endfor"


def test_endfor_substring_not_keyword(tmp_path):
    # `endfor_x = 1` is regular Python, not a block close: the parser
    # must NOT pop the for-block when it encounters this directive.
    src = textwrap.dedent("""\
        {% for i in range(2): %}
        {%     endfor_x = i %}
        x{{ i }}
        {% endfor %}
        """)
    p = _vpy(tmp_path, src)
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    assert out == "x0\nx1"


def test_bare_endfor_with_whitespace_modifiers(tmp_path):
    # `{%- endfor -%}` is the whitespace-modified form; modifiers are a
    # syntactic no-op but must not block keyword recognition.
    src = textwrap.dedent("""\
        {% for i in range(2): %}
        y{{ i }}
        {%- endfor -%}
        """)
    p = _vpy(tmp_path, src)
    out = _exec_body(parse_vpy(str(p), syntax="j2"))
    assert out == "y0\ny1"


def test_roundtrip_equivalence(tmp_path):
    genesis_src = textwrap.dedent("""\
        //; W = 8
        //; for i in range(W):
        wire [`W-1`:0] r`i`;
        //; # endfor
        """)
    j2_src = textwrap.dedent("""\
        {% W = 8 %}
        {% for i in range(W): %}
        wire [{{ W-1 }}:0] r{{ i }};
        {% # endfor %}
        """)
    pg = tmp_path / "g.vpy"
    pg.write_text(genesis_src)
    pj = tmp_path / "j.vpy"
    pj.write_text(j2_src)
    out_g = _exec_body(parse_vpy(str(pg)))
    out_j = _exec_body(parse_vpy(str(pj), syntax="j2"))
    assert out_g == out_j


def _expand_j2(tmp_path, template: str) -> str:
    import genesispy

    src = tmp_path / "top.vpy"
    src.write_text(template)
    return genesispy.expand(src, param_footer=False, j2=True)


def test_j2_multiline_string_value(tmp_path):
    text = _expand_j2(tmp_path, '{% s = """a\nb""" %}\nmodule top;\n{% for i in range(1): %}\n'
                      "{%     t = '''c\n  d''' %}\n// {{ repr(s) }} {{ repr(t) }}\n{% endfor %}\n"
                      "endmodule\n")
    assert "// 'a\\nb' 'c\\n  d'\n" in text


def test_j2_line_map_inside_multiline_directive(tmp_path):
    with pytest.raises(ValueError) as ei:
        _expand_j2(tmp_path, "module top;\n{% x = max(1,\n            2,\n"
                   "            int('x')) %}\nendmodule\n")
    assert f'File "{tmp_path / "top.vpy"}", line 4' in "".join(ei.value.__notes__)


def test_j2_backslash_continuation_across_directives(tmp_path):
    p = _vpy(tmp_path, "{% x = 1 + \\ %}\n{% 2 %}\nwire [{{ x }}:0] w;\n")
    src = parse_vpy(str(p), syntax="j2")
    lines = [ln for ln in src.splitlines() if ln.startswith("# line")]
    assert [ln.split()[2] for ln in lines] == ["1", "3"]
    assert _exec_body(src) == "wire [3:0] w;"


def test_j2_bracket_across_comment_closed_directives(tmp_path):
    p = _vpy(tmp_path, "{% x = max(1,  # c %}\n{%     2)  # d %}\nwire [{{ x }}:0] w;\n")
    src = parse_vpy(str(p), syntax="j2")
    lines = [ln for ln in src.splitlines() if ln.startswith("# line")]
    assert [ln.split()[2] for ln in lines] == ["1", "3"]
    assert _exec_body(src) == "wire [2:0] w;"
