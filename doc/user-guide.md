# genesispy -- User Guide

This guide covers the genesispy hardware-generator framework: what it is, how to install it, how to
write `.vpy` / `.svpy` templates, how elaboration resolves parameters and deduplicates modules, and
how to drive the tool from the command line and from Python. Sections 1 through 4 introduce the
tool, installation, a first run, and the file types involved. Sections 5 through 8 describe the
source layout, elaboration model, template syntax, and a walkthrough. Sections 9 and 10 document the
`genesispy` and `gvpy` command-line interfaces. Section 11 covers extending genesispy with Python
libraries, section 12 lists migration notes for users coming from Genesis2, and sections 13 through
15 cover generated outputs, troubleshooting, and internals. Section 16 describes the Python API.
Appendix A documents the optional j2 (Jinja2-like) template flavour.

## 1. Synopsis

genesispy is a Python port of the Genesis2 hardware-generator framework.
It reads Verilog templates with embedded Python control flow (`.vpy` /
`.svpy` files), elaborates them into a tree of parameterised module
instances, deduplicates byte-equivalent variants, and emits plain
Verilog / SystemVerilog plus the supporting compile-order, dependency,
and product lists. The template language interleaves two layers in the
same source file: ordinary Verilog that describes the hardware, and
Python that decides *which* hardware to instantiate. A single template
plus a configuration tree can elaborate into an entire family of
related chips.

The implementation is pure Python; there is no Perl runtime to install
and no XML config schema in the core CLI. Legacy XML configs convert
once via `genesispy-xml2json`.

## 2. Installing genesispy

The repo lives at `genesispy/` and ships with shell launchers under
`genesispy/bin/` that set `PYTHONPATH` to the sibling `src/` and exec
`python3 -m genesispy.cli`. No build step is required. genesispy needs
Python 3.12 or later (`requires-python` in `pyproject.toml`). An older
interpreter fails with a syntax error, since the `bin/` launchers do not
check the version.

### From a checkout (recommended)

```sh
git clone https://github.com/stfns-s/genesispy.git
cd genesispy
./bin/genesispy --help
```

To make `genesispy` and `gvpy` available on `PATH`, either prepend
`genesispy/bin/` directly or copy `bin/` and `src/` to a shared
location (the launchers resolve `src/` as `../src` relative to their
own directory, symlinks followed). The launchers run `python3`; set
`PYTHON=/path/to/python` to choose another interpreter.

```sh
DEST=/path/to/install-dir
mkdir -p "$DEST"
cp -a bin src "$DEST/"
export PATH="$DEST/bin:$PATH"
```

### Via pip

The latest release, from PyPI:

```sh
pip install genesispy
```

From a checkout:

```sh
pip install -e .
# or
pip install --target /path/to/install-dir .
```

`pip install -e .` exposes all six command lines as console scripts:
`genesispy`, `gvpy`, `genesispy-vp2vpy`, `genesispy-xml2json`,
`genesispy-json2xml` and `genesispy-jinja2j2`. Without an install, the
same six live under `genesispy/bin/`.

### Optional extras

genesispy has no mandatory dependencies. Three extras add optional ones:

```sh
pip install 'genesispy[xml]'        # lxml: pretty-printed genesispy-json2xml
pip install 'genesispy[color]'      # colorama: coloured diagnostics
pip install 'genesispy[import-j2]'  # jinja2: required by genesispy-jinja2j2
```

Without lxml, `genesispy-json2xml` writes with the standard library's
`xml.etree.ElementTree`. Without colorama, messages are uncoloured. The
`genesispy-jinja2j2` helper, which ports stock Jinja2 templates into
genesispy's `--j2` dialect (Appendix A), needs Jinja2. The core CLI does not.

### Verifying the install

```sh
genesispy --version
genesispy --help
```

## 3. Getting Started

### Hello, world

Create `top.vpy`:

```verilog
//; W = parameter("W", 8)
module `mname()` (
    input  wire [`W-1`:0] din,
    output wire [`W-1`:0] dout
);
    assign dout = din;
endmodule
```

Elaborate it:

```sh
genesispy --input top.vpy --top top
```

The run produces `genesis_verif/top.v`, plus `top.vlist` and
`top.depend` under `genesis_synth/` (the lists always go to the output
directory, whichever cone the module lands in). Override the parameter
from the command line, either for the instance at a path or, with
`--params-global`, for every instance that reads it:

```sh
genesispy --input top.vpy --top top -p top.W=16
genesispy --input top.vpy --top top --params-global -p W=16
```

### Editor support

Filetype detection and syntax highlighting for `.vpy` / `.svpy` / `.gvpy` files is available from the
[genesis-editors](https://github.com/stfns-s/genesis-editors.git) repository (Vim/Neovim, Emacs, VS Code).
Install each per its own README.

### Virtual environments

`pip install -e .` works inside any virtualenv. For checkouts using
the in-tree `bin/genesispy` launcher, no venv is required, but the
launcher honours the active Python interpreter, so activating a venv
with a specific Python version simply works:

```sh
python3 -m venv .venv
source .venv/bin/activate
./bin/genesispy --help
```

## 4. File types

| Extension                | Role                                                                 |
|--------------------------|----------------------------------------------------------------------|
| `.vpy`                   | Verilog template with embedded Python (`//;` lines, backtick expressions). Parsed into a generated `.py`, executed, and emitted as `.v`. |
| `.svpy`                  | Same as `.vpy` but emits `.sv` by default (SystemVerilog).           |
| `.json` (config)         | Per-instance parameter overrides, passed via `--json-cfg`. Hierarchical schema (`HierarchyTop` root with `InstanceName`, `Parameters`, `SubInstances`; see 6.3). Replaces Genesis2's XML config. |
| `.py` / `.cfg` (config)  | Python config script, passed via `--cfg`. Uses `configure(name, value)`. Runs under `exec()` with the full standard library available (not sandboxed); helper list in section 11.6. |
| `.xml` (legacy)          | Genesis2 XML config. Not accepted by the core CLI; convert with `genesispy-xml2json in.xml out.json` and pass the resulting JSON. |

The legacy Genesis2 extensions `.vp` / `.svp` are intentionally rejected
to prevent silently mis-executing Perl-era `//;` bodies as Python.

Section 13 lists the files a run writes.

## 5. Source-code structure for using genesispy

The canonical layout, used by every demo under `genesispy/demos/`:

```text
my_design/
├── Makefile              # 3-line shim
├── config.json           # optional --json-cfg input
├── config.py             # optional --cfg input
└── genesis_src/
    ├── top.vpy
    ├── child_a.vpy
    └── child_b.vpy
```

The per-demo `Makefile` sets `TOP` and `INPUTS` and includes the shared
`genesispy/demos/genesispy.mk`:

```make
TOP    := top
INPUTS := top.vpy child_a.vpy child_b.vpy
include ../genesispy.mk
```

`INPUTS` are bare filenames; `genesispy.mk` resolves them via
`--src-path genesis_src`. The shared makefile knows about
`JSON_CONFIG=` and `CFG_CONFIG=` (composable, see section 8), plus
`SIMULATOR=verilator|vcs|vlog|iverilog|xrun` and
`VERILINT=verilator|slang` for downstream lint/sim targets.

### Search paths

- `--src-path DIR` (repeatable) -- search directory for source-file resolution.
- `--inc-path DIR` (repeatable) -- search directory for include-file resolution.
- The two feed different lookups. `--input FILE` searches `src_path + inc_path + ['.']`; `include("file.vpy")` inside a `.vpy` body takes an absolute path, or a relative path that already exists from the current directory, as-is, and otherwise searches `inc_path + ['.']` only.
- So `--src-path` does not resolve an include: a leaf reachable as an input is not automatically reachable as an include.
- The include half mirrors Perl, which resolves `--input` against `SourcesPath` (`Manager.pm:550`) and `include()` against `IncludesPath` (`Manager.pm:716`). Searching `inc_path` for inputs too is a genesispy relaxation.
- `--cfg-path DIR` (repeatable) -- search directory for `--cfg` / `--json-cfg` inputs and for `include(...)` calls inside `.cfg` files.
- `--py-path DIR` (repeatable) -- prepended to `sys.path` before parsing (for `import` statements inside `//;` bodies).

### Putting sources elsewhere

Nothing forces the `genesis_src/` convention; it is just what the demo
makefile expects. Standalone projects can place `.vpy` files anywhere
and pass `--input` / `--src-path` directly.

## 6. Elaboration and parameterization

### 6.1 Elaboration order

Elaboration is a depth-first walk rooted at the `--top` module. Each
`unique_inst(...)` / `generate(...)` / `ununique_inst(...)` call inside a
module's body recursively elaborates the named sub-module before the
parent's body continues; `clone_inst(...)` only registers another
instance of an already elaborated module, and `instantiate()` only
returns the Verilog instance fragment. Parameters propagate top-down; the
parent's overrides are visible to the child *before* the child's body
runs.

After every sub-instance is elaborated, dedup runs: two instances of
the same module name that resolve to the same parameter dict collapse
into one emitted unique module. The mechanics are in
[code-structure.md](./code-structure.md) section 5 (pre-key / post-key cache,
scoped-subtree signature, journaled rollback).

### 6.2 Parameter binding priority

A parameter's value is determined in the following order (lowest to
highest):

1. **In-source default** -- the second argument to `parameter('NAME', default)` in the `.vpy` file. Used when nothing else fires.
2. **Per-module defaults** (`--defaults`) -- the module's entry in a defaults file (see 6.5). Beats the in-source default and nothing else.
3. **`.cfg` Python configs** (`--cfg`) -- call `configure(name, value)`. Beats the defaults.
4. **JSON config** (`--json-cfg`) -- per-instance overrides read from the node whose instance path matches (see 6.3). Beats `.cfg`. Legacy XML configs convert via `genesispy-xml2json`.
5. **CLI `--parameter PATH.NAME=VALUE`** (or `-p`) -- beats everything passed in files. Section 6.3
   gives the rules for a bare `NAME=VALUE`.
6. **Parent's `unique_inst(...)` kwargs** (also `unique_inst_param`, `ununique_inst`) -- beats CLI. When the parent writes `unique_inst('wallace', 'wallace_2', N=2)`, the child sees `N=2` before its body runs, regardless of any config or CLI value.
7. **`parameter('X', val, force=True)`** -- writes at FORCED priority and locks against further override; subsequent parent kwargs, configs, and CLI re-applies are ignored. Mirrors Perl's `force` flag (UniqueModule.pm:1981).

The order holds on every instance, for a path-addressed value as for a
bare one: a scoped `.cfg`, JSON or `--parameter` value on a sub-instance
keeps the priority of its source, and the parameter footer, `--json-out`
and its tiny file follow from it.

Parameters lock once the body has run, as in Genesis2
(`UniqueModule.pm:833, 1246, 314-326`): `parameter`, `define_param`,
`override_param` and `force_param` on an elaborated instance, on a clone,
or on the parent while a child elaborates raise `ParameterError`. A body
may declare a name once; a second `parameter('X', ...)` is fatal, while
`parameter('X', v, force=True)` after a plain declaration is allowed and a
second force is fatal. `get_param` on a name only a parent's keyword set
is fatal, and every such name is reported as a warning when the body
finishes (`Parameter 'X' was passed to ... but it was never actually
declared/used`).

The order is that of Genesis2 (`UniqueModule.pm:64-73`: `DECLARATION=1 < EXTERNAL_CONFIG=2 <
EXTERNAL_XML=3 < CMD_LINE=4 < INHERITANCE=5 < IMMUTABLE=6`), with other numbers. The `--defaults`
tier (`MODULE_DEFAULT=7`, between the declaration and `.cfg`) has no Genesis2 counterpart.

`--json-out` and Genesis2's `-hierarchy` write the parameters that a parent's `unique_inst`
keyword or a force tied under `ImmutableParameters`, and both engines ignore that tag on input:
Genesis2 reads only `{Parameters}` (`ConfigHandler.pm:875-919`), and genesispy only a node's
`Parameters` (`config_handler.py:_find_param`). To pin a value past a parent's `unique_inst`
keyword, use `force_param` (Genesis2) or `parameter(..., force=True)` (genesispy), which both
write at `IMMUTABLE`.

### 6.3 Scoped overrides and the JSON schema

`--parameter PATH.NAME=VALUE` and `configure("PATH.NAME", VALUE)` match
the instance at the exact full path (rightmost dot splits path from
name; the first segment is the top's instance name). The `.cfg` API
takes this form only: `configure`, `get_configuration`,
`exists_configuration` and `remove_configuration` reject a name without
a dot, and `get_configuration` on a name nothing set is a `ConfigError`,
as in Genesis2 (ConfigHandler.pm:1349-1356, 1512). A bare
`-p NAME=VALUE` on the command line is a genesispy extension, enabled by
`--params-global`: it applies to any instance whose body reads
`parameter('NAME', ...)`. Without the flag a bare `-p` is an error, as in
Genesis2 (ConfigHandler.pm:363-366). gvpy accepts a bare `-p` without the
flag. The dotted form works in both engines.

A JSON config is a tree of instance nodes. The root `HierarchyTop` node
names the top; each node carries its own `Parameters` and its children
under `SubInstances`. A value applies to that node only, never to its
descendants:

```json
{"HierarchyTop": {
  "InstanceName": "top",
  "Parameters": [{"Name": "WIDTHS", "__ArrayType__": [4, 8]}],
  "SubInstances": [
    {"InstanceName": "u0", "Parameters": [{"Name": "W", "__Val__": 3}]},
    {"InstanceName": "u1", "Parameters": [{"Name": "W", "__Val__": 4}]}
  ]
}}
```

Each parameter object has a `Name` and exactly one value key: `__Val__`
(or `Val`, the spelling `--json-out` writes), `__ArrayType__`,
`__HashType__`, or `InstancePath` (Genesis2's pointer form, accepted but
without effect). `Doc` and `Range` are ignored. `""` in place of a list
means empty (what `genesispy-xml2json` emits for an empty element). A
file of any other shape is rejected with a `ConfigError` naming the
offending node. A root node that is not empty must carry a string
`InstanceName`, as in Genesis2 (ConfigHandler.pm:844-846), and one that is
not the top's instance name is an error at the first lookup. An empty root
`{"HierarchyTop": {}}` sets nothing.

A node may also carry `UniqueModuleName`, `BaseModuleName`, `TemplateName`,
`CloneOf` and `SynonymFor`, which `--json-out` writes (section 9); the
loader ignores them, so a snapshot can be passed to `--json-cfg`. A forced
item may carry `InputSource`, which the loader also ignores.

Every path-addressed value, whichever source it comes from, enters the
dedup key through `_scoped_subtree_signature`, so sibling instances with
different values don't collapse onto one cached unique module.

An override counts as used when the instance it addresses declares the
name and no parent's keyword or force fixes it. An override on the
command line or in a `.cfg` that no instance reads
(a misspelled name, a wrong path, or a name a parent's `unique_inst`
keyword already fixes) is reported after elaboration as
`warning: override NAME was never used`. The run still exits 0, where
Genesis2's `Finalize` dies (ConfigHandler.pm:436-442). `--strict-unused overrides`
makes it an error (section 6.5). JSON parameters are not checked in either engine.

### 6.4 Parameter types

Parameter values may be any Python value. Scalars (`int`, `bool`,
`str`, `float`), lists, dicts, and nested combinations of the same all
work for in-source reads and for kwargs to `unique_inst`. The
JSON-config roundtrip and the `list=` / `min=` / `max=` range
constraints assume JSON-shaped values. Module dedup compares such values
by content (an `IntEnum` or `StrEnum` member by its value), any other
`Enum` member by its class and member name, a `Fraction`,
`Decimal`, `bytes`, `frozenset` or `range` by its content, and an
elaborated module (the interface-object idiom) by its instance path and
unique module name. Any other Python object in a `unique_inst` keyword
value turns dedup off for that call: the instance is elaborated afresh and
no later call reuses it, so an object changed between two calls gives two
modules. A list or dict that holds itself counts as such an object. Such an
object as a default in the template body keeps only the
second stage of dedup from matching: a later call with equal keywords and
equal path-addressed values reuses the module. A deduplicated instance
receives the first instance's objects, not copies.

`--json-out` writes a parameter that holds an elaborated module as
`{"Name": ..., "InstancePath": "top.a"}`, as Genesis2 does
(ConfigHandler.pm:770-790). Fed back through `--json-cfg`, such an item has
no effect and gives the warning below. A module inside a list, tuple or
dict, at any depth, is written as `{"InstancePath": "top.a"}` in its place,
so `[a, 3]` becomes `"Val": [{"InstancePath": "top.a"}, 3]`. Fed back, an
entry whose value holds such a dict at any depth has no effect either, and
the parameter keeps the template's value. The read gives one warning per
such item or entry, naming the parameter's dotted path, also for a
hand-written file. Genesis2 resolves the path to the instance
([genesis2-incompatibilities.md](./genesis2-incompatibilities.md)
section 4). A value JSON cannot hold, such as a set, a cycle or a custom
object, fails the run with exit status 1 and a message naming the
instance path and the parameter. None
of the three files is then written, and a file already at one of the
three paths is left unchanged.

The banner and the parameter footer print an elaborated module value as
its dotted instance path, such as `IFC_REF = top.tst_rf1_cfg_ifc`. Another
object prints by its own `__repr__`, or as `<module.Class object>` when
its class defines none. The rule applies inside plain lists, tuples and
dicts. A set, a subclass of list, tuple or dict such as a namedtuple, or a
value whose own `__repr__` shows an address, such as a function, prints by
its `__repr__` and can still make the file differ between runs. A list,
tuple or dict met again inside itself prints as `<Recursion on list>`,
`<Recursion on tuple>` or `<Recursion on dict>`.

`parameter(...)` accepts kwargs that mirror Perl's named-arg form
(UniqueModule.pm:1981):

- `force=True` -- write at FORCED priority and lock against override.
- `doc=` -- documentation string.
- `min=` / `max=` / `step=` -- numeric range guard, XOR-exclusive with `list=`.
- `list=` -- allowed-values constraint, XOR with `min/max/step`.
- `opt='yes'|'no'|'try'` -- store-only metadata.

Range is checked at register-time and on every subsequent
`override_param` / `force_param`.

### 6.5 Per-module defaults (`--defaults`)

`--defaults FILE` gives each module a set of parameter defaults, looked up by module name. The
file is a `.py` script defining a `BLOCK_PARAMS` dict, or a `.json` file holding the same tree as
its top-level object; the flag is repeatable and searches `--cfg-path` like `--cfg`.

```python
# design-defaults.py
BLOCK_PARAMS = {
    "ffe": {"N_TAP": 16, "COEF_W": 7},
    "lms": {
        "MU_W": 4,
        "lms_errc_ffe": {"ERR_W": 6},   # a child entry: grouping only
    },
}
```

- Every top-level value is an entry and must be a dict. Inside an entry, a dict value is a child
  entry, not a parameter: it groups entries in the file and passes nothing to its parent or from
  it. An entry name may sit at any depth, once across all files; a repeated name, a non-dict
  entry, a missing file, another extension or a `.py` without `BLOCK_PARAMS` is a `ConfigError`.
- `parameter('N', default)` takes a value from the defaults only when no `.cfg`, JSON,
  `--parameter`, parent keyword or force has set `N`. It reads the module's own entry (its
  `bname`: the template name, or for `generate_w_name` the emitted name) and then the source
  template's (`sname`), parameter by parameter. So an entry for `dotp` serves every name generated
  from `dotp`, and an entry under the generated name overrides it key by key.
- `--defaults-entry NAME` makes the top read entry `NAME` before its own entry and its
  template's. Use it to generate alone, under its template name, a module that a parent normally
  generates under another name. Children of the top read only their own entries. A `NAME` no
  `--defaults` file holds is a `ConfigError`.
- `--top-name NAME` emits the top as `generate_w_name` would, so it reads entry `NAME`, then its
  template's; `--defaults-entry` is read before both.
- Values keep their Python (or JSON) types; there is no string coercion. A parameter whose value
  is itself a dict cannot be given here, since a dict is read as a child entry.
- Every `parameter('N', ...)` call reads the module's entries, whichever source supplies the
  value. The entries count as read, and a key `N` in any of them counts as used. A key outranked by
  another source or by an earlier entry is therefore not reported. An entry no module reads, and
  a key no `parameter()` names, are reported after elaboration:
  `warning: default ghost was never used (--defaults d.py)`,
  `warning: default ffe.N_TAPS was never used (--defaults d.py)`. A key naming a parameter
  declared with `force=True` can never take effect and is reported as
  `warning: default ffe.N_TAP is forced (--defaults d.py)`. The run still exits 0.
- `--strict-unused KIND[,KIND...]` reports the listed kinds as errors: `overrides` (section 6.3),
  `entries` (an unread entry), `keys` (an unused or forced key), or `all`. The run then exits 3
  after elaboration, before any output is written; output from an earlier run stays in place.
  Kinds not listed stay warnings. The kinds are separate because an unread entry is expected when
  one defaults file serves several tops, while an unused key usually is a misspelling.
- `--ignore-unused KIND[,KIND...]` drops the listed kinds without a message, so each kind is an
  error, a warning or not reported. A kind named in both options is an error. A dropped report
  writes nothing, so it does not create the `--log` file. Example, for a block built against a
  design-wide file: `--strict-unused keys,overrides --ignore-unused entries`.
- The parameter footer names the source `defaults file (--defaults)`.

### 6.6 Side outputs

A template can produce files other than its own Verilog: a constraint file or a register description
from a template of another type, and files whose text a Python tool computes. Seven calls do this.
`register_extension`, `add_depend`, `find_file`, `copy_side_file` and `write_side_file` are bare
names in a template body and also methods on the instance (`self.register_extension(...)`).
`get_output_text` is a method of a generated child. `get_emitted_text` is a method of the
instance, written `self.get_emitted_text()`.

- `register_extension(in_ext, out_ext, *, listed=True, comment=None)` maps a template extension to
  an output extension for the rest of the run, like `--extension`. With `listed=False` the outputs
  of those templates are written but appear in no file list (`.vlist`, `.vlist.verif`, `--vf-out`
  and `--product` lists). `comment` is the line-comment prefix of their banner and parameter footer;
  without it they use `--output-comment`. Extensions are lowercased and gain a leading dot.
- `child.get_output_text()` returns the text genesispy will write for the child's own output file:
  body, banner and parameter footer. It works once `generate` (or `generate_w_name`, `unique_inst`)
  has returned, and on a clone it returns the original's text. On an instance still elaborating,
  such as `self`, it raises.
- `self.get_emitted_text(*, clone='source')` returns the text the instance has emitted so far,
  banner included. While the instance elaborates, the parameter footer is not yet in the text. On
  a finished child the footer is present and the text equals `get_output_text()`. It is for a
  template that hands its own output to a tool while it elaborates. Text from an `include()`d
  snippet is part of it and a snippet may call it. It reads the same under gvpy. On a clone it
  returns the original's text by default. With `clone='raise'` it raises `ElaborationError`, and
  with `clone='empty'` it returns an empty string. A child that `generate` or `unique_inst`
  returns for an already elaborated module with equal parameters is a clone, as is one from
  `clone_inst`.
- `self.write_side_file(name, text, *, listed=True)` writes `text` to the file `name`, a bare file
  name with an extension, in the synth or verif directory of the calling instance. `name` is kept as
  given: `x_hwif.rpt` does not become `x_hwif.rpt.v`. A listed file precedes the instance's own
  output in the file lists, so it can hold a package that the output imports. A repeat of a name
  needs the same text and the same `listed`; otherwise, or when `name` is a template's output file,
  the run fails and the message names both instance paths. An instance writes side files only while
  it elaborates: a call on a child after `generate` returned fails, so a parent that wants a file
  for a child writes it on itself.
- `add_depend(path)` adds `path` to the prerequisites in `<top>.depend`, once. Use it for a file the
  template reads outside genesispy, such as a Python helper module or a file a tool includes.
- `find_file(name)` returns the absolute path of `name`, searching `--src-path`, `--inc-path`, then
  the current directory (gvpy: `--inc-path`, then the current directory). `name` may hold
  directories, and an absolute `name` is returned as given. It writes nothing and adds no
  prerequisite. A miss raises an error that names the file, the instance path and the search paths.
- `copy_side_file(name, *, listed=True, edit=None)` copies the file `name`, found as `find_file`
  does, into the output directory under its base name, and adds the source to `<top>.depend`. It
  is `write_side_file` for the file's text, so many instances that copy one file leave one copy.
  `edit` is a function that takes the text and returns the text to write. The copy is a side file,
  so the source name needs an extension. A copy with no `edit` keeps the file's line ends. A file
  that is not UTF-8 raises an error. When the source lies in the output directory (gvpy: the
  current directory), a copy whose text differs from the source raises an error rather than
  overwrite the source, and an unchanged copy is a no-op.

Example: a leaf written in plain Verilog, `sync_cell.v`, kept in the source directory and used by a
template. `sync.vpy`:

```verilog
//; copy_side_file('sync_cell.v')
module `mname` (input clk, input d, output q);
    sync_cell u_sync (.clk(clk), .d(d), .q(q));
endmodule
```

Every instance of `sync` leaves one `sync_cell.v` in the output directory, listed before the
instance's own output. A change to the source file makes `make gen` run again. To rewrite the text
on the way, write `copy_side_file('sync_cell.v', edit=lambda t: t.replace('FAST', 'SLOW'))`.

A file is written only when its content changes, and a side file of a duplicate that `unique_inst`
discards (section 5 of [code-structure.md](./code-structure.md)) is discarded with it.

Example: a constraint template `con.sdcpy`, with `#` comments, kept out of the file lists, next to a
note file written from its text. `top.vpy`:

```verilog
//; register_extension('.sdcpy', '.sdc', listed=False, comment='#')
//; c = generate('con', 'u_con')
//; first = c.get_output_text().splitlines()[0]
//; self.write_side_file(f"{mname()}_notes.txt", f"constraints: {first}\n", listed=False)
module `mname` ();
endmodule
```

`con.sdcpy`:

```text
//; P = parameter('P', 10)
create_clock -period `P` [get_ports clk]
```

`genesispy -i top.vpy -t top --src-path .` writes `genesis_verif/con_unq1.sdc` (banner and footer
with `#`, `create_clock -period 10 [get_ports clk]` between them), `genesis_verif/top_notes.txt` and
`genesis_verif/top.v`; both extra files are absent from `top.vlist`.

The same mapping from the command line is `--extension .sdcpy=.sdc:nolist:comment=#`. The order of
the suffixes is fixed: `:nolist` first, `:comment=PREFIX` last. `PREFIX` runs to the end of the
argument and may contain `:`, so `:comment=#:nolist` sets the prefix `#:nolist` and leaves the
outputs listed. An empty `PREFIX` or any other suffix is an error.

Limits:

- `comment` sets only the banner and footer prefix. The directive prefix of the template source
  stays `--source-comment` (`//;` by default), as the `con.sdcpy` lines above show.
- A call never changes an existing mapping. Repeating a mapping is a no-op. A call that gives an
  already mapped extension another output extension, `listed` or `comment` is an error, whether
  the mapping came from an earlier call, from `--extension` or from the defaults (`.vpy`, `.svpy`).
  Overriding a default stays a command-line operation (`-sv`, `--extension .vpy=.sv`).
- `register_extension` serves templates found by name through `--src-path`. A template passed with
  `--input` is parsed before any template runs, so its extension must be mapped with `--extension`
  on the command line.
- A template of a registered type needs a stem that no other template has. Two same-stem templates
  both given as `--input` raise "two templates cannot share a sanitised stem". Lookup by name takes
  the first file found over the registered extensions, defaults first, and reports nothing. With
  `con.vpy` beside `con.sdcpy`, `generate('con', ...)` uses `con.vpy` and writes `con_unq1.v`.
- Under `gvpy` (section 10) `register_extension` and the `--extension` suffixes work, and `comment`
  applies wherever gvpy prints a comment block. Section 10 states what gvpy does with side files,
  child outputs, `listed` and `add_depend`.

## 7. Syntax

A `.vpy` file is Verilog with two extensions: Python control lines and
backtick-interpolated expressions. Below is a representative example:

```verilog
// Verilog compiler directives need a backslash-escaped backtick: a bare
// backtick opens a genesispy expression and raises ParseError.
\`timescale 1ps/1ps
//; WIDTH = parameter("WIDTH", 8)
//; DEPTH = parameter("DEPTH", 4)
module `mname()` #(
    parameter WIDTH = `WIDTH`,
    parameter DEPTH = `DEPTH`
    ) (
    input  wire [`WIDTH-1`:0] data_in,
    output reg  [`WIDTH-1`:0] data_out
    );

    // Generated register bank
//; for i in range(DEPTH):
    reg [`WIDTH-1`:0] stage_`f"{i:02d}"`;     // i=`i` zero-padded=`f"{i:03d}"`
//; # endfor

    // Conditional initialisation
//; for i in range(DEPTH):
//;     if i % 2 == 0:
    initial stage_`f"{i:02d}"` = `WIDTH`'h`f"{0xa0+i:02x}"`;
//;     else:
    initial stage_`f"{i:02d}"` = `WIDTH`'h`f"{0x50+i:02x}"`;
//;     # endif
//; # endfor

    // Sub-instances via generate + instantiate
//; subs = []
//; for i in range(DEPTH):
//;     subs.append(generate("submod", f"u_sub_{i}",
//;         WIDTH=WIDTH, STAGE=i,
//;         MODE=("fast" if i % 2 == 0 else "slow")))
//; # endfor

//; for s in subs:
    `s.instantiate()`
     (.clk(clk), .din(stage_`f'{s.get_param("STAGE"):02d}'`), .dout());
//; # endfor

    // Manual instantiation: backtick access to the UniqueModule fields.
//; sub = generate("submod", "u_sub_manual", WIDTH=WIDTH, MODE="fast")
    `sub.mname` /*WIDTH=`sub.get_param("WIDTH")`*/ `sub.iname` (.clk(clk));

    // Literal backtick passthrough: \`not_an_expr\`

endmodule
```

### 7.1 Syntax rules

- **Python lines**: start with `//;`. Indent inside the `//;` body to mark Python block bodies.
- **Block close**: needs a sentinel -- `//; # endfor`, `//; # endif`, `//; # endwhile`. The parser has no other way to detect block end.
- **Indent rule**: Python indent = (leading spaces in stripped `//;` content) // 4, so every `//;`
  line, continuation lines of a multi-line statement included, indents by a multiple of four spaces
  (never under an opening bracket). Plain-Verilog lines inherit the indent of the most recent `//;`
  line ending in `:` (block opener). A statement that spans several `//;` lines (unclosed bracket,
  open triple-quoted string or trailing backslash) counts as one line: its first line sets the
  indent and its last line decides whether it opens a block. A `//;` line inside an open
  triple-quoted string is part of the string as written after the `//; ` prefix, with no indent
  rule, so `//; s = """abc` followed by `//; def"""` sets `s` to `'abc\ndef'`.
- **Backticks**: `` `expr` `` interpolates a Python expression. Escape with `` \` `` for a literal backtick, in Verilog text and inside an expression alike. On a line that contains a backtick, a run of backslashes collapses to one backslash, as in Genesis2 (Manager.pm:865-869); a line without a backtick keeps every backslash.
- **String formatting**: use Python f-strings inside backticks -- `` `f"{i:02d}"` `` for zero-padded indices, `` `f"{x:02x}"` `` for hex. (The `pp(value, fmt)` helper from upstream gvpy is gvpy-only: available in `bin/gvpy`-driven flows, not in genesispy elaboration.)

### 7.2 j2 syntax (opt-in: `--j2`)

`--j2` selects a second template flavour with Jinja2-style delimiters (`{% %}`, `{{ }}`, `{# #}`)
around full Python, described in Appendix A.

### 7.3 Provided functions and short names

Bare names bound automatically inside every generated `execute()` body.
The canonical list is `genesispy.template.aliases.EXPECTED_ALIAS_KEYS`;
this section enumerates every entry. (`SIMPLE_ALIASES` next to it holds
only the plain method forwards -- the short names, `include`,
`pyinclude` and `pinclude` are bound separately.) Backticked forms (e.g. `` `mname` ``)
work in plain-Verilog lines via the template parser.

**Short-name strings** (each is a `StrCallable`, so both `mname` and
`mname()` work the same):

- **`mname`** -- unique module name.
  - *Example:* ``module `mname` (...);``
- **`iname`** -- instance name.
  - *Example:* ``// instance: `iname` ``
- **`bname`** -- base module name (the `.vpy` filename stem).
  - *Example:* `//; if bname == 'wallace': ...`
- **`sname`** -- source template name; equals `bname` for non-synonym classes, else the source it was registered against via `synonym(src, trgt)`.
  - *Example:* `//; print(f"derived from {sname}")`

**Parameter definition and access:**

- **`parameter(name, default, **kwargs)`** -- define/read a module parameter. Returns the resolved value (precedence per section 6.2). Kwargs: `force=True`, `doc=`, `min=`/`max=`/`step=`, `list=`, `opt=` (see section 6.4).
  - *Example:* `//; N = parameter('N', 8, min=1, max=64, doc='bit width')`
- **`define_param(name, default, doc=, type=)`** -- declare a parameter, read the configuration as
  `parameter()` does (precedence per section 6.2), and return the value. Accepted kwargs: `doc=`
  (documentation string) and `type=` (type hint, mirrors Genesis2's `Type` flag). To attach a range,
  follow up with `param_range(...)`. To register a range in a single call, use `parameter(...)`
  instead.
  - *Example:* `//; define_param('MODE', 'fast', doc='clock mode')`
- **`doc_param(name, msg)`** -- attach/replace a docstring on an existing parameter. Errors if the parameter isn't registered.
  - *Example:* `//; doc_param('N', 'partial-product bit width')`
- **`param_range(name, *, min=, max=, step=, list_=)`** -- attach/replace the range guard on an existing parameter. Errors on re-definition.
  - *Example:* `//; param_range('N', min=1, max=64, step=1)`
- **`exists_param(name)`** -- `bool`: has this module's body registered `name` via `parameter`/`define_param`?
  - *Example:* `//; if exists_param('DEBUG'): emit('// debug build')`
- **`get_top_param(name)`** -- read a parameter from the top-level module (for cross-hierarchy lookups). Errors if absent.
  - *Example:* `//; clk_mhz = get_top_param('CLK_MHZ')`
- **`list_params()`** -- sorted list of every parameter name registered on this module. Distinct from `get_mod_param_list()` (which returns a `{name: value}` dict).
  - *Example:* `//; for p in list_params(): print(p)  # diagnostic print to stdout, not the outfile`

**Sub-instance creation:**

- **`unique_inst(base, inst, **params)`** / **`generate(base, inst, **params)`** -- request a uniquified sub-instance. `generate` dispatches to `unique_inst` when `unq_style=='numeric'` (default), else to `unique_inst_param`. Returns the child `UniqueModule`.
  - *Example:* `//; w = unique_inst('wallace', 'w0', N=8)`
- **`unique_inst_param(base, inst, **params)`** / **`generate_unq_param(...)`** -- like
  `unique_inst` but the unique name encodes the parent's keywords and the `.cfg` and `--parameter`
  values addressed to the instance's path, the keywords on top (Perl-style param-suffix
  uniquification) instead of a numeric counter. When a `--json-cfg` value or a global
  `--parameter` value outranks such a value, the name shows the value the instance reads. A JSON
  or global `--parameter` value alone adds no pair to the name. A value with no content form,
  such as an object, a cyclic value or one nested past the recursion limit, takes no cache hit:
  each call gets its own module, named with a `_unqN` suffix.
  - *Example:* `//; w = unique_inst_param('wallace', 'w0', N=8)  # -> wallace_N_8`
- **`generate_unq_numeric(...)`** -- explicit numeric-suffix form of `unique_inst`.
  - *Example:* `//; w = generate_unq_numeric('wallace', 'w0', N=8)  # -> wallace_unq1`
- **`ununique_inst(base, inst, **params)`** -- instantiate without uniquification: the bare base
  name is preserved. First call wins the emitted name. A re-call with the same params aliases to it,
  and different resolved params raise `ElaborationError`. When the scoped overrides below the two
  instances differ, the second call elaborates again and compares the generated bodies, blank lines
  and comments ignored, as Perl compares files (UniqueModule.pm:1674): identical bodies alias,
  different ones raise `ElaborationError`. **`generate_base(...)`** is a bare-name alias for the
  same method.
  - *Example:* `//; pll = ununique_inst('pll', 'u_pll')  # emits pll.v`
- **`generate_w_name(base, gen, inst, **params)`** -- register `gen` as a class-level synonym of `base`, then `ununique_inst` the synonym; the emitted module takes `gen`'s name.
  - *Example:* `//; rx = generate_w_name('uart', 'uart_rx', 'u_rx')  # emits uart_rx.v`
- **`clone_inst(src_inst, new_iname)`** / **`clone(...)`** -- another instance of an already-elaborated `UniqueModule`. No re-elaboration; reuses the source's `.v` file. `clone` is a bare-name alias.
  - *Example:* `//; w1 = clone_inst(w0, 'w1')`
- **`synonym(...)`** -- two forms, selected by argument count. With one argument, `synonym(name)` mirrors the current module's outfile under `name` (genesispy instance-level extension). With two arguments, `synonym(src, trgt)` registers `trgt` as a class-level template synonym of `src` (Genesis2 semantics).
  - *Example (one argument):* `//; synonym('adder_alias')`
  - *Example (two arguments):* `//; synonym('adder', 'adder_v2')`

**Sub-instance navigation and query:**

- **`get_subinst(name)`** -- return the child `UniqueModule` for instance `name`; errors if absent.
  - *Example:* `//; w = get_subinst('w0')`
  - A deduplicated instance shares the sub-instances of the first instance with its parameters,
    and a clone those of the instance it copies. A child reached through it is that instance's
    object, and its `get_instance_path()` lies under that instance's path. Build a hierarchical
    reference from the parent's own path and the child's name: `f"{b.get_instance_path()}.x"`, not
    `b.get_subinst('x').get_instance_path()`. `get_instance_obj` and `search_subinst` return the
    same shared objects.
- **`exists_subinst(name)`** -- `bool` membership check.
  - *Example:* `//; if exists_subinst('debug_unit'): ...`
- **`get_subinst_array(pattern="")`** -- list of child `UniqueModule`s whose instance name matches `pattern` (regex; empty = all).
  - *Example:* `//; for w in get_subinst_array(r'^w\d+$'): emit(w.instantiate())`
- **`get_instance_obj(path_or_obj)`** -- resolve a hierarchical path (dotted string walked from the top instance) to the corresponding `UniqueModule`. A `UniqueModule` argument passes through unchanged.
  - *Example:* `//; child = get_instance_obj('top.cluster0.w0')`
- **`search_subinst(*, start_from=, depth=, reverse=, path_regex=, iname_regex=, mname_regex=, bname_regex=, sname_regex=, has_param_regex=, apply_map=)`** -- recursive search over the instance tree. Returns a list of matching `UniqueModule` instances (not a count); each element is the live child object, so `.mname` / `.get_param(name)` / etc. work on it. All regex filters AND-compose; `apply_map` is a final predicate. Snake_case kwargs (Genesis2's CamelCase form is not accepted). Starts from `start_from` (default: top); `depth` bounds the search; `reverse=True` returns post-order.
  - *Example:*

    ```python
    //; matches = search_subinst(
    //;     start_from='top.cluster0',          # root of search; default is the top module (optional)
    //;     depth=3,                            # max levels below start_from (optional)
    //;     reverse=False,                      # pre-order (parents before children) (optional)
    //;     bname_regex=r'^wallace$',           # match base module name (optional)
    //;     iname_regex=r'_lo$',                # match instance name (optional)
    //;     path_regex=r'cluster0/',            # match full instance path; segments are /-joined (optional)
    //;     mname_regex=r'_unq\d+',             # match unique module name (optional)
    //;     sname_regex=r'wallace',             # match source template name (optional)
    //;     has_param_regex=['^N$', '^WIDTH$'], # require both params present (optional)
    //;     apply_map=lambda m: m.get_param('N') >= 8,  # final predicate (optional)
    //; )
    //; for m in matches:
    //;     emit(f"// {m.iname}: N={m.get_param('N')}")
    //; # endfor
    ```

**Output and template helpers:**

- **`instantiate(**ports)`** / **`<child>.instantiate(**ports)`** -- return a Verilog instance fragment. With ports: `MName iname (.p(v), ...)`. Without: `MName iname` so the caller supplies the port list in surrounding text.
  - *Example:* `` `w.instantiate(a=A, b=B, y=Y)` ``
- **`emit(text)`** -- write `text` to the current module's Verilog outfile. Appends a newline automatically (no need for a trailing `\n`). Use this instead of Python `print(...)`, which goes to stdout, not the outfile.
  - *Example:* `//; emit(f'  wire [{N-1}:0] sum;')`

**Diagnostics:**

- **`error(msg)`** -- raise `GenesisPyError`. Prefixes `<module_name>@<instance_path>`.
  - *Example:* `//; if N < 1: error(f'N={N} must be positive')`
- **`warning(msg)`** -- write to stderr and return. Same prefix.
  - *Example:* `//; if N > 32: warning('large N may slow synthesis')`
- **`self.to_string(*args)`** -- return the arguments as text, each through `pprint.pformat`, one
  per line. Mirrors Perl `$self->to_string(...)` (UniqueModule.pm:2911), not byte for byte. No
  bare-name alias.

**Other:**

- **`include(path)`** -- parse another `.vpy` and run its body against the current module, with
  `self` bound to it. The body runs in a *fresh* namespace, not the caller's `execute()` locals.
  Values travel in and out on `self` (see section 11.2). Mirrors Genesis2 `//;include("file.vp")`.
  Resolves `path` as section 5, "Search paths", states.
  - *Example:* `//; include('common_ports.vpy')`
- **`pyinclude(path)`** -- exec a plain `.py` file into the *calling code's own* namespace, so the names it defines stay reachable as bare names for the rest of that module (see section 11.3). Resolves `path` against `--py-path`, then `--inc-path`.
  - *Example:* `//; pyinclude('helpers.py')`
- **`pinclude(path)`** -- deprecated spelling of `pyinclude`; emits a one-time warning to stderr.
- **`register_extension(in_ext, out_ext, *, listed=True, comment=None)`**, **`add_depend(path)`** -- register a template type; add a `.depend` prerequisite. With `self.write_side_file(name, text, *, listed=True)`, `self.find_file(name)`, `self.copy_side_file(name, *, listed=True, edit=None)` and `child.get_output_text()` they are described in section 6.6.
- **`verilog`** -- the module `genesispy.lib.verilog`: literals, sign extension, declarations, port lists and other Verilog text built from Python values (see section 11.7). Bound as a global of the generated module, so a `pyinclude`'d file sees it too.
  - *Example:* `` assign y = x + `verilog.lit(-3, 8)`; ``

**Methods without a bare name** (call them as `self.<name>()` or on a child object):

- **`get_instance_name()`** -- instance name as a plain `str`, the value of `iname`.
  - *Example:* `//; emit(f'// instance {self.get_instance_name()}')`
- **`get_unique_module_name()`** -- unique (emitted) module name as a plain `str`, the value of
  `mname` and of `get_module_name()`.
  - *Example:* `//; w_name = w.get_unique_module_name()  # -> 'wallace_unq1'`
- **`get_parent()`** -- the parent `UniqueModule`, or `None` on the top module. A child reached
  through a deduplicated instance or a clone returns the instance whose sub-instances it is: the
  first instance with those parameters, or the clone's source (see `get_subinst`).
  - *Example:* `//; p = self.get_parent()`
- **`get_top()`** -- the top `UniqueModule`, found by following `get_parent()`. On the top module
  it returns the module itself.
  - *Example:* `//; top_name = self.get_top().get_instance_name()`
- **`get_synonyms()`** -- list of the names that one-argument `synonym(name)` gave this module, in
  call order. The list is a copy, so changing it registers no synonym. A clone carries the list of
  its source.
  - *Example:* `//; for s in self.get_synonyms(): emit(f'// also emitted as {s}')`

## 8. Examples

### 8.1 `many_iterative_wallace_trees`

Files (under `genesispy/demos/many_iterative_wallace_trees/`):

- `genesis_src/top.vpy` -- top-level testbench; sweeps a list of widths.
- `genesis_src/wallace.vpy` -- iterative Wallace-tree reduction, parameterised by `N`.
- `genesis_src/CSA.vpy` -- carry-save adder used by `wallace`.
- `config.json` -- optional per-instance overrides (JSON).
- `config.xml` -- ships *only* in this demo as the Perl-side input for the parity suite (the Perl Genesis2 reference reads XML; genesispy reads `config.json`). Convert legacy XML configs in your own trees via `genesispy-xml2json`.
- `config.py` -- optional Python `.cfg` overrides (lowest external priority -- JSON and CLI both take precedence).
- `Makefile` -- sets `TOP`/`INPUTS` and pulls in `../genesispy.mk`.

#### Build

```sh
cd demos/many_iterative_wallace_trees
make gen                                # default (no config) -- widths=[4,8]
make gen JSON_CONFIG=config.json        # JSON overrides defaults -- widths=[2,5,16,32,64]
# Legacy XML: convert once with `genesispy-xml2json config.xml config.json`
make gen CFG_CONFIG=config.py           # .cfg overrides -- widths=[3,7,11]
make gen JSON_CONFIG=config.json CFG_CONFIG=config.py  # layered: JSON wins per key
make sim                                # default SIMULATOR=verilator
make sim SIMULATOR=vcs                  # override
make clean
make help                               # demo-specific usage table
```

#### Parameter setting precedence (example)

Trace the value of parameter `COND` on the elaborated sub-instance
`top.wallace_2` (the `wallace_2` instance created by
`unique_inst('wallace', 'wallace_2', N=2)` in `top.vpy`). Each row
below sets up genesispy differently and shows which priority level
applies and what value `COND` takes in the generated `wallace_unq1.v`.
The instance exists only when the width list holds 2, so every row reads `config.json`. Its widths
beat those of `config.py`, whose `COND` entries then name instances the run does not create.

| Added to `make gen JSON_CONFIG=config.json` | Highest level that fires | Final value |
|---------------------------------------------|--------------------------|-------------|
| nothing                                     | JSON `Parameters`        | `False`     |
| `CFG_CONFIG=config.py`                      | JSON `Parameters`        | `False`     |
| `EXTRA_FLAGS='-p top.wallace_2.COND=True'`  | CLI                      | `True`      |

#### What `top.vpy` does

```python
//; widths = parameter('WALLACES_WIDTHS', [4, 8])
```

The default `[4, 8]` is used unless JSON/`.cfg` supplies a different
list (see the ladder above). Each iteration of the outer loop:

```python
//; for N in widths:
//;     wallace = unique_inst('wallace', f"wallace_{N}", N=N)
   `wallace.instantiate()` (.pp(pp_`N`), .sum(sum_`N`), .carry(carry_`N`));

//;     wallace_clone = clone_inst(wallace, f"clone_of_wallce_{N}")
   `wallace_clone.instantiate()` (.pp(pp_`N`), .sum(/* ignored */), .carry(/* ignored */));
//; # endfor
```

- `unique_inst('wallace', f"wallace_{N}", N=N)` requests a unique elaboration of `wallace` with `N` overridden. genesispy uniquifies by a canonical-JSON SHA over the resolved parameter dict -- two calls with the same `N` collapse to a single Verilog module.
- `clone_inst(wallace, ...)` adds another instance of the *same* unique module without re-running `wallace`'s body.
- Result depends on the ladder. With JSON `widths=[2,5,16,32,64]`: five unique `wallace_unq*` modules, each used twice (`wallace_<N>` + `clone_of_wallce_<N>`). With the in-source default `[4, 8]`: two unique modules + two clones. With the `.cfg` widths `[3, 7, 11]`: three of each.

#### What `wallace.vpy` does

Iterative Wallace-tree reduction in Python control flow:

```python
//; from math import floor
//; N = parameter('N', 4)
//; height = N
//; width = 2*N
//; step = 0
   ...rectangularise pp[i] into pp_step0...
//; while height > 2:
//;     step += 1
//;     width += 1
//;     for i in range(floor(height/3)):
//;         csa_obj = unique_inst('CSA', f"csa_step{step}_{i}", Width=width-1)
   `csa_obj.instantiate()` (.a(pp`3*i`_step`step-1`), ...);
//;     # endfor
//;     for i in range(height % 3):
        ...carry forward leftovers...
//;     # endfor
//;     height = 2 * floor(height/3) + height%3
//; # endwhile
```

Key points:

- The Python loop *generates SystemVerilog signals and instances* -- it doesn't emit a SystemVerilog `generate` block. genesispy is unrolling at elaboration time.
- `unique_inst('CSA', ..., Width=width-1)` creates one CSA per (step, i), but each unique `Width` resolves to a single Verilog module after dedup.
- Backtick interpolation builds signal names: `pp`2*i`_step`step``.

#### What `CSA.vpy` does

A two-line carry-save adder:

```verilog
//; width = parameter('Width', 4)
module `mname()` (input logic [`width-1`:0] a,b,c, output logic[`width-1`:0] s, co);
   assign s  = a ^ b ^ c;
   assign co = a&b | b&c | a&c;
endmodule
```

#### What `config.json` / `config.py` do

**`config.json`** -- JSON-native schema. Notable structures:

- `WALLACES_WIDTHS` is an `"__ArrayType__": [...]` -- a plain JSON list, fed into `top.vpy`'s outer loop. (The double-underscored sentinels prevent collisions with user hash keys.)
- Each `wallace_<N>` entry under `SubInstances` carries `ImmutableParameters` (`N`, set by the
  `unique_inst('wallace', 'wallace_<N>', N=<N>)` kwargs in `top.vpy` at the `INHERITANCE` tier and
  ignored on input, section 6.2), `Parameters` (`COND`, `ParamHash`, plus showcase keys like
  `ParWithMin`, `ParamComplexStruct`), and a `UniqueModuleName` (`wallace_unq1` ... `wallace_unq5`).
- `clone_of_wallce_<N>` entries carry only `"CloneOf": {"InstancePath": ...}` and reuse the source's `UniqueModuleName` -- that's how genesispy records the clone relationship in the elaborated hierarchy.

**`config.py`** -- a tiny Python script using `configure(name, value)`.
Three lines override `WALLACES_WIDTHS`, `COND`, and `ParamHash`. It is
at the lowest level of the external priority ladder -- JSON, CLI, and
parent kwargs all take precedence over it for any key they set. Useful
when you want overrides expressed in Python (loops, computed values)
for keys not also set in JSON.

#### Output

Run `make gen`; you get:

- `genesis_synth/top.v`, `wallace_unq*.v`, `CSA_unq*.v` -- one Verilog file per *unique* module.
  The wallace count follows the width list: two by default, five with `config.json`.
- `genesis_vlog.vf` -- Genesis2-style compile-order file list at the demo root. `make gen` passes
  `--vf-out`, which suppresses the default `top.vlist` (section 9.4).
- `genesis_synth/top.depend` -- Make-style dependency list.
- `genesis_synth/genesispy_clean.sh` -- removes everything `make gen` produced.

Inspect `genesis_synth/top.v` to see the unrolled instance sequence
the loops in `top.vpy` produced.

### 8.2 Instance generation examples

The `generation_examples/` demo walks through five ways to drive
module generation, one top module per pattern. Each primitive serves
a different purpose -- distinct uniquified modules per parameter set,
a single shared module instantiated many times, renaming the emitted
module, registering a synonym up front, or duplicating an
already-elaborated module without re-running its body:

- `ex1_unique.vpy` -- `unique_inst` in a loop with distinct parameters
  (one uniquified module per param set).
- `ex2_ununique.vpy` -- `ununique_inst` with same-params aliasing (one
  bare-name module shared by multiple instances).
- `ex3_genwname.vpy` -- `generate_w_name` to choose a custom emitted
  module name.
- `ex4_synonym.vpy` -- the split form: explicit `synonym(...)`
  registration + `generate_base(...)` per instance.
- `ex5_clone.vpy` -- `clone_inst` of an already-elaborated unique
  module (keeps the `_unq` suffix; no re-elaboration).

See `genesispy/demos/generation_examples/README.md` for the full
walkthrough -- source listings, exact commands, and expected Verilog
output for each.

### 8.3 `dsp`

The `dsp` demo is the largest example in the tree: a
fixed-point DSP function library pulled in with `include()`
(`functions/f_*.vpy`), three synthesizable tops
(`modules/iir.vpy`, `modules/intg.vpy`, `modules/spec_mux.vpy`), a
fixed-point format library reached through `--py-path`, the
`verilog` helpers of section 11.7, and one testbench per function and
per module. The
templates emit SystemVerilog, so it drives `-sv` alongside
`--src-path`, `--inc-path`, `--py-path`, `--synth-top` and `--vf-out`.

```sh
cd genesispy/demos/dsp
source ../env_setup.sh
make gen
```

It carries its own `Makefile` and build layout rather than the shared
`genesispy.mk`. See `genesispy/demos/dsp/README.md` for the full
walkthrough, and `genesispy/demos/README.md` for how it differs from the
other demos.

## 9. Invoking genesispy

```sh
genesispy --input top.vpy --input child.vpy --top top --json-cfg config.json
# or short:
genesispy -i top.vpy -i child.vpy -t top -j config.json
```

> **Legacy XML configs:** genesispy is JSON-only. Convert once with
> `genesispy-xml2json in.xml out.json` and pass the `.json`. The reverse
> helper `genesispy-json2xml` writes XML that Genesis2 reads. See section 12
> (Migrating from Genesis2) for the conversion notes.

`genesispy --help` is authoritative for the current flags. It groups them
differently: the sections below follow the run phases. Deprecated
spellings are accepted but hidden from `--help`. Section 9.5 lists them.

### 9.1 General

- `-h`, `--help` -- show help and exit.
- `-v`, `--version` -- print version and exit.
- `-d`, `--debug LEVEL` -- debug verbosity level (default: `0`).
- `--log FILE` -- tee error/warning messages and the traceback of a failing template to `FILE`
  (defaults to `genesispy.log`). Each run removes the file of an earlier run and creates a new one
  on its first message, so a clean run leaves no log. Suppress by pointing at `/dev/null`.
- `--clean` -- delete generated files and exit: the raw, synth and verif directories, the default
  lists, and every product the same flags would have written (`--depend`, `--path`, `--product` /
  `--vf-out` with their side-files, the `--json-out` triple, `--log`). Pass the same output flags as
  the generating run. `genesispy_clean.sh` removes the same set. A directory shared with other files
  loses them unless it is, or is an ancestor of, the working directory, a directory on the path an
  input file (`-i`, `--input-list`, `--cfg`, `--json-cfg`, `--defaults`) or a `--src-path`,
  `--inc-path`, `--py-path` or `--cfg-path` directory is named by, or the directory it resolves to.
  The same holds for each template the run parsed and each file it included. `--clean` parses
  nothing and takes those from the `.depend` file the same flags write (`--depend`, else
  `<out-dir>/<top>.depend`). Without that file, as after an earlier `--clean` or clean script, it
  removes no directory whole: it removes only the files the run names, then the directory if it is
  empty. The `.depend` paths are relative to the working directory
  of the generating run, so run `--clean` from that same directory. `--clean` removes a generated
  `<stem>.py` named after a `.depend` entry only when its first line names that entry as its source.
  In a shared directory only the files the run names are removed, and the clean script holds
  `rm -f -- PATH` lines for them.
- `-t`, `--top NAME` -- name of the top module.
- `--top-name NAME` -- emit the `--top` template as NAME, as a parent's `generate_w_name(TOP, NAME)` would: `mname`, `get_base_name()`, the module declaration, the output files (`NAME.v`, the default `NAME.vlist` and `NAME.depend`), the top's instance name (the root of dotted `-p`, `configure()`, JSON paths and `--synth-top`), `get_top_name()` and the `--defaults` entry. `sname` and `TemplateName` stay the template's. NAME must match `[A-Za-z_]\w*` and not be a Python keyword (exit 2); a NAME that is a template, or that a submodule is also emitted as, is an error. A `--json-out` snapshot of such a run is rooted at NAME, so feed it back with the same `--top-name`.
- `--synth-top PATH` -- synthesis-top instance: a top-level instance name (e.g. `core`) or dotted instance path (e.g. `top.core`) bounding the synth cone. Instances at or under this path emit to `genesis_synth/`, all others to `genesis_verif/`. When omitted (Genesis2 default), every emitted file goes to `genesis_verif/`.

### 9.2 Parse phase (`.vpy` -> `.py`)

- `-i`, `--input FILE` -- source `.vpy` file to process. Repeatable.
- `-f`, `--input-list FILE` -- listfile of inputs (bare paths or GNU directives
  `--input/--input-list/--src-path/--inc-path`, inline `# ...` comments allowed, recursive).
  Repeatable.
  A directive argument has `$VAR` / `${VAR}` expanded and is joined to the listfile's directory.
  It is dropped with a warning when it names an undefined variable or a path that does not exist.
  A bare path is kept as written, with no expansion, and resolves against the search paths and the
  current directory (section 12, "`--input-list` listfile syntax"). An unbalanced quote is a usage
  error.
- `--src-path DIR` -- search directory for source-file resolution. Repeatable.
- `--inc-path DIR` -- search directory for include-file resolution. Repeatable.
- The two feed different lookups (section 5, "Search paths"). `pyinclude(...)` searches `py_path +
  inc_path + ['.']`.
- `--py-path DIR` -- prepend `DIR` to `sys.path` before parsing, and the first directory `pyinclude(...)` searches. Repeatable.
- `--py-import NAME` -- import a Python module before parsing. Repeatable.
- `--parse-only` -- run only the parse phase (`.vpy` -> `.py`); skip elaboration.
- `-j2`, `--j2` -- parse templates with the j2 (Jinja2-like) flavour (Appendix A). Stock Jinja2 sources do not parse here as-is; see `genesispy-jinja2j2`.
- `--gen-raw` -- also dump the raw per-module Verilog into `<raw_dir>/` next to the generated `<stem>.py` intermediates.
- `--raw-dir DIR` -- override the raw_dir location (default `./genesis_raw`). Mutually exclusive
  with `--use-tmp`/`--keep-tmp`. The directory persists after the run. `--clean` and `--stdout`
  remove it. A directory shared with other files loses them unless it is, or is an ancestor of, the
  working directory, a directory on the path an input file (`-i`, `--input-list`, `--cfg`,
  `--json-cfg`, `--defaults`) or a `--src-path`, `--inc-path`, `--py-path` or `--cfg-path` directory
  is named by, or the directory it resolves to. There only the files the run names are removed.
- `--use-tmp` -- place the raw directory under a `/tmp` scratch dir.
- `--keep-tmp` -- keep the `/tmp` scratch dir after exit (implies `--use-tmp`).

### 9.3 Elaborate phase (`.py` -> Verilog)

- `--gen-only` -- skip the parse phase; expect generated `.py` files in `raw_dir`. (Despite the name, this runs the elaborate step only.)
- `-j`, `--json-cfg FILE` -- input JSON configuration file. Legacy XML: convert with `genesispy-xml2json` first.
- `--cfg FILE` (alias `--py-cfg`) -- input Python config script (uses `configure(name, value)`). Repeatable.
- `--cfg-path DIR` -- search directory for `--cfg`/`--json-cfg` and for `include(...)` calls inside `.cfg` files. Repeatable.
- `-p`, `--parameter PATH.NAME=VALUE` (or `NAME=VALUE`) -- command-line parameter override. The
  dotted form (e.g. `top.child2.x=2`) applies only to the instance at that exact full path. The
  rightmost dot separates path from name. Plain `NAME=VALUE` needs `--params-global` (section 6.3).
  Repeatable.
  `VALUE` is typed by this rule, applied to the text with surrounding blanks stripped. `true` or
  `false` in any case becomes a bool. An optional sign and digits become an int. Text that
  contains `.`, `e` or `E` and that Python's `float()` accepts becomes a float. Any other text,
  and a blank value, stays the string as typed. So `010` gives `10`, `+5` gives `5`, `1e3` gives
  `1000.0` and `TRUE` gives `True`, while `0x10`, `1_000` and `inf` stay strings. Genesis2
  keeps every `-p` value as a string. A value whose text matters, such as a bit pattern with
  leading zeros, belongs in a `--json-cfg` string or a `.cfg` file.
- `--params-global` -- accept `-p NAME=VALUE` without an instance path (section 6.3).
- `--defaults FILE` -- per-module parameter defaults: a `.py` file defining `BLOCK_PARAMS`, or a `.json` file with the same tree (section 6.5). Outranked by every other source. Searched like `--cfg`. Repeatable.
- `--defaults-entry NAME` -- the top module reads `--defaults` entry `NAME` before its own (section 6.5). Error if no `--defaults` file holds `NAME`.
- `--strict-unused KIND[,KIND...]` -- report unused items of these kinds (`overrides`, `entries`, `keys`, `all`) as errors and exit 3 before writing output (section 6.5). Repeatable.
- `--ignore-unused KIND[,KIND...]` -- drop unused items of these kinds without a message; a kind also in `--strict-unused` stays an error (section 6.5). Repeatable.
- `--verilog-default-widen-form concat|cast` -- default form of `verilog.sext` and `verilog.pad_low` (default: `concat`). `cast` emits SystemVerilog. `verilog.set_widen_form()` and a call's `form=` override it (section 11.7).
- `--no-module-cache` -- disable the unique-module dedup cache (forces fresh modules).
- `--unq-style numeric|param` -- module uniquification style (default: `numeric`). Controls `generate(...)` dispatch.

### 9.4 Output selection and directories

- `--out-type synth|verif|both` -- which output flavour to emit (default: `both`).
- `--out-dir DIR` -- output directory (default: `genesis_synth`). When set, also supplies the default for `--synth-dir` and `--verif-dir`.
- `--synth-dir DIR` -- directory for synth-tagged Verilog.
- `--verif-dir DIR` -- directory for verif-tagged Verilog.
- `--extension EXT_IN=EXT_OUT[:nolist][:comment=PREFIX]` -- pair an input template extension with its emitted-Verilog extension (repeatable). Defaults: `.vpy=.v`, `.svpy=.sv`. User entries override defaults; e.g. `--extension .vpy=.sv` or `--extension .tvpy=.tv`. Leading dots are added on either side if missing; both sides are case-folded. `:nolist` writes the outputs but keeps them out of every file list; `:comment=PREFIX` sets their banner and footer comment prefix (the rest of the argument, verbatim). The suffixes come in that order, and the same pairs can be made from a template with `register_extension` (section 6.6). A file matches the longest registered extension that ends its name, case ignored, and that extension sets its output extension and comment. The genesispy module name strips the file's last extension when that one is registered, else the longest match. gvpy names a file after the longest match, so with `.foo` and `.x.foo` both registered `b.x.foo` is module `b_x` under genesispy and `b` under gvpy.
- `-sv`, `--system-verilog` -- shorthand for `--extension .vpy=.sv`. Errors out if combined with a conflicting `--extension .vpy=...` entry.
- `--source-comment PREFIX` -- line-comment prefix of the source/target language (default: `//`). Sets the directive sentinel (`<comment>;` replaces `//;` in genesis flavour) and is used as the default for `--output-comment`. j2 mode is unaffected. (`--comment` is a deprecated alias; emits a one-time warning.)
- `--output-comment PREFIX | OPEN,CLOSE` -- style for comments emitted into the output (banner,
  parameter footer and `--stdout` separator). A bare prefix (e.g. `#`) emits line comments, and a
  comma-separated pair (e.g. `/*,*/`) emits a wrapping block. Defaults to `--source-comment`.
- `--no-param-footer` -- omit the parameter footer, the comment block genesispy appends after each
  generated module that has parameters (section 13). `--param-footer` is a deprecated flag that does
  nothing: it warns once, and `--no-param-footer` wins in either order.
- `--stdout` -- write generated Verilog to stdout instead of `genesis_synth`/`genesis_verif`. Skips `.vlist`/`.depend`/clean script and removes the raw dir on exit. Overrides `--gen-raw`: no raw `.v` siblings are written and the raw dir is removed regardless.
- `--product FILE` -- write Genesis2-style product file lists. `--product FILE.ext` produces three files: `FILE.ext` (all modules), `FILE.synth.ext` (synth-cone), `FILE.verif.ext` (verif-cone). Suppresses the default `<top>.vlist`/`<top>.vlist.verif`.
- `--json-out FILE` -- write a `HierarchyTop` snapshot of the elaborated module tree (port of Perl `-hierarchy`). Emits three files in `dirname(FILE)`: `FILE` (full: every parameter, declared defaults included, with those a parent keyword or a force set under `ImmutableParameters`), `<stem>-small<ext>` (no `ImmutableParameters`), `<stem>-tiny<ext>` (only `Parameters` set by `--json-cfg` or `--parameter`). Each node carries `InstanceName`, `UniqueModuleName`, `BaseModuleName` (the emitted name) and `TemplateName` (the source template, which differs from the emitted name under `generate_w_name`). In the full file, a forced item whose parameter had a value before the force also carries `InputSource`, the parameter footer label of that value's source. Values are written under `Val`; `--json-cfg` reads that spelling too and ignores the name fields, so a snapshot can be fed back in. A deduplicated instance is recorded as `CloneOf` with no parameters of its own, so a fed-back snapshot sets values only on the instances that were elaborated. Converted with `genesispy-json2xml`, any of the three files is also a Genesis2 `-xml` config that reproduces the run's Verilog, up to unique module names.
- `--vf-out FILE` -- write a single Verilog file-list product to `FILE` (auto-appends `.vf` if missing). Unlike `--product`, no `.synth`/`.verif` side-files are emitted. Suppresses the default `<top>.vlist`/`<top>.vlist.verif`. Mutually exclusive with `--product`.
- `--depend FILE` -- override the dependency-list output path (default: `<top>.depend`).
- `--path FILE` -- write the list of directories touched during elaboration to `FILE`, one absolute
  path per line.

### 9.5 Deprecated aliases

Accepted for compatibility with earlier genesispy releases, hidden from
`--help`, and each warns once per run naming its replacement. They may
be removed at a minor release.

| Deprecated                    | Use instead               | Where          |
|-------------------------------|---------------------------|----------------|
| `-l`, `--inputlist`           | `-f`, `--input-list`      | genesispy      |
| `--synthtop`                  | `--synth-top`             | genesispy      |
| `--json`                      | `-j`, `--json-cfg`        | genesispy      |
| `--cfgpath`                   | `--cfg-path`              | genesispy      |
| `--srcpath`                   | `--src-path`              | genesispy, listfile |
| `--includepath`               | `--inc-path`              | genesispy, listfile |
| `--pythonpath`                | `--py-path`               | genesispy      |
| `--pymodule`                  | `--py-import`             | genesispy      |
| `--flavor`                    | `--out-type`              | genesispy      |
| `--pathfile`                  | `--path`                  | genesispy      |
| `--jsonout`                   | `--json-out`              | genesispy      |
| `--outputdir`                 | `--out-dir`               | genesispy      |
| `--generate-only`             | `--gen-only`              | genesispy      |
| `--systemverilog`             | `-sv`, `--system-verilog` | genesispy      |
| `--unqstyle`                  | `--unq-style`             | genesispy      |
| `--comment`                   | `--source-comment`        | genesispy, gvpy |
| `--param-footer`              | (none; on by default)     | genesispy, gvpy |
| `--inputlist` (in a listfile) | `--input-list`            | listfile       |
| `--libdirs`                   | `--py-path`               | gvpy           |
| `--incdirs`                   | `--inc-path`              | gvpy           |
| `--defparam`                  | `-p`, `--parameter`       | gvpy           |

## 10. gvpy flat-preprocessor mode

`gvpy` is a companion console script for a gvpy/gvp-style flat
preprocessor workflow on top of the same parser/runtime: one or more input
files, each emitted in turn, `--parameter NAME=VALUE` (or `-p`) flat parameters, output to
stdout, no synth/verif directory split.

```sh
gvpy --gvpy-strict --mname top --parameter WIDTH=8 top.vpy > top.v
# or short:
gvpy --gvpy-strict --mname top -p WIDTH=8 top.vpy > top.v
```

Use it when you want gvpy semantics (record-only `generate`/
`instantiate`) instead of genesispy's full elaboration pipeline. See
`demos/gvpy/` for an example.

Usage: `gvpy [options] FILE [FILE ...]` (output goes to stdout). A FILE that exists from the
working directory is used as given. Only when it does not exist is it searched on `--inc-path`,
then the working directory. The `genesispy` command differs: its `--input` searches its path
lists first (section 5, "Search paths").

- `--mname NAME` -- top module name (default: input filename stem, with each character that is not
  legal in an identifier replaced by `_`).
- `--py-path DIR[,DIR...]` -- comma-separated dirs to add to `sys.path`, searched first by `pyinclude()`. Repeatable.
- `--inc-path DIR[,DIR...]` -- comma-separated dirs for `include()`/`pyinclude()` search. Repeatable.
- `-p`, `--parameter NAME=VALUE` -- set a flat parameter consulted by `parameter()`. Repeatable. (`--defparam` is a deprecated hidden alias; emits a one-time warning.)
- `--defaults FILE` -- per-module parameter defaults, as in genesispy (section 6.5); the module name is the file stem or `--mname`. Repeatable. gvpy does not report unused entries.
- `--source-comment PREFIX` -- line-comment prefix of the source/target language (default: `//`). Sets the directive sentinel (`<comment>;` replaces `//;`) and is used as the default for `--output-comment`. (`--comment` is a deprecated alias; emits a one-time warning.)
- `--output-comment PREFIX | OPEN,CLOSE` -- style for comments emitted into the output (banner and
  parameter footer). A bare prefix (e.g. `#`) emits line comments, and a comma-separated pair (e.g.
  `/*,*/`) emits a wrapping block. Defaults to `--source-comment`.
- `--no-param-footer` -- omit the parameter footer, as in genesispy (section 9.4).
- `--extension EXT_IN=EXT_OUT[:nolist][:comment=PREFIX]` -- pair an input template extension with its emitted-Verilog extension. Defaults `.vpy=.v`, `.svpy=.sv`. Repeatable. `:comment=PREFIX` sets the comment prefix of that extension's banner and footer; `:nolist` is accepted and has no effect, since gvpy writes no file list.
- `-j2`, `--j2` -- parse templates with the j2 (Jinja2-like) flavour (Appendix A).
- `--gvpy-strict` -- use gvpy's record-only `generate`/`instantiate`/`synonym` instead of genesispy's elaboration-based versions.
- `--version` -- print version and exit.
- `-h`, `--help` -- show help and exit.

Side outputs (section 6.6): after a successful elaboration gvpy writes every file recorded by
`write_side_file` to the current directory, once per name and only when the content changed. It writes
nothing when elaboration fails. Child outputs are still discarded, so a run can leave a side file on
disk without the Verilog of the child that wrote it. `get_output_text()` on a child returns the child's
module text, banner and footer included. Under `--gvpy-strict` children do not run, so only the top
module's side files are written, and `generate` returns a record without `get_output_text`.
`add_depend` and `listed=False` have no effect.

## 11. Extending genesispy with Python libraries

Perl Genesis2's "Extending With Homemade Perl Libraries" facility
covered `@ISA` injection, `Exporter` patterns, and `-perl_libs`
search paths. The genesispy equivalents are simpler because Python
already has `import` and `sys.path`.

### 11.1 Importing a helper module from a `.vpy` body

Any `//;` line is plain Python, so `import` works directly:

```verilog
//; from math import ceil, log2
//; W = parameter("W", 8)
//; ADDR_BITS = ceil(log2(W))
module `mname()` (
    input wire [`ADDR_BITS-1`:0] addr,
    ...
);
```

For project-local helpers, put them anywhere on `sys.path`:

```sh
genesispy --py-path ./mylib --input top.vpy --top top
```

Then inside `.vpy`:

```python
//; from mylib.utils import next_pow_of_2
//; N = parameter("N", 13)
//; ROUNDED = next_pow_of_2(N)
```

`--py-path` is repeatable. `--py-import NAME` performs the import
itself before parsing if you want side effects (e.g. registering
classes in a module-level registry).

### 11.2 Sharing `.vpy` snippets via `include(...)`

`include("file.vpy")` parses another `.vpy` and runs its body with
`self` bound to the current module. Parameters registered and text
emitted by the included file land in the caller's module:

```python
//; include("common_ports.vpy")
//; include("debug_signals.vpy")
```

Python variables do not cross the boundary in either direction. The
body runs in a fresh namespace holding `self`, the bare-name aliases
(`parameter`, `emit`, `mname`, ...) and `__builtins__`. The caller's
`execute()` locals are not visible to the snippet, and names the
snippet binds do not come back to the caller. Everything shared
travels through `self`.

`include()` resolves its path as section 5, "Search paths", states. Mirrors
Genesis2's `//;include("file.vp")` semantics.

#### Passing arguments to a snippet

`include()` takes a path and nothing else, so arguments travel as an
attribute on `self`. The convention used by the demos is
`self.include_params`: assign a dict immediately before each call.

Caller:

```verilog
//; self.include_params = {'func_name': enc_func, 'width': width, 'direction': 'encode'}
//; include("gray.vpy")
```

Snippet, reading it once at the top and supplying its own defaults:

```verilog
//; h         = self.include_params
//; func_name = h['func_name']
//; width     = h['width']
//; direction = h.get('direction', 'encode')
//; lifetime  = h.get('lifetime', 'static')
```

`include_params` is a plain Python attribute -- genesispy neither
creates nor clears it. Re-assign it before every `include(...)` rather
than mutating the previous dict: a snippet that reads it without a
preceding assignment sees whatever the last caller left behind, or
raises `AttributeError` if nothing ever set it.

To return a value, the snippet sets an attribute on `self` named after
what it generated, merging into whatever is already registered under
that name:

```verilog
//; _d = getattr(self, func_name, {})
//; _d['owidth'] = width
//; setattr(self, func_name, _d)
```

The caller reads it back under the same name:

```verilog
//; owidth = getattr(self, enc_func)['owidth']
```

Pick one key vocabulary per project and stay with it -- nothing
enforces one, so a caller and a snippet that disagree on a key name
fail at `KeyError` time rather than at include time. Working examples
live in `demos/include_examples/genesis_src/`, where `codec.vpy` is
both a caller (of `gray.vpy`) and a snippet (included by `top.vpy`).

### 11.3 Raw-Python include via `pyinclude(...)`

`pyinclude("helpers.py")` execs a plain `.py` file -- for sharing
helper functions when you don't want the included file to look like a
template. It is available in both `genesispy` and `gvpy`.

Where `include()` runs its body in a fresh namespace, `pyinclude()`
execs the file into the *calling code's own* namespace. The rule: a
`pyinclude`'d name is visible exactly where the calling code's own
top-level names are visible. In a module body that is the generated
module's globals, so the names are callable as bare names anywhere in
that module and in no other module. Inside an `include()`'d snippet it
is that snippet's namespace, so they die with the snippet.

```python
# lib/helpers.py
import math

TAPS_MAX = 64

def taps(n):
    return [1 << i for i in range(n)]

def acc_width(weights, iw):
    return iw + math.ceil(math.log2(sum(weights) + 1))
```

```verilog
//; pyinclude("helpers.py")
//; N  = parameter('N', 4)
//; IW = parameter('IW', 8)
//; w  = taps(N)
//; aw = acc_width(w, IW)
module `mname` (
    input signed [`IW-1`:0] din,
    output signed [`aw-1`:0] acc
);
```

Nothing is seeded into the namespace -- there is no `self`, `emit` or
`parameter` inside the `.py`. A generated module's globals are shared
by every instance of that template, so a captured `self` would go stale
as soon as elaboration nested. A helper that needs the module takes it
as an argument:

```python
def declare(mod, name, w):
    mod.emit(f"  wire signed [{w-1}:0] {name};")   # emit() adds the newline
```

```verilog
//; declare(self, "scratch", aw)
```

For the same reason the file is re-exec'd once per instantiation of the
template, which is harmless for a library of `def`s and constants. A
file that must run once per *instance*, or that needs the full alias
set, wants `include()` instead.

A path that exists from the current directory is used as-is; otherwise
`--py-path` directories are searched, then `--inc-path`. A file found in
none of them raises
`ParseError` naming every candidate directory. A target whose extension
is a registered template extension (`.vpy`, `.svpy`) is rejected with a
message pointing at `include()`. The `.py` is recorded as a
prerequisite in the generated `.depend`.

`pinclude(path)` is a deprecated spelling of `pyinclude` and behaves
identically, emitting a one-time warning to stderr. Under `gvpy` both
are additionally bound as instance attributes, so the historical
`self.pinclude(...)` form keeps working.

A working example is `demos/pyinclude_examples/`, where three modules
pyinclude different libraries and each emits a comment naming what its
namespace actually holds.

### 11.4 Rebinding bare-name aliases

The bare names `parameter`, `generate`, `unique_inst`, etc. are just
Python locals in the generated `execute()`. Standard Python scoping
applies: a `.vpy` may rebind them locally (`parameter = my_wrapper`)
to wrap behavior. The original methods are still reachable via
`self.parameter(...)`, etc.

### 11.5 Defining a `UniqueModule` mixin

Every generated module class inherits `genesispy.user_lib.UserMixin`,
an empty class kept as the attachment point for project-wide helpers.
A module loaded with `--py-import` can add methods to it, and they are
then callable as `self.<method>` in every `.vpy` body of the run:

```python
# mymix.py, loaded with --py-import mymix
from genesispy.user_lib import UserMixin

def hello(self):
    return f"// {self.mname} says hello"

UserMixin.hello = hello
```

Subclassing `UserMixin` does nothing on its own: generated classes name
the base class directly, nothing looks for subclasses. This replaces
Perl Genesis2's `@ISA` global-injection pattern.

### 11.6 `.cfg` sandbox helpers

A `.cfg` Python config script (passed via `--cfg`) runs under `exec()`
in a namespace pre-bound with the following names. Full `__builtins__`
are also available (mirrors Genesis2 `do FILE` semantics).

| Name | Purpose |
|------|---------|
| `configure(name, value, **flags)` | Write a value for `path.name` at `EXTERNAL_CONFIG` priority. |
| `get_configuration(name)` | Read the currently-resolved value of `path.name`; `ConfigError` when nothing set it. |
| `exists_configuration(name)` | `bool` membership check for `path.name`. |
| `remove_configuration(name)` | Delete a previously-`configure`d entry. |
| `include(path)` | Load another config: a `.json` path goes through `read_json`, anything else through `read_cfg`. |
| `print_configuration()` | Return the full param database as a string (debug aid; print it yourself). |
| `get_top_name()` | Name of the top module: `--top-name`, else `--top`. |
| `get_synthtop_path()` | Absolute path to the synth output directory (`--synth-dir`). |
| `error(msg)` | Raise `GenesisPyError` (fatal). |
| `warning(msg)` | Write a warning to stderr; return normally. |

A JSON file that `include` reads after `--json-cfg` or another JSON file merges into the values
already read. Sub-instances match on `InstanceName` and parameters on `Name`, at every level. A
parameter that both files set takes the value of the file read later, and genesispy prints
`warning: json config: redefinition of '<path>.<name>' (was set at '<file1>', now at '<file2>')`.
The two files must name the same top instance, or the read fails. A parameter named twice on one
node of one file is an error, as before.

Note that `.cfg` files do **not** receive the bare-name `.vpy` API
(`parameter`, `unique_inst`, etc.) -- there is no module under
elaboration at config-load time. Use `configure(...)` to set values,
not `parameter(...)`.

### 11.7 Verilog text helpers: `genesispy.lib.verilog`

`genesispy.lib.verilog` turns generation-time Python values into the Verilog that denotes them, so
a template does not spell the notation out by hand. It computes no width or format; the caller
supplies both. Inside a `.vpy` body, an `include()`'d snippet and a `pyinclude`'d file it is bound
as the bare name `verilog`; anywhere else, including a `.cfg` file, import it:

```python
//; y_lo = verilog.lit(-3, 8)                      # bare name, no import
//; from genesispy.lib.verilog import decl, lit    # or import what you call often
```

A local of your own named `verilog` shadows the bound module in that scope.

| Call                                                                   | Returns                                                              |
|------------------------------------------------------------------------|----------------------------------------------------------------------|
| `lit(value, width, signed=True, fmt=None)`                             | a sized literal: `8'sd5`, `-8'sd5`, `8'd5`, `8'sb11111011`, `8'shfb` |
| `limit(bound, width, signed=True, symm=False, fmt="bin", fields=True)` | the min or max end of a format: `8'sb1_0000000`, `8'sb0_1111111`     |
| `sext(term, from_w, to_w, msb=None, signed=True, form=None)`           | `term` widened by its sign bit, or by zeros when `signed=False`      |
| `pad_low(term, n, from_w=None, form=None, signed=False)`               | `term` with `n` zero bits appended below its lsb                     |
| `set_widen_form(form)`                                                 | nothing; sets the `form` that `sext` and `pad_low` use by default    |
| `get_widen_form()`                                                     | that default: `"concat"` or `"cast"`                                 |
| `decl(what, signed=None, pad=True, col=())`                            | the type part of a declaration: `signed [3:-6]`                      |
| `port_map(ports, indent=8)`                                            | `.port (net)` lines with the parentheses in one column               |
| `idx(base, i, n, min_width=1)`                                         | a zero-padded name from a family of `n`                              |
| `wrap_sum(head, expr, width=100)`                                      | the lines of `head` plus a `' + '` sum, broken after a `+`           |
| `parenthesize(terms, op=" + ", leaf=2)`                                | one expression, grouped into a balanced tree                         |

```python
lit(5, 8)                          -> "8'sd5"
lit(-5, 8)                         -> "-8'sd5"
lit(5, 8, signed=False)            -> "8'd5"
lit(-5, 8, fmt="bin")              -> "8'sb11111011"
lit(-5, 8, fmt="hex")              -> "8'shfb"
limit("max", 8)                    -> "8'sb0_1111111"
limit("min", 8, symm=True)         -> "8'sb1_000000_1"
limit("min", 8, symm=True, fields=False)
                                   -> "8'sb10000001"
limit("max", 8, signed=False, fmt="hex")
                                   -> "8'hff"
sext("x", 8, 11)                   -> "$signed({ { 3 {x[7]} }, x })"   # .v output
sext("x", 8, 11)                   -> "signed'({ { 3 {x[7]} }, x })"   # .sv output
sext("x", 8, 11, signed=False)     -> "{ { 3 {1'b0} }, x }"
pad_low("x", 3)                    -> "{ x, { 3 {1'b0} } }"
pad_low("x", 3, signed=True)       -> "$signed({ x, { 3 {1'b0} } })"   # .v output
sext("x", 8, 11, form="cast")      -> "11'(signed'(x))"
sext("x", 8, 11, signed=False, form="cast")
                                   -> "11'(unsigned'(x))"
pad_low("x", 3, from_w=8, form="cast")
                                   -> "(11'(x) << 3)"
decl(8, signed=True)               -> "signed [7:0]"
decl(8, signed=False)              -> "       [7:0]"
decl(8, signed=False, pad=False)   -> "[7:0]"
port_map([("clk", "clk"), ("din", "x")])
                                   -> "        .clk (clk),\n        .din (x)"
idx("coef", 3, 12)                 -> "coef03"
parenthesize(["a", "b", "c", "d"]) -> "(a + b) + (c + d)"
```

- By default `lit` writes a negative value as the negation of its magnitude, since Verilog has no
  sign inside a sized literal. For the most negative value of a width that is correct only in a
  self-determined context of that width -- a comparison with, or an assignment to, a
  `width`-bit operand; in a wider context the literal sign-extends before the negation.
  `fmt="bin"` or `fmt="hex"` writes the two's-complement digits instead, `s`-marked when `signed`,
  which is exact in any context. `fmt=None` or `"dec"` is the decimal form.
- `lit` takes as `value` any real number with an integral value and writes it as that integer:
  an `int`, a `bool` (0 or 1), a float such as `8 / 2`, a `Fraction`, a `Decimal` or a numpy
  integer. `lit(8 / 2, 8)` gives `8'sd4` and `lit(True, 1, signed=False)` gives `1'd1`. A
  fractional value such as `2.5`, an infinite or NaN float and a non-number such as `"3"` raise.
  `width` follows the same rule, except that a `bool` raises. A numeric width given to `decl`
  follows the rule for `width` as well: `decl(8.0, False)` gives `       [7:0]` and
  `decl(8.9, False)` raises.
- `decl` takes a width in bits, or any object with `int_bits`, `frac` and `signed` -- a fixed-point
  format -- whose range then carries the binary point: `[int_bits-1:-frac]`. A plain width needs
  `signed`: `decl(8)` raises. A format without `signed` takes the format's own. `col` lists the
  other members of a column of declarations. Both bounds are right-justified to the widest of them.
  `sext`'s `msb` exists for the same ranges, whose sign bit is at `int_bits-1`.
- `sext` and `pad_low` write a term in one of two forms. `"concat"`, the default, is a
  concatenation, valid Verilog-2005. `"cast"` is a SystemVerilog size cast with a signing cast,
  which keeps a signed destination free of slang's `-Wsign-conversion`. It ignores `msb`.
  `pad_low`'s cast form needs `from_w`, and is right only for a destination of exactly
  `from_w + n` bits: the left operand of `<<` takes its width from the context, so a wider
  destination keeps bits the concatenation drops.
- A concatenation is unsigned (IEEE 1364-2005 5.5.1), so the signed concat form of `sext` is
  wrapped to make it a signed expression, as the cast form is. The wrapper is `signed'(...)` when
  the output file of the module under elaboration has the suffix `.sv` (a `.svpy` template, or a
  `.vpy` under `-sv`), and `$signed(...)` otherwise, also outside an elaboration. A snippet that
  `include()` runs takes the suffix of the module that includes it. Both forms then give the same
  value in any context, as an operand of `*`, `<` or `>>>` too. `pad_low` cannot see whether its
  term is signed: pass `signed=True` for a signed term and its concat form gets the same wrapper.
  With the default `signed=False` the text is a plain concatenation. A wrapped result is a call
  or a cast, so a bit select or part select cannot follow it directly.
- A call's `form=` wins. Without it the call takes the default, which
  `--verilog-default-widen-form` sets for the run (section 9.3) and `set_widen_form` overrides.
  Call `set_widen_form` from a `.cfg` file to cover the whole run; a call during elaboration
  warns, since templates elaborated earlier keep the previous form. A Python script that drives
  `Manager` itself calls `set_widen_form` after constructing the `Manager`, which sets the
  default from the flag. In gvpy the files of one run share the default, so a form set while
  processing one file holds for the files after it. For one template, bind the form at its top:

  ```python
  //; from functools import partial
  //; sext = partial(verilog.sext, form="cast")
  ```
- `idx` takes the padding width from the family size `n`, not from `i`, so every member of a
  family has one width and a parent that connects by name builds the same string.
- `parenthesize` changes no value: every term is at the assigned width, and two's-complement
  addition is associative modulo that width. The grouping only steers synthesis away from a
  ripple chain. `op`, without its surrounding spaces, must be an associative operator: `+`, `*`,
  `&`, `|`, `^`, `^~`, `~^`, `&&` or `||`. Any other `op`, such as `-` or `<<`, raises, since its
  balanced grouping is a different expression.

Every function raises `VerilogError`, a subclass of `ValueError`, on a value it cannot write: a
literal that does not fit its width, a `lit` `fmt` other than `None`, `"dec"`, `"bin"` or `"hex"`, a
`lit` value or width that is not an integral number, a width below one bit, a `decl` plain width
without `signed`, a `sext` that does not widen, a `form` other than `"concat"` or `"cast"`, a cast
`pad_low` without `from_w`, a port connected twice, an index outside its family, a `parenthesize`
`op` that is not associative.

## 12. Migrating from Genesis2

Superficial differences (file extensions, `//;` body language, CLI
flag style) are listed below. For behaviour-affecting incompatibilities
-- unique-module hash, JSON-only configs (legacy XML via
`genesispy-xml2json`), post-elaboration dedup -- see
[genesis2-incompatibilities.md](./genesis2-incompatibilities.md).

- **File extension** -- `.vp` -> `.vpy`, `.svp` -> `.svpy`. Configurable via the repeatable `--extension EXT_IN=EXT_OUT` flag (e.g. `--extension .tvpy=.tv` to register a custom pair, or `--extension .vpy=.sv` to redirect the default).
- **`--suffix` removed** -- replaced by `--extension`. `-sv`/`--system-verilog` is preserved as a shorthand for `--extension .vpy=.sv`.
- **`--comment` -> `--source-comment`** -- `--comment PREFIX` is a deprecated alias for
  `--source-comment PREFIX`. It is retained and emits a one-time stderr warning. New flag
  `--output-comment PREFIX | OPEN,CLOSE` controls the style for comments emitted into the output
  (banner, parameter footer and `--stdout` separator) and defaults to `--source-comment`. Genesis2
  has no equivalent to `--output-comment`.
- **`--defaults`** -- genesispy-only; per-module parameter defaults below every other source (section 6.5). Genesis2 has no equivalent. Same for `--defaults-entry`, `--top-name`, `--ignore-unused` and `--strict-unused`; the latter also covers the overrides Genesis2's `Finalize` checks, which Genesis2 always treats as fatal.
- **Parameter footer** -- genesispy-only, on by default
  ([genesis2-incompatibilities.md](./genesis2-incompatibilities.md) section 6).
- **Config input** -- XML support removed from the core CLI; convert legacy XML once with `genesispy-xml2json in.xml out.json` and pass `--json-cfg out.json`. The reverse helper `genesispy-json2xml` writes XML that Genesis2 reads: it restores the `ParameterItem`, `SubInstanceItem` and `List` wrapper elements, writes a list or dict `Val` as `ArrayType`/`HashType`, and writes booleans as `true`/`false`. The converter types an XML value only when that is lossless (`<Val>8</Val>` becomes `8`, `1.5` becomes `1.5`, `true`/`false` become booleans); `010`, `1e3`, `+5` and any other text stay strings, as XML::Simple handed them to Perl. The JSON loader never coerces: a string leaf reaches the template as typed. A JSON `null` round-trips through `genesispy-json2xml` as an empty element, which reads back as `""`.
- **`ImmutableParameters` (input config)** -- ignored by both engines (section 6.2).
- **`//;` body language** -- Perl -> Python.
- **Verilog compiler directives need `` \` `` escaping** -- Genesis2 passes bare `` `timescale ``, `` `default_nettype ``, `` `include ``, `` `uvm_* `` through to the output (Manager.pm:810-820); in genesispy every backtick opens an expression, so a bare directive raises `ParseError`. Write `` \`timescale 1ps/1ps `` to emit a literal backtick. `genesispy-vp2vpy` inserts the escape automatically.
- **`--cfg` config files** -- Perl `eval` -> Python `exec()` (trusted-input, full `__builtins__` exposed -- mirrors Perl `do FILE`). Files are plain Python; `.py` is preferred over `.cfg`.
- **CLI flag style** -- GNU `--input`/`-i`, `--top`/`-t`, ... (Genesis2 used Perl-style `-input`, `-top`).
- **`--input-list` listfile syntax** -- GNU directives only (`--input/--input-list/--src-path/--inc-path`); Genesis2 used `-input/-inputlist/-srcpath/-incpath`. Bare paths default to `--input`. As in Genesis2 (Manager.pm:614-650), a directive argument has `$VAR` / `${VAR}` expanded, is taken relative to the listfile's directory, and is dropped with a warning when it names an undefined variable or a path that does not exist; a bare path is kept as written and resolves later against the search paths.
- **`parameter(...)` kwargs** -- Perl's named-arg form (UniqueModule.pm:1981) maps to keyword
  arguments (section 6.4).
- **`doc_param(name, msg)` / `param_range(name, *, min, max, step, list_)`** -- late-bind documentation and range on an existing parameter (mirror Perl's older API at UniqueModule.pm:558 / :582). Errors if the parameter doesn't exist; `param_range` errors on re-definition.
- **`print(...)` inside `//;` escapes** -- Perl `print "..."` inside `//;` blocks routes to the **generated Verilog file** by default; `print STDOUT/STDERR` explicitly route to the screen. Python `print(...)` writes to `sys.stdout`, not to the module's outfile. Use `emit(...)` to write to the module's Verilog output, or pass `file=sys.stderr` for the diagnostic channel. A mechanical port of debug `print` lines silently loses them from the `.v` output.
- **`Genesis2::UserConfigBase` class form** -- Perl `.cfg` scripts can subclass `Genesis2::UserConfigBase` (PerlLibs/Genesis2/UserConfigBase.pm) to share helper code via OO inheritance. genesispy has no class-form equivalent; import helper modules from the `.cfg` script directly. The injected sandbox functions (`configure`, `get_configuration`, `print_configuration`, `get_top_name`, `get_synthtop_path`, ...) remain in scope through any imported helpers.
- **`--log` default** -- `genesispy.log`, as Perl's `LogFileName = 'genesis.log'` (Manager.pm:103),
  section 9.1.
- **`--product FILE.ext`** -- mirrors Genesis2 `-product` (Manager.pm:1302-1319), section 9.4.
- **`--vf-out FILE`** -- has no Genesis2 counterpart, section 9.4.
- **`self.to_string(*args)`** -- not byte-equal to Perl's `CfgHandler::PrintToString` (section 7.3).
- **`search_subinst(...)` kwargs** -- snake_case (`path_regex=`, `iname_regex=`, ...) where Perl
  uses CamelCase (`PathRegex`, `INameRegex`, ...), section 7.3.
- **`synonym(name)`** -- the one-argument form is a genesispy extension. Perl has only `synonym(src,
  trgt)` (section 7.3).
- **Sub-instances of a deduplicated instance** -- those of its source, where Genesis2 gives it none
  ([genesis2-incompatibilities.md](./genesis2-incompatibilities.md) section 7).
- **`--json-out`** (Perl `-hierarchy`) -- writes JSON in the format of section 9.4. Its sibling file
  names and content differ from Perl's
  ([genesis2-incompatibilities.md](./genesis2-incompatibilities.md) section 4).
- **Names** -- `get_module_name()` returns the unique (emitted) module name and `get_base_name()` the template name, as in Genesis2. Parameter names must match `\w+` in both engines; a synonym target that names an existing template is refused in both.
- **Command-line overrides** -- a bare `-p NAME=VALUE` under `--params-global` and the warning for
  an override no instance reads are genesispy's own, and the `.cfg` API takes `path.name` as
  Genesis2 does (section 6.3).

- **No inputs** -- `genesispy -t top` with no `--input` / `--input-list` / `--gen-only` / `--clean` exits 1 with `no input files`, as Genesis2 does (Manager.pm:400).

### 12.1 `genesispy-vp2vpy` -- mechanical `.vp` -> `.vpy` translator

Status: experimental. Coverage tracks the Genesis2 demo set plus the
`glctest` parity corpus (see `test_parity/test_vp2vpy_parity.py`);
constructs outside that scope may emit a TODO. Report unsupported Perl
patterns as issues.

The `.vp` -> `.vpy` port is mostly mechanical (`$x` -> `x`, fat commas ->
keywords, `{` `}` -> indent + sentinels). `genesispy-vp2vpy` does that
translation as a one-shot pass; the output isn't always idiomatic, but
it parses and elaborates as a starting point for further hand-cleanup.

Run on a file or a directory:

```sh
genesispy-vp2vpy path/to/genesis-source -o path/to/genesis_src
```

The translator needs `perl` on `PATH` with the CPAN module `PPI` installed.
Check with `perl -MPPI -e 1`.

Output extension defaults: `.vp -> .vpy`, `.vph -> .vpy`, `.svp -> .svpy`,
`.svph -> .svpy`.
`--strict` upgrades any unmappable construct to an error;
default behaviour passes the original line through wrapped in
`// TODO vp2vpy: <reason>`, one comment line per Perl source line.
`--check` exits nonzero if any TODO would have been emitted (CI use).
Every Perl construct the walker does not recognise reaches that TODO
path: a bare operator or builtin with no Python spelling (`++` inside an
expression, `shift`, `sort { ... }`, `map`, `grep`, `"@{[ ... ]}"`, a
package-qualified call other than `POSIX::*` and `List::Util::max/min/sum`)
is never copied into the output verbatim.

Implementation: Perl is parsed via the CPAN `PPI` module (run as a
subprocess); Python rewriting is table-driven from
`genesispy.tools.vp2vpy_map`. The translator covers `my`/scalar/array/
hash declarations, `for`/`foreach`/`while`/`until`/`if`/`unless`/`elsif`/
`else` (with `# endX` sentinel injection), postfix conditionals,
ternary, regex bind (`=~` / `!~`), `sprintf`, `defined`/`scalar`/
`length`/`keys`/`values`/`push`/`pop`/`shift`/`unshift`/`join`/`sort`/
`reverse`/`substr`, `print STDERR`, string concatenation (`.`, with
`str()` around non-literal operands), `<=>`/`cmp`, `||=`/`&&=`/`//=`,
`%hash` and `@array` call arguments (`**hash` / `*array`), the Genesis2
user API (`Parameter`, `Generate`, `Instantiate`, `UniqueInst`, `Clone`,
`Synonym`, `Include`, `Pinclude`, ...), backtick expressions inside
Verilog body, multi-line directive continuations, and Verilog
compiler-directive escaping (`` `timescale ``, etc.). `sprintf`, `join`
and `<=>` go through small `_vp2vpy_*` helpers emitted at the top of the
file: `_vp2vpy_sprintf` prints integral floats as ints under `%d`/`%x`
and a conversion with no argument as `0`, as Perl does.

Known limitations:

- `sub NAME { ... }` definitions translate to `def NAME(...): ...` with
  the body walked through the same expression/statement rewriter as
  inline directives. There is no Perl-runtime emulation: `wantarray`,
  `local`, prototype declarations, and closures over outer lexicals are
  not modelled; affected lines emit a TODO.
- Anonymous Perl subs (`sub { ... }` as a value, e.g. callback args) are
  unmappable and emit a TODO.
- Bare `m//` regex against Perl's implicit `$_` is unmappable (use the
  bound form `$x =~ m//`).
- `s///` substitution rewrites the LHS unconditionally; if the original
  used a complex lvalue, expect a TODO.

The translator's smoke + unit suites live in
`genesispy/tests/test_vp2vpy_*.py`; the workspace-level end-to-end
parity test is `test_parity/test_vp2vpy_parity.py`.

## 13. Outputs

A `genesispy` run produces:

- `genesis_raw/<stem>.py` -- generated Python intermediate per `.vpy` input. The raw directory persists after the run (removed by `--clean` or `--stdout`); `--gen-raw` additionally writes the per-module `.v` siblings into it. `--raw-dir DIR` relocates the directory; `--use-tmp` puts it under `/tmp/genesispy_*` (auto-cleaned at exit; `--keep-tmp` preserves the scratch).
- `genesis_synth/<module>.v` -- elaborated Verilog for instances at or under `--synth-top`. (Empty when `--synth-top` is omitted.)
- `genesis_verif/<module>.v` -- elaborated Verilog for instances outside the synth cone (everything when `--synth-top` is omitted, mirroring Genesis2's `SynthTop=undef` default).
- `genesis_synth/<name>` or `genesis_verif/<name>` for a side file -- a file written by `write_side_file` or an output of a registered extension (`<module>.sdc`), in the directory of its instance, with the name as given. A `write_side_file` file precedes its instance's own output in the file lists. An extension output is its instance's own output. An unlisted file of either kind is in no list (section 6.6).
- `<outputdir>/<top>.vlist` -- full compile-order file list (every emitted `.v` and every listed side file, regardless of synth/verif tag). Suppressed when `--product` or `--vf-out` is set.
- `<outputdir>/<top>.vlist.verif` -- emitted only when at least one verif-tagged file exists. It
  lists verif + synth_and_verif paths. A run without one removes the file of an earlier run.
  Suppressed when `--product` or `--vf-out` is set.
- `<top>.depend` -- Make-style dependency list, written whenever files are flushed to disk (not
  under `--stdout` or `--parse-only`). `--depend FILE` renames it. Its prerequisites are the parsed
  templates and the `include()`d files. Target is the `.vlist` by default, or the named product file
  under `--product`/`--vf-out`. Every successful run renews the mtime of the target, also when its
  content is unchanged, so a Makefile that includes the `.depend` file does not rerun the generator.
  A run that fails before the lists are written leaves that mtime alone. The Verilog files, the
  other lists and the clean script are rewritten only when their content changes.
- `genesispy_clean.sh` -- sweeps the run's output products.
- Optional `--json-out FILE` -- resolved configuration tree (three siblings, see section 9.4).
- Optional `--product FILE.ext` (Genesis2 compat) -- writes `FILE.ext`, `FILE.synth.ext`, `FILE.verif.ext` product lists (the extension is split off with `os.path.splitext`, so an extensionless `FILE` gives `FILE`, `FILE.synth`, `FILE.verif`); suppresses the default `.vlist` pair.
- Optional `--vf-out FILE` -- writes a single `FILE` product list (no side-files); suppresses the default `.vlist` pair.
- Optional `--path FILE` -- directories touched during elaboration.

The parameter footer follows each generated module that has parameters, unless `--no-param-footer`
is given (section 9.4). It lists every resolved parameter with its value and the configuration
source it came from. Unlike the module banner, which is written before the template body runs, it is
written after, so it also shows parameters the body resolves with `parameter()`. Sources are named
from the priority ladder, highest wins: `forced (force_param)` > `parent instantiation` (a parent's
`unique_inst` keyword argument) > `command line (--parameter)` > `config file (--json-cfg)` >
`config script (--cfg / configure)` > `defaults file (--defaults)` > `declaration default`. A
parent's `unique_inst` keyword argument thus outranks `--parameter`. A forced parameter that had a
value before the force also names that value's source after a second `<-`, as in `<- forced
(force_param) <- defaults file (--defaults)`. The block uses the comment prefix of the template's
extension when one is registered (section 6.6), else the `--output-comment` style. Under module
deduplication one emitted file can back several instances, and the block reports the elaboration
that produced the file.

## 14. Troubleshooting

### "ParseError: without matching opener"

Raised in j2 mode only: the j2 scanner keeps a block stack, and a
`{% endfor %}` / `{% endif %}` / `{% endwhile %}` (or the sentinel
spelling `{% # endfor %}`) arrived with no opener on it. The genesis
flavour has no block stack: a `//; # endfor` is a plain comment there,
and a missing or extra sentinel shows up as misplaced Verilog, not as
this error. Causes:

- The block opener (`{% for ...: %}`, `{% if ...: %}`, `{% while ...: %}`) is missing the trailing `:` -- without it the parser doesn't recognise the line as opening a block, so the matching close looks unmatched.
- An earlier close was already eaten by a parent block.
- A `{% %}` directive whose body strips to exactly `endfor` / `endif` / `endwhile` is always treated as a block close, even if you intended it as a Python expression.

### Tracebacks point at `<gen>.py` line numbers

`template/runtime.py` maintains a `LINE_MAP` that rewrites
`File "<gen>.py", line N` frames back to the `.vpy` source. When that
remap is absent, you are looking at the generated intermediate; the
`.py` stays under `genesis_raw/` after the run, so open it there and
check that the failing line matches what you expected the template to
emit.

### `include("file.vpy")` reports `find_file: file ... not found`

`include()` searches only the paths section 5, "Search paths", names. It
does not search the directory holding the calling `.vpy`: a leaf sitting beside its caller
is still unreachable unless that directory is on `--inc-path` or is the
cwd. A string-named `unique_inst("leaf")` is the other way round: a template
not named on the command line is searched under the cwd and `--src-path`,
never `--inc-path` (Genesis2 `load_base_module`). Add the include directory:

```sh
genesispy --inc-path ./shared --input top.vpy --top top
```

### JSON config rejected, or a value not applied

The loader accepts only the `HierarchyTop` shape shown in 6.3 and
reports the first offending node. A value that loads but never reaches
its instance is on the wrong node: values apply to the node whose
`InstanceName` path matches the instance, never to descendants. Inspect
with `--json-out hier.json` to see the instance tree genesispy built.
Nested `__ArrayType__` / `__HashType__` wrappers inside a value are
unwrapped only at the top level; deeper sentinel keys pass through with
the key visible.

### Debug flags

- `--debug 1` -- enable per-phase progress messages (the only implemented level).

## 15. Behind the curtain

Three core subsystems do the work, backed by two shared modules:

- **`genesispy.template`** -- the `.vpy` parser, generated-module emitter, and runtime. See [interfaces.md](./interfaces.md) sections `genesispy.template.parser` / `emitter` / `runtime` and [code-structure.md](./code-structure.md) section 4.
- **`genesispy.unique_module.UniqueModule`** -- the elaborated-instance class. Owns parameter state, sub-instance registration, output buffering, and the bare-name API (`parameter`, `unique_inst`, `instantiate`, `emit`, ...). See `interfaces.md` `genesispy.unique_module.UniqueModule`.
- **`genesispy.manager.Manager`** -- pipeline orchestrator: parse, elaborate (DFS from `--top`), flush outputs. See `interfaces.md` `genesispy.manager.Manager` and [code-structure.md](./code-structure.md) section 3 (Pipeline).

Shared dedup and output state lives in **`genesispy.cache`**
(`MODULE_CACHE`, `OUTFILE_CONTENT_CACHE`, `UNUNIQUE_REGISTRY`,
`OUTFILE_TAGS`); see `interfaces.md` `genesispy.cache` for the canonical
interface. Configuration resolution lives in
**`genesispy.config_handler.ConfigHandler`**; see
`interfaces.md` `genesispy.config_handler.ConfigHandler`.

For incompatibilities relative to Perl Genesis2 (hash algorithm,
post-elaboration dedup, `--json-out` sibling-filename divergence), see
[genesis2-incompatibilities.md](./genesis2-incompatibilities.md).

## 16. Python API

The package `genesispy` offers three functions for a program that runs genesispy in its own
process. `expand()` expands one template and returns the text of its top module.
`add_parameter_arguments()` and `parameter_kwargs()` let a program offer the command's parameter
options and pass them on to `expand()`.

The examples use this template, saved as `blk.vpy`:

```verilog
//; width = parameter('WIDTH', 8)
//; taps = parameter('TAPS', [1, 2])
module `mname` (input [`width-1`:0] d);
// taps: `taps`
endmodule
```

### 16.1 Summary

| Function                                         | Returns | Raises                                             |
|--------------------------------------------------|---------|----------------------------------------------------|
| `expand(path, name=None, **settings)`            | `str`   | `TypeError`, `GenesisPyError`, template exceptions |
| `add_parameter_arguments(parser, *, paths=None)` | `None`  | `argparse.ArgumentError`                           |
| `parameter_kwargs(options)`                      | `dict`  | -                                                  |

Section 16.3 lists the argument errors of `expand()` and section 16.8 the other errors.
`add_parameter_arguments()` raises `argparse.ArgumentError` when `parser` already defines one of
its option strings.

### 16.2 `expand()`

`expand(path, name=None, **settings)` parses the template file at `path`, a `str` or a path
object, elaborates it as the top module and returns the final text of that module. The text is
what the `genesispy` command writes for the same inputs. The call writes nothing in the working
directory.

A `path` that exists from the working directory is used as given. Only when it does not exist is
it searched on `src_path`, then `inc_path`, then the working directory. The command differs: its
`--input FILE` searches that list in that order even when the file exists as given (section 5,
"Search paths"),
so a same-named file in a search directory wins there.

```python
import genesispy

text = genesispy.expand("blk.vpy", param_footer=False)
print(text, end="")
```

```text
// Genesis-Py generated module: blk
// Source class: blk
module blk (input [7:0] d);
// taps: [1, 2]
endmodule
```

The top module takes the name of the file stem, `blk` here. `name` emits it under another name
(section 16.5). Children are found as the command finds them, on the source path, which holds the
working directory and then each `src_path` entry.

### 16.3 Settings

The keyword arguments of `expand()` are the fields of `genesispy.run_config.RunConfig`. Their
names are the `dest` names of the command's options, so `--json-cfg FILE` is `json_cfg="FILE"`
and `--no-param-footer` is `param_footer=False`. A setting given as `None` keeps its default. The
table lists every field in order, with the option that sets it, its type, its default and whether
`expand()` accepts it.

| Setting                      | Option                         | Type         | Default           | expand() |
|------------------------------|--------------------------------|--------------|-------------------|----------|
| `input`                      | `--input`                      | list of path | `[]`              | no       |
| `input_list`                 | `--input-list`                 | list of path | `[]`              | no       |
| `top`                        | `--top`                        | str          | `None`            | no       |
| `top_name`                   | `--top-name`                   | str          | `None`            | no       |
| `synth_top`                  | `--synth-top`                  | str          | `None`            | no       |
| `parameter`                  | `--parameter`                  | list of str  | `[]`              | yes      |
| `params_global`              | `--params-global`              | bool         | `False`           | yes      |
| `defaults`                   | `--defaults`                   | list of path | `[]`              | yes      |
| `defaults_entry`             | `--defaults-entry`             | str          | `None`            | yes      |
| `strict_unused`              | `--strict-unused`              | kinds        | `[]`              | yes      |
| `ignore_unused`              | `--ignore-unused`              | kinds        | `[]`              | yes      |
| `verilog_default_widen_form` | `--verilog-default-widen-form` | str          | `'concat'`        | yes      |
| `json_cfg`                   | `--json-cfg`                   | path         | `None`            | yes      |
| `cfg`                        | `--cfg`                        | list of path | `[]`              | yes      |
| `cfg_path`                   | `--cfg-path`                   | list of path | `[]`              | yes      |
| `src_path`                   | `--src-path`                   | list of path | `[]`              | yes      |
| `inc_path`                   | `--inc-path`                   | list of path | `[]`              | yes      |
| `py_path`                    | `--py-path`                    | list of path | `[]`              | yes      |
| `py_import`                  | `--py-import`                  | list of str  | `[]`              | yes      |
| `out_type`                   | `--out-type`                   | str          | `'both'`          | no       |
| `product`                    | `--product`                    | path         | `None`            | no       |
| `vf_out`                     | `--vf-out`                     | path         | `None`            | no       |
| `depend`                     | `--depend`                     | path         | `None`            | no       |
| `path`                       | `--path`                       | path         | `None`            | no       |
| `log`                        | `--log`                        | path         | `'genesispy.log'` | no       |
| `json_out`                   | `--json-out`                   | path         | `None`            | no       |
| `out_dir`                    | `--out-dir`                    | path         | `None`            | no       |
| `synth_dir`                  | `--synth-dir`                  | path         | `None`            | no       |
| `verif_dir`                  | `--verif-dir`                  | path         | `None`            | no       |
| `raw_dir`                    | `--raw-dir`                    | path         | `None`            | yes      |
| `clean`                      | `--clean`                      | bool         | `False`           | no       |
| `parse_only`                 | `--parse-only`                 | bool         | `False`           | no       |
| `gen_only`                   | `--gen-only`                   | bool         | `False`           | no       |
| `no_module_cache`            | `--no-module-cache`            | bool         | `False`           | yes      |
| `gen_raw`                    | `--gen-raw`                    | bool         | `False`           | no       |
| `use_tmp`                    | `--use-tmp`                    | bool         | `False`           | no       |
| `keep_tmp`                   | `--keep-tmp`                   | bool         | `False`           | no       |
| `extensions`                 | `--extension`                  | list of spec | `[]`              | yes      |
| `system_verilog`             | `--system-verilog`             | bool         | `False`           | no       |
| `source_comment`             | `--source-comment`             | str          | `'//'`            | yes      |
| `output_comment`             | `--output-comment`             | comment      | `None`            | yes      |
| `param_footer`               | `--no-param-footer`            | bool         | `True`            | yes      |
| `j2`                         | `--j2`                         | bool         | `False`           | yes      |
| `unq_style`                  | `--unq-style`                  | str          | `'numeric'`       | yes      |
| `debug`                      | `--debug`                      | int          | `0`               | yes      |
| `stdout`                     | `--stdout`                     | bool         | `False`           | no       |
| `parameter_values`           | -                              | mapping      | `{}`              | yes      |

`expand()` uses its own default for three settings. `params_global` is `True` (section 16.4),
`raw_dir` is a temporary directory (section 16.7), and `log` is `None`, so the call writes no log
file. `input`, `top` and `top_name` are set from `path` and `name`. The other settings marked `no`
steer output files that `expand()` does not write.

The type column names what a setting takes:

| Type           | Value                                                                                |
|----------------|--------------------------------------------------------------------------------------|
| `bool`         | `True` or `False`                                                                    |
| `int`          | an `int` that is not a `bool`                                                        |
| `str`          | a `str`                                                                              |
| `path`         | a `str` or a path object (`os.PathLike`)                                             |
| `list of str`  | a `list` or `tuple` of `str`                                                         |
| `list of path` | a `list` or `tuple` of `path` values                                                 |
| `kinds`        | a `list`, `tuple`, `set` or `frozenset` of `--strict-unused` values (section 6.5)    |
| `list of spec` | a `list` or `tuple` of `--extension` strings or `genesispy.extensions.ExtensionSpec` |
| `comment`      | a `str` or an `(OPEN, CLOSE)` tuple of `str`                                         |
| `mapping`      | a mapping from `NAME` or `PATH.NAME` strings to values (section 16.4)                |

A `str` given to `source_comment` or `output_comment` is read as the command reads the option, so
`output_comment="/*,*/"` gives a block comment. A value of the right type is checked as the
command checks it. A bad argument raises an error before any template runs:

| Condition                        | Exception        | Message                                                       |
|----------------------------------|------------------|---------------------------------------------------------------|
| a name that is not a field       | `TypeError`      | `unknown setting 'NAME'`                                      |
| a setting marked `no`            | `TypeError`      | `setting 'NAME' is not supported by expand()`                 |
| a value of another type          | `TypeError`      | `NAME takes EXPECTED, not TYPE`                               |
| a list entry of another type     | `TypeError`      | `NAME: entry VALUE is not a KIND`                             |
| a mapping key of another type    | `TypeError`      | `parameter_values: key KEY is not a str`                      |
| a mapping key that holds `=`     | `TypeError`      | `parameter_values: key KEY contains '='. HINT`                |
| a `path` of another type         | `TypeError`      | `path takes a str or os.PathLike, not TYPE`                   |
| a `name` of another type         | `TypeError`      | `name takes a str, not TYPE`                                  |
| an illegal module name in `name` | `GenesisPyError` | `name: VALUE is not a legal module name`                      |
| a comment tuple, one half empty  | `GenesisPyError` | `output_comment VALUE: both OPEN and CLOSE must be non-empty` |
| a bad widen form                 | `GenesisPyError` | `verilog_default_widen_form: VALUE is not one of CHOICES`     |
| a bad `unq_style`                | `GenesisPyError` | `Invalid unq_style VALUE; expected 'numeric' or 'param'`      |
| an empty `raw_dir`               | `GenesisPyError` | `raw_dir: empty path`                                         |
| a blank `py_import` entry        | `GenesisPyError` | `py_import: entry VALUE is empty`                             |
| a bad comment `str`              | `GenesisPyError` | the command's message, with NAME for the option               |
| a bad kind or extension string   | `GenesisPyError` | the command's message, which names the option                 |

In the messages, NAME is the setting, EXPECTED the type it takes with its article (`a bool`,
`a list`), TYPE the type of the given value with its article (`an int`), and VALUE and KEY the
`repr()` of the value or key. KIND is `str`, `str or os.PathLike` or `str or an ExtensionSpec`.
HINT is `Give the value in the mapping, not in the key`. CHOICES is `'concat', 'cast'`, the
values `--verilog-default-widen-form` accepts. A bad kind or extension string gets the
command's message unchanged, which names `--strict-unused`, `--ignore-unused` or `--extension`.

### 16.4 Parameters

`parameter` takes a list of `NAME=VALUE` or `PATH.NAME=VALUE` strings, coerced as `-p` coerces
them. `parameter_values` takes a mapping from `NAME` or `PATH.NAME` to a native Python value.
Lists and dicts pass through uncoerced, and genesispy works on a copy of each value. A call may
use both. A name in both raises `ParameterError` (a `GenesisPyError` subclass) with the
duplicate-override message.

```python
import genesispy

text = genesispy.expand(
    "blk.vpy",
    parameter=["WIDTH=16"],
    parameter_values={"TAPS": [3, 4, 5]},
    param_footer=False,
)
print(text, end="")
```

```text
// Genesis-Py generated module: blk
// Source class: blk
module blk (input [15:0] d);
// taps: [3, 4, 5]
endmodule
```

`expand()` accepts a parameter name without an instance path (`WIDTH` rather than `blk.WIDTH`),
because its `params_global` defaults to true. The command needs `--params-global` for such a
`-p`. Pass `params_global=False` to get the command's rule.

### 16.5 Renaming the top

`name` emits the top under another name, as `--top-name` does for the command. The module name,
the output file names and the top's instance name all become `name`. A JSON or `.cfg` path
therefore starts at the emitted name. A JSON file whose root `InstanceName` is `blk` raises
`ConfigError` when the top is emitted as `blk_a`. A `.cfg` or `parameter` entry addressed to
`blk.WIDTH` is not applied then, and genesispy reports it as an unused override.

```text
configure("blk_a.WIDTH", 12)
```

The line above, saved as `blk_a.cfg`, applies to the call below. The same line written for `blk`
leaves the width at 8 and prints `warning: override blk.WIDTH was never used (configure())` on
stderr.

```python
import genesispy

text = genesispy.expand("blk.vpy", name="blk_a", cfg=["blk_a.cfg"], param_footer=False)
print(text, end="")
```

```text
// Genesis-Py generated module: blk_a
// Source class: blk_a
module blk_a (input [11:0] d);
// taps: [1, 2]
endmodule
```

### 16.6 Template files

`expand()` accepts a top file with an extension genesispy does not know, such as `.rdlpy`. It
treats the file as a template whose output is not listed in any file list. A child template with
the top's own extension is found the same way, so `kid.rdlpy` under a `.rdlpy` top needs no
`extensions` entry. A child template with any other unknown extension needs an `extensions` entry,
for example `extensions=[".xyzpy=.v"]`.

A template file whose stem is not a Python identifier, such as `my-blk.vpy`, defines the module
named after its sanitised stem, `my_blk`. `expand("my-blk.vpy")` returns the text of module
`my_blk`.

### 16.7 The raw directory

The generated Python goes to a temporary directory that `expand()` removes before it returns. Set
`raw_dir="PATH"` to keep the files in `PATH`, for example to read the generated code of a
template that fails. An empty `raw_dir` raises `GenesisPyError`.

### 16.8 Errors and warnings

A rejected template or configuration raises `genesispy.reporting.GenesisPyError` or a subclass,
with the message the command prints. `expand()` prints no error message. Warnings go to
`sys.stderr`. Their tag is colored only when `sys.stderr` is a terminal, `NO_COLOR` is not set and
colorama is installed. genesispy never replaces `sys.stdout` or `sys.stderr`.

- A Python syntax error in a template line raises `ParseError`. Its message ends with
  ` (at FILE:LINE)`, the template file and line.
- An exception raised by template code keeps its type. It carries the traceback in template file
  and line terms as a note, in `exc.__notes__`.
- `UnusedError` is raised when an unused item has a kind in `strict_unused`. It carries one note
  per strict item, and `exc.items` holds every report in order as `(level, message)` pairs, with
  level `"error"` or `"warning"`. Section 6.5 describes the kinds.

This `boom.vpy` reads a missing key:

```verilog
//; d = {}
//; x = d["k"]
module `mname`;
endmodule
```

```python
import genesispy

try:
    genesispy.expand("boom.vpy")
except KeyError as exc:
    print(type(exc).__name__, exc)
    print("boom.vpy" in exc.__notes__[0])
```

```text
KeyError 'k'
True
```

### 16.9 Process state

One call runs at a time per process. A second call while one runs, from any thread, raises
`GenesisPyError`. A call made while a `genesispy` or `gvpy` command runs in the same process also
raises `GenesisPyError`. This covers code that the command runs, such as a template, a `.cfg` file
or a `--defaults` file. The refusal lasts until the outermost command run ends.

Each call resets genesispy's process-wide state at its start and end, and restores `sys.path`.
Python writes no bytecode files (`__pycache__`) during a call. A relative `py_path` entry is
resolved against the working directory at the start of the call. A relative entry in `sys.path`
at the end of the call, including `''` and `'.'`, is resolved against the working directory at
that point. This holds whether template code added the entry or the caller already held it, as a
program started with `python -c` or an interactive session holds `''`. Other process state that
template code changes stays changed after the call, such as the working directory after
`os.chdir()` and the entries of `os.environ`.

After the call, genesispy removes from `sys.modules` the helper modules that the call imported from
its own directories. The call's own directories are each `py_path` entry that was not in `sys.path`
in the same spelling before the call, the raw directory, each absolute directory that template code
added to `sys.path`, and each relative entry of `sys.path` at the end of the call. A module is
removed when its top-level module or package lies directly in one of those directories, as
`DIR/NAME.py` or `DIR/NAME/`. Directories match exactly, after symbolic links are resolved. A
submodule follows its top-level package. A module found in a subdirectory of an own directory stays.
A package stays whole when any of its new modules is an extension module, because Python cannot load
an extension module twice. A module the caller had imported before the call always stays, and so
does every module of genesispy itself, wherever it was found. An edit to a removed helper takes
effect in the next call.

An earlier command run in the same process, through `cli.main()`, counts as the caller. Its
`--py-path` entries stay in `sys.path` and its helper modules stay in `sys.modules`. A later
`expand()` reuses them.

### 16.10 Offering the command's options

A program that wraps `expand()` can offer the parameter and search-path options of `genesispy`
without redefining them. `genesispy.add_parameter_arguments(parser, *, paths=None)` adds these
options to an `argparse` parser or group:

```text
-p/--parameter, -j/--json-cfg, --cfg/--py-cfg, --defaults, --defaults-entry, --strict-unused,
--ignore-unused, --cfg-path, --src-path, --inc-path, --py-path, --py-import
```

The spellings, `dest` names and help text are the command's, except that the command shows `-p`
as `PATH.NAME=VALUE` and adds to its help that a bare `NAME=VALUE` needs `--params-global`. The
options carry no default, so one
that the user does not give is `None` in the parsed namespace. `--params-global`, `--extension`
and the deprecated spellings are not added. When `paths` is a group, the four `*_path` options
and `--py-import` go there instead of to `parser`.

`genesispy.parameter_kwargs(options)` returns a dict of the options the user gave, keyed by
setting name. `expand(path, **kwargs)` takes it as it is.

```python
import argparse
import genesispy

parser = argparse.ArgumentParser(prog="mytool")
parser.add_argument("template")
genesispy.add_parameter_arguments(parser)
options = parser.parse_args(["blk.vpy", "-p", "WIDTH=6", "--strict-unused", "all"])
kwargs = genesispy.parameter_kwargs(options)
print(kwargs)
print(genesispy.expand(options.template, **kwargs, param_footer=False), end="")
```

```text
{'parameter': ['WIDTH=6'], 'strict_unused': ['all']}
// Genesis-Py generated module: blk
// Source class: blk
module blk (input [5:0] d);
// taps: [1, 2]
endmodule
```

Given the command's own `RunConfig` from `genesispy.cli.parse_args()`, `parameter_kwargs` returns
every list option, with the `RunConfig` defaults and normalised values. `strict_unused` and
`ignore_unused` are then `frozenset`s.

### 16.11 Limits

Section 16.9 gives the limits that follow from process state. The others:

- `expand()` returns the text of the top module only. It drops the outputs of child modules and
  the side files. Use the command when you need them.
- A caller that keeps a reference to a helper module removed after a call holds a stale object.
  The next call imports a new copy.
- A call of `cli.main()` from template code during a run shares the caches of the running
  elaboration, so the two runs see each other's modules and output text. This use is not
  supported.
- A module that template code imports with a plain `import` from the raw directory goes through
  Python's own importer and its `__pycache__`. Python checks that bytecode file against the
  source size and its modification time in whole seconds, so it can hide an edit of the same size
  made within the same second.
- A child template with an unknown extension other than the top's needs an `extensions` entry.
- A child template whose stem is not a Python identifier is found only when it is given as an
  input, with the command's `--input`. A child found on the source path is looked up under its
  module name, `my_blk.vpy` for `my-blk.vpy`. `expand()` takes one input file, so it never finds
  such a child.

## Appendix A: j2 syntax

`j2` is genesispy's Jinja2-like template flavour, selected per run with `--j2` on `genesispy` and
`gvpy`: it uses the delimiters of the Jinja2 library (`{% %}`, `{{ }}`, `{# #}`) around full
Python. Templates written for the Jinja2 library do not parse here as-is, and the companion CLI
`genesispy-jinja2j2` (below) ports them.

The deltas vs stock Jinja2:

- Block openers need a trailing `:` -- `{% for x in xs: %}`, not `{% for x in xs %}` (Python syntax).
- Continuations are `{% else: %}` / `{% elif cond: %}`, not `{% else %}` / `{% elif cond %}`.
- No `set` / `macro` / `block` / `extends` / `include` keywords; use Python (`{% x = 1 %}`, `def`, `import`, etc.).
- No filter pipe (`{{ x | upper }}` is bitwise-or in Python); use function calls (`{{ str.upper(x) }}`) or methods (`{{ x.upper() }}`).
- No tests (`is defined`, `is none`); use Python (`x is None`).

| genesis (default)             | j2 (`--j2`)                    |
|-------------------------------|--------------------------------|
| `//; <python stmt>` line      | `{% <python stmt> %}` line     |
| `` `<python expr>` `` inline  | `{{ <python expr> }}` inline   |
| (no comment form)             | `{# ... #}` (stripped)         |

A `{% %}` directive must be the only non-whitespace content on its line: text before it or after
it on the same line is a `ParseError` ("must start the line" / "must end the line"). `{{ }}`
expressions sit anywhere in Verilog text.

**Block close**: j2 mode accepts the bare keywords `{% endfor %}`,
`{% endif %}`, and `{% endwhile %}` (matching the upstream Jinja2
spelling -- recommended). The genesis-style sentinel-comment form
`{% # endfor %}` etc. is also accepted for symmetry with `//; # endfor`
in genesis mode. Both forms pop the parser-side block stack; an
unmatched close in either spelling raises
`ParseError("without matching opener")`. Indent rules and block-opener
detection (trailing `:`) are identical to genesis mode. A close ignores
its own indent and ends the innermost open block of its kind, together with
any block still open inside it. With no open block of its kind it ends
the innermost open block, and with no open block at all it is an error. A
comment such as `{% # endtry %}`,
`{% # end try %}` or `{% # end if %}` closes the innermost open block of
that kind (`try`, `with`, `def`, `class`, `if`, `for`, `while`) and is a
plain comment when none is open. Any other comment closes no block.

A statement at indent k ends every open block at indent k or deeper, as
in the generated Python. A close left over after it ends the next open
block outside, and with no block open it is an error. Three forms meet
this: `{% x = 1 %}` at the indent of the `for` it sits in, an
`{% else: %}` at the indent of the `for` around its `if` (Python reads a
for-else, so the following `{% endif %}` closes the loop), and a second
`{% endfor %}` after one that closed a `with` or `try` block together with
its loop.

The bare keywords `endfor` / `endif` / `endwhile` are reserved in
j2-mode `{% %}` directives: a directive whose body strips to exactly
one of these names is always treated as a block close, not as a Python
expression that evaluates a same-named local. Use a different name
(e.g. `endfor_x = ...`) if you need to bind a variable that shadows
them.

The whitespace modifiers `{%-`, `-%}`, `{{-`, `-}}` are accepted as a
syntactic no-op (same output as the unmodified delimiters; no
whitespace-stripping behavior). All three delimiter forms
(`{% %}`, `{{ }}`, `{# #}`) may span multiple physical lines, and a traceback names the line of
the failing code. Selecting the
engine is per run -- engines do not mix within a file.

A Python `#` comment inside `{% %}` or `{{ }}` may hold quotes and brackets. It ends at the end
of its physical line or at the close delimiter, whichever comes first, so `{% W = 4  # don't
change (bits %}` is one directive. A `#` inside a string literal, as in `{{ "a#b" }}`, starts no
comment.

Example (genesis vs j2):

```verilog
//; W = 4
//; for i in range(W):
wire r`i`;
//; # endfor
```

```verilog
{% W = 4 %}
{% for i in range(W): %}
wire r{{ i }};
{% endfor %}
```

Both produce identical Verilog.

### Brace collisions with Verilog source

Any `{{` in plain text opens a j2 expression and consumes through the
matching `}}` -- including `{{` that the user intends as adjacent
literal braces (genesis-flavour `.vpy` is unaffected). Common Verilog
collisions:

1. **Replication concat `{{N{value}}`** opens with `{{`, which the parser would consume as an expression. Escape with a leading backslash: `\{{N{value}}` emits a literal `{{`. Implemented at `template/parser.py` (`\{{` consumes 3 chars, emits `{{`). The same escape covers any other adjacent-brace form (e.g. concat-of-concat `\{{a, b}}` -> `{{a, b}}`).
2. **Single literal `{` immediately before an inline expression** -- e.g. translating genesis `` {`i`{1'b0}} `` to j2 yields the ambiguous `{{{ i }}{1'b0}}`. There is no escape for a bare single `{`. Two workarounds:

   ```text
   {{ "{" }}{{ i }}{1'b0}}      # byte-identical output: {3{1'b0}}
   { {{ i }} {1'b0}}            # extra spaces in output: { 3 {1'b0}}
   ```

   The first emits the literal `{` via a tiny string expression and is
   byte-identical to the genesis-flavour output; the second relies on
   Verilog's whitespace insensitivity but inserts visible spaces.

A trailing `}}` in plain text needs no escape -- only `{{` opens an
expression.

All four Genesis2-derived demos carry a j2 twin source tree under
`demos/<demo>/genesis_src.j2/` (`regfile`, `iterative_wallace_tree`,
`many_iterative_wallace_trees`, `random_logic`); the gvpy demo carries
the single file `demos/gvpy/example.j2.vpy`. Both are elaborated via
`make gen-j2`. Outputs land in a parallel `genesis_synth.j2/` directory
so the default `make gen` flow is untouched. `generation_examples`,
`include_examples`, `pyinclude_examples` and `dsp` have no j2 twin. See `demos/README.md`
("j2 twin sources") for the full source/output mapping.

### Porting stock Jinja2 templates

Templates written for the canonical Jinja2 library do not parse under
`--j2` as-is (filter pipes, `is`-tests, missing trailing `:`, etc.).
The companion CLI `genesispy-jinja2j2` mechanically rewrites the
mappable cases:

```sh
# Strict (default): error on the first unmappable construct
genesispy-jinja2j2 stock.j2 -o ported.vpy
genesispy --j2 -i ported.vpy -t ported

# Best-effort: emit `{# TODO(genesispy-jinja2j2): ... #}` placeholders
# for unmappable constructs and warn
genesispy-jinja2j2 --best-effort stock.j2 -o ported.vpy
```

Conversions: block openers gain a trailing `:`, filters become Python
(`x | upper` -> `(x).upper()`, `xs | join(',')` -> `','.join(...)`,
etc.), `is`-tests become Python predicates (`x is defined` ->
`(x) is not None`), `{% set N = E %}` becomes `{% N = E %}`, and
`{% include "f" %}` becomes `{% include("f") %}`. Macros, blocks,
`extends`, `import`, `raw`, the `loop.*` helpers, and custom filters are
unmappable; in best-effort mode a `raw` body is copied verbatim and a
`{% if %}` with no condition or an expression Jinja2 itself cannot parse
becomes a TODO. The tool requires the optional `jinja2` dependency
(`pip install 'genesispy[import-j2]'`).
