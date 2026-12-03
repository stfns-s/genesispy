# genesispy -- code structure

How the genesispy package fits together: the layering, the pipeline from
`.vpy` template to Verilog on disk, the dedup model, and the main control
flags. Self-contained; signatures and attribute names live in
`interfaces.md` next door. This file does not pin specific signatures --
it points at `interfaces.md` so the two cannot disagree.

## 1. Purpose and scope

genesispy is a Python port of [Genesis2](https://github.com/StanfordVLSI/Genesis2). It parses templated
Verilog (`.vpy` / `.svpy`) into Python module files, imports those generated modules, executes them against an
elaboration runtime, and emits Verilog into `genesis_synth/` and `genesis_verif/`. Parameter values come from
JSON, trusted-input `.cfg` files, and explicit `unique_inst(...)` overrides; identical parameterisations are
deduplicated so the same module body is emitted once.

Covers: package layering, the orchestrator's order of operations, the
lifecycle of a single `.vpy` file, the dedup cache, and the top-level
flags. Does **not** cover the user-facing template language
(`user-guide.md`), run instructions (`README.md`), or the module-boundary
interfaces (`interfaces.md`).

## 2. Layered view

Three layers with a one-way dependency: frontend imports engine, engine
never imports frontend.

### CLI / orchestration

- `cli.py` -- argparse, listfile expansion, entry point.
- `gvpy_cli.py` -- alternate flat-preprocessor CLI (see section 9).
- `api.py` -- `expand()`: parses and elaborates one template in-process through
  `Manager.parse_files` and `Manager.elaborate`, and returns the top module's text (user guide
  section 16).
- `manager.py` -- `Manager` class; owns the run, resolves paths, drives the parse -> elaborate -> flush
  sequence.

**Frontend (`.vpy` -> Python) -- `template/` package**

- `template/parser.py` -- `.vpy` state machine: `//;` Python lines, backtick interpolation, indent inference,
  plain-Verilog passthrough via `emit(...)`.
- `template/emitter.py` -- wraps the parsed body in a generated Python module (`class X(UniqueModule,
  UserMixin): def execute(self): ...`), binds the Genesis2 bare-name aliases (`parameter`, `instantiate`,
  `emit`, `unique_inst`, `generate*`, ...) as locals, writes the result into `raw_dir`, registers a line map
  for traceback remapping.
- `template/runtime.py` -- re-exports `UniqueModule` and `UserMixin` so generated files import from a single
  path; defines `StrCallable` (so `` `mname` `` and `` `mname()` `` both work) and the line-map registry used
  by `remap_traceback`.
- `template/aliases.py` -- the single source of truth for the Genesis2 bare-name alias table
  (`SIMPLE_ALIASES`, `EXPECTED_ALIAS_KEYS`, `alias_dict`, `alias_prelude_source`), consumed by both the
  emitter prelude and `user_config._include`; `MODULE_GLOBALS_SOURCE` holds the generated module's global
  imports (`verilog`).

### Elaboration engine

- `unique_module.py` -- `UniqueModule` class: parameter resolution (`define_param`, `parameter`,
  `override_param`, `force_param`), hierarchy (`unique_inst`, `unique_inst_param`, `clone_inst`,
  `ununique_inst`, `synonym`, `generate*`, `generate_w_name`), Verilog emission (`emit`, `instantiate`,
  `execute`).
- `user_lib.py` -- `UserMixin` facade for user-visible helpers.
- `user_config.py` -- `include()` + `context(manager, top)` runtime context. `include()` parses a
  snippet once per run and content and keeps the code object in `_INCLUDE_CODE`, keyed by the
  absolute path and a SHA-256 of the file bytes. `cache.clear_all()` clears it.
- `cache.py` -- process-wide singletons (section 5).
- `hashing.py` -- canonical-JSON SHA-256 parameter signatures.
- `config_handler.py` -- JSON/`.cfg` parameter store.
- `json_io.py` -- concrete loader/writer behind `ConfigHandler`.
- `extensions.py` -- `DEFAULT_EXTENSION_MAP` and `build_extension_map` (the `--extension` / `-sv` merge).
- `_scalars.py` -- scalar coercion: the permissive rule for `-p` values, the lossless rule for `xml2json`.
- `output_writer.py` -- flush cache to disk, write `.vlist` / `.depend` / `genesispy_clean.sh`.
- `reporting.py` -- exception hierarchy and `error()` / `warning()` reporters.
- `run_config.py` -- `RunConfig`, the settings of one run and the one copy of their defaults,
  filled by argparse in the command and by keyword arguments in the API.

**Template library (`lib/`)** -- imported by generated modules, never by the engine.

- `lib/verilog.py` -- Verilog text from Python values (`lit`, `sext`, `decl`, `port_map`, ...), bound in
  templates as the bare name `verilog`.

**Standalone tools (`tools/`)** -- none are used by the elaboration core; each backs a `bin/` entry point.

- `tools/xml_json.py` + `tools/xml2json.py` + `tools/json2xml.py` -- XML/JSON config conversion, invoked by
  `bin/genesispy-xml2json` / `bin/genesispy-json2xml`.
- `tools/vp2vpy.py` + `tools/vp2vpy_map.py` + `tools/vp2vpy_helper.pl` -- the `.vp`/`.vph` -> `.vpy`
  translator behind `bin/genesispy-vp2vpy` (the helper is a Perl/PPI subprocess).
- `tools/jinja2j2.py` -- stock-Jinja2 -> j2 template porter behind `genesispy-jinja2j2`; needs the optional
  `jinja2` dependency.

The `template/` directory is a separate package because its job is the
input-syntax frontend: a different input language (Jinja, native Python,
a different HDL target) would replace `template/parser.py` and adjust the
emitter without touching the engine.

## 3. End-to-end pipeline

```text
  Templates                1. Command line                 Parameters
  .vpy  .svpy              cli.parse_args, input lists     --cfg  --json-cfg  --defaults  -p
      |                          |                                     |
      +------------+-------------+                                     v
                   |                                   +-------------------------------+
                   v                                   | ConfigHandler                 |
  +-----------------------------------+                | priority, low to high:        |
  | 2. Parse                          |                | --defaults, .cfg, JSON,       |
  | template.parser, template.emitter |                | command line                  |
  | one Python class per template     |                +-------------------------------+
  +-----------------------------------+                                |
                   |                                                   |
                   v                                                   |
          Generated Python                                             |
          raw_dir/<stem>.py                                            |
                   |                                                   |
                   | import                                parameter() |
                   v                                                   |
  +-----------------------------------+                                |
  | 3. Elaborate                      |<-------------------------------+
  | Manager.elaborate                 |
  | top.execute()                     |   per instance      +--------------------------+
  |                                   |-------------------->| unique_inst / generate   |
  |                                   |  keywords override  | child.execute()          |
  |                                   |<- - - - - - - - - - |                          |
  +-----------------------------------+      recursion      +--------------------------+
                   |          ^
  _flush_outfile() |          : hit: reuse module
 write_side_file() v          :
  +-----------------------------------------------+
  | Caches (cache.py)                             |
  | MODULE_CACHE            dedup, two keys       |
  | MODULE_NAME_NUM_DERIVS  _unqN suffix counter  |
  | OUTFILE_CONTENT_CACHE   file name -> text     |
  | SIDE_FILES              side file names       |
  +-----------------------------------------------+
                   |
                   v
  +-----------------------------------------------+
  | 4. Flush                                      |
  | Manager.flush_outputs, output_writer          |
  | writes a file only when it differs            |
  +-----------------------------------------------+
         |                   |                   |
         v                   v                   v
  Verilog, side files Resolved              Lists
  genesis_synth/      parameters            .vlist  .depend
  genesis_verif/      --json-out            genesispy_clean.sh
```

Stage by stage:

**Argument parsing & listfile expansion.** `cli.parse_args` builds the GNU flag set; `cli._expand_listfiles`
recursively expands `--input-list FILE` files containing `--input` / `--input-list` / `--src-path` /
`--inc-path` directives (bare paths default to `--input` and are kept as written; a directive argument
is resolved against the listfile's directory and dropped with a warning when it does not exist).

**Manager construction.** `Manager.__init__` resolves `raw_dir` (`./genesis_raw` by default; relocated under a
`/tmp/genesispy_*` scratch with `--use-tmp`), applies user `--py-path` / `--py-import`, builds
`extension_map` from `extensions.build_extension_map` (defaults `.vpy=.v`, `.svpy=.sv`; extended by
`--extension`, and by `-sv`/`--system-verilog` as shorthand for `.vpy=.sv`), and prepares the yet-unbuilt
`cfg_handler`. There is no single run-wide output suffix: `Manager._output_suffix_for(path)` looks the
suffix up per input, and the emitter stamps the result on each generated class as `_OUTPUT_SUFFIX`.

**Parse phase.** `Manager.parse_files` iterates the input list and calls `emitter.write_module(path, raw_dir)`
for each; the emitter parses the `.vpy`, wraps it in a class deriving from `UniqueModule` + `UserMixin`,
writes `<raw_dir>/<stem>.py`, and registers a generated-line -> `.vpy`-line map. Skipped under
`--gen-only` (which calls `Manager._discover_generated_modules` instead, expecting `.py` files already
present in `raw_dir`). Terminal under `--parse-only`.

**Elaboration phase.** `Manager.gen_verilog` calls `Manager.elaborate` and then
`Manager.flush_outputs`. `Manager.elaborate` builds the `cfg_handler` (reads any `--json-cfg` /
`--cfg` / `--parameter` overrides), imports the generated `.py` for the top module via
`Manager.load_top_module`, instantiates it (`top = TopModule(manager)`), enters
`user_config.context(manager, top)`, and calls `top.execute()`. It then checks for unused
configuration items and writes no file. Recursion happens inside `execute()`: each `unique_inst` /
`instantiate` / `generate*` call resolves another generated class (`Manager.resolve_module_class`
loads on demand), constructs a child `UniqueModule`, and runs its `execute()`. `genesispy.expand`
stops after `Manager.elaborate` and reads the top's text from memory.

**Emission & caching.** Each `UniqueModule` instance has a private `_outfile_handle` populated by `emit(...)`
calls. After the body finishes, the footer in `template/emitter.py` calls `UniqueModule.emit_param_footer()`
(a no-op under `--no-param-footer`) and then `UniqueModule._flush_outfile()`, which copies the buffer into
`cache.OUTFILE_CONTENT_CACHE[<unique_module_name><output_suffix>]` and mirrors it under every registered
synonym name (from `synonym`; a clone keeps the source's unique module name and needs no mirror).

**Flush phase.** `Manager.flush_outputs` calls into `output_writer`: `flush_to_disk` walks
`OUTFILE_CONTENT_CACHE`, splits each file into `genesis_synth/` or `genesis_verif/` according to
`cache.OUTFILE_TAGS` (populated by Manager before flush from a path-based DFS over the elaborated instance
tree; untagged files default to `verif`, filterable with `--out-type synth|verif|both`), and writes only
when content differs from disk. Then
`write_file_lists` emits `.vlist` and `.depend`, `write_clean_script` emits `genesispy_clean.sh`, optional
`write_product_lists` and `write_pathfile` handle `--product` and `--path`. With `--stdout` the cache is
concatenated to stdout instead and the list/clean-script writers are skipped. Resolved configuration is
optionally dumped via `cfg_handler.write_json` when `--json-out` is set.

**Clean.** `Manager.clean` (driven by `--clean`) calls `output_writer.clean_outputs` and removes `raw_dir`. It
runs as a short-circuit before parsing -- `--clean` exits before any `.vpy` is touched.

## 4. Frontend in detail (`template/`)

The frontend is the only place that knows the `.vpy` input syntax. Four files:

- **`parser.py`** translates one `.vpy` source to a column-zero Python string: `//;` lines become bare Python
  at indent `(leading_spaces // 4)`; plain Verilog lines become `self.emit(...)` calls whose indent
  follows the controlling `//;` block. Backtick expressions become f-string fields evaluated in
  `execute()`'s namespace. Block ends are explicit sentinels (`# endfor`, `# endif`, `# endwhile`),
  and the parser has no other way to detect block end.

  `parse_vpy(syntax=...)` selects one of two directive flavours over the same downstream machinery. The
  default `"genesis"` is the syntax above. `"j2"` (`_parse_vpy_j2`, selected by `--j2` on both `genesispy`
  and `gvpy`) swaps the delimiters for `{% stmt %}`, `{{ expr }}` and `{# comment #}`, and additionally
  accepts the bare `{% endfor %}` block-close spelling; the embedded language is still full Python, and
  indent inference, line mapping and `emit(...)` generation are shared. `parse_vpy(comment=...)`
  independently sets the genesis-flavour directive sentinel (`--source-comment`), so a non-Verilog target
  language can use `#;` in place of `//;`.
- **`emitter.py`** wraps that body in a complete Python file: `_header()` declares the class, calls
  `super().execute()`, and pastes `template/aliases.alias_prelude_source()`, which binds the bare-name
  aliases as locals so user code can write `parameter(...)` instead of `self.parameter(...)`. The `_FOOTER` block appends the shared `CLASS_BODY_TAIL` (the
  `emit_param_footer()` call) and then flushes the per-instance buffer into `cache.OUTFILE_CONTENT_CACHE` and
  mirrors synonyms, marking the output final. `gvpy_cli._build_class_from_vpy` is a second class factory;
  it appends the same `_FOOTER` so the two cannot drift.
- **`runtime.py`** is the import target for generated files. It re-exports `UniqueModule` and `UserMixin` (so
  generated files have a single import path), defines `StrCallable` (a `str` subclass whose `__call__` returns
  self, so `` `mname` `` and `` `mname()` `` both produce the same name), and owns the `LINE_MAP` registry
  plus `build_line_map` / `remap_traceback` which rewrite `File "<gen>.py", line N` frames back to the `.vpy`
  source for user-visible errors.
- **`aliases.py`** holds the bare-name alias table in one place. `SIMPLE_ALIASES` maps each bare name to the
  `UniqueModule` method it forwards to; `EXPECTED_ALIAS_KEYS` is the full set including the short names,
  `include`, `pyinclude` and `pinclude`. `alias_prelude_source()` renders the emitter's local-binding
  prelude and `alias_dict(mod, ns)` builds the equivalent namespace for `user_config._include`, so the two
  paths cannot drift apart. The `pyinclude`/`pinclude` bindings carry the namespace the included Python
  populates -- `globals()` in the rendered prelude, the `ns` argument in `alias_dict`.

A generated `.py` file is therefore a thin shell: imports, the class header with the alias prelude,
and the rewritten body. All real work happens in `unique_module.py` / `user_lib.py` / `cache.py` /
`config_handler.py`, reached transitively via `self.<method>` calls.

## 5. Dedup model

`cache.py` exposes ten module-level singletons, reset by `cache.clear_all()` (the test fixture,
`cli.main` and `gvpy_cli.main` call it before a run, `cli.main` only when no run is active
(`cache.RUN_ACTIVE` false), and `genesispy.expand` calls it at the start and end of each call):

- `MODULE_CACHE: Dict[str, UniqueModule]` -- `unique_name` -> elaborated instance.
- `MODULE_NAME_NUM_DERIVS: Dict[str, int]` -- base name -> next derivative index (drives `Foo_unq1`,
  `Foo_unq2`, ...; the first call returns 1); advanced via `cache.next_derivation`.
- `OUTFILE_CONTENT_CACHE: Dict[str, str]` -- emitted filename (`<unique_module_name><suffix>`) -> Verilog
  text. Flushed by `output_writer.flush_to_disk`.
- `UNUNIQUE_REGISTRY: Dict[str, Dict]` -- base name -> ununique_inst call record; deduplication for
  `ununique_inst` / `generate_base`.
- `SIDE_FILES: Dict[str, Dict]` -- side file name -> writer instance path and `listed` flag, set by
  `UniqueModule.write_side_file`. The text is in `OUTFILE_CONTENT_CACHE` under the same name.
- `OUTFILE_TAGS: Dict[str, str]` -- filename -> `'synth' | 'verif' | 'synth_and_verif'`; built by
  Manager before flush from a path-based DFS over the elaborated instance tree.
- `OUTFILE_ORDER: List[str]` -- output filenames in DFS first-seen walk order; used by output_writer
  to emit product lists in a consistent order matching Perl Manager.pm:1330-1395.
- `INCLUDED_FILES: List[str]` -- resolved paths of `include()`'d template files; consumed by
  `output_writer.write_file_lists` as the `.depend` prerequisite list.
- `OUTFILE_UNLISTED: Set[str]` and `OUTFILE_COMMENT: Dict[str, Any]` -- file names kept out of the file
  lists, and file name -> comment style where it differs from `--output-comment`. Both are derived
  by `Manager._populate_outfile_tags` (below), not set by templates.

`MODULE_CACHE`, `OUTFILE_CONTENT_CACHE`, `UNUNIQUE_REGISTRY` and `SIDE_FILES` are journaled
dicts: `cache.journaled()` records their `__setitem__` and `__delitem__` calls, and a discarded
duplicate rolls all four back. A `generate_w_name` entry or a side file written by a discarded
child therefore disappears with it.

The `unique_inst` keys come from `hashing.dedup_signature(module_name, params)` -- canonical-JSON
SHA-256 hex digest, stable across Python runs (see
[genesis2-incompatibilities.md](./genesis2-incompatibilities.md) section 1 for why this is not
bit-equal to Perl `Digest::SHA` over `Data::Dumper`). A `UniqueModule` value enters as its instance
path and unique module name, an `IntEnum` or `StrEnum` member as its value, and any other `Enum`
member, `Fraction`, `Decimal`, `bytes`, `frozenset` or `range` as a tagged content form. Any
other object in the keywords makes it return None, and the call then takes no hit and stores
nothing. Such an object only in the resolved parameters (a body default) leaves the pre-key: the
call takes no post-key hit and is stored under the pre-key alone.
`unique_inst_param` keys and names with `hashing.sha256_param_signature`, the same digest with
any other object entered as its type name and `repr()`.

`unique_inst` runs a two-stage cache:

- **Pre-key** -- `"<base>::<sha256(explicit_overrides)>"`. Hashed before `execute()` runs; on hit, returns
  the cached instance without re-elaborating.
- **Post-key** -- `"<base>::post::<sha256(resolved_params)>"`. Hashed after `execute()` resolves
  every `parameter(...)` call against the override / ConfigHandler / default ladder. Collapses the
  case where two calls converge on the same final param state -- e.g. `unique_inst(Foo)` and
  `unique_inst(Foo, N=8)` when `Foo`'s body itself sets `parameter('N', 8)`. On a post-key hit, the
  freshly elaborated child is discarded and its `MODULE_CACHE` / `OUTFILE_CONTENT_CACHE` writes are
  rolled back via the `cache.journaled()` block wrapping the call (see
  [`interfaces.md`](./interfaces.md) `genesispy.cache`), and the existing module is stored under the
  call's pre-key, so the next equal call hits before elaborating. Genesis2 had no equivalent
  post-elaboration dedup (see [genesis2-incompatibilities.md](./genesis2-incompatibilities.md)
  section 3 for the parity implication).

Both keys also fold a **scoped-subtree signature**: every path-addressed value (`.cfg`
`configure()`, JSON `Parameters`, `--parameter top.A.B.x=2`) rooted at the prospective instance
contributes to the dedup hash. `ConfigHandler.scoped_entries_below` reads them from a merged map
indexed by path prefix, built once and dropped by `ConfigHandler._drop_scoped_map` on any later
write to one of the three stores. Each path and name holds the value the lookup returns: the
command-line value, else the `.cfg` or JSON value of higher stored priority, `.cfg` on a tie.
Two instances of the same parent module at different paths therefore stay distinct when their
descendants have different scoped overrides, even before the descendants run. Implementation:
`unique_module._scoped_subtree_signature`. Perl gets the same separation by skipping its module
cache for an instance that holds an override or lies on the path to one
(`UniqueModule.pm:1214-1226`).

`unique_inst_param` uses a single stage: the cache key is
`"<base>::param::<sha256-of-resolved-params>"` (plus `"::sub::<sha256>"` on scoped-override paths),
so it needs no pre/post split. The resolved name (`Foo_N_8_W_16`) is the emitted module name, not the key.

Variants:

- `unique_inst` -- numeric suffix, two-stage dedup (above).
- `unique_inst_param` -- single-stage; cache key is `"<base>::param::<sha256>"` (not the resolved name).
- `ununique_inst` / `generate_base` -- emits under the bare base name (no `_unqN`), deduped via
  `cache.UNUNIQUE_REGISTRY`: a second call with the same resolved params and scoped-override subtree
  aliases the first instance; different params raise; a different subtree re-elaborates under a temp
  name and compares the generated bodies (identical -> alias, divergent -> raise).
- `clone_inst` / `synonym` -- registers an alias; no new Verilog is emitted. `synonym` mirrors the
  `OUTFILE_CONTENT_CACHE` entry under the new name; a clone shares the source's unique module name, so
  the source's file serves both.

`generate(...)` dispatches to `unique_inst` or `unique_inst_param` based on `ConfigHandler.unq_style`
(`numeric` | `param`, default `numeric`). `--no-module-cache` disables the cache entirely (forces fresh
elaboration every call).

## 6. Configuration sources

Parameter values resolve in priority order:

1. **Explicit `unique_inst(..., NAME=VALUE)` overrides** -- set as `OVERRIDDEN`/`FORCED` on the child before
   its `execute()` runs.
2. **`ConfigHandler` lookup** (JSON / `.cfg` / `--parameter` CLI overrides) -- consulted by `parameter()` only
   when state is not already `OVERRIDDEN`/`FORCED`. This precedence is what stops a generic `Name`-keyed entry
   in a JSON config tree from clobbering an explicit `unique_inst(..., N=2)`.
3. **`--defaults` entry** (`ConfigHandler.module_default`) -- consulted by `parameter()` when the lookup
   above finds nothing: the module's own entry (`bname`), then its source template's (`sname`), stamped at
   `Priority.MODULE_DEFAULT`.
4. **Default supplied to `define_param` or `parameter`** -- used only when no source above provides a value.

`.cfg` files run in a non-sandboxed Python `exec` (full `__builtins__` exposed, mirroring Perl `do FILE`)
with `configure`, `get_configuration`, `exists_configuration`, `remove_configuration`, `include`,
`print_configuration`, `get_top_name`, `get_synthtop_path`, `error` and `warning` bound; trusted-input only. JSON loader uses `_unwrap_array` / `_unwrap_hash` helpers in `config_handler.py`.
Legacy XML configs convert via `genesispy-xml2json`. Full `ConfigHandler` API: see
[`interfaces.md`](./interfaces.md).

## 7. Output products

[User guide](./user-guide.md) section 13 lists the files a run writes. Side files are files from
`UniqueModule.write_side_file` and outputs of templates whose extension `register_extension` or
`--extension` registered. Their text is in `cache.OUTFILE_CONTENT_CACHE` and the side-file records
in `cache.SIDE_FILES`. `Manager._populate_outfile_tags` gives each `write_side_file` file its
instance's tag, so the file lands in the instance's synth or verif directory, and a place before
the instance's own output in `OUTFILE_ORDER`, in call order. An extension output is its instance's
own output. The same walk fills `OUTFILE_UNLISTED` (side files with `listed=False` and outputs of
`:nolist` extensions), which `output_writer` leaves out of every list, and `OUTFILE_COMMENT` (the
comment style of outputs whose extension registered one). `output_writer.flush_to_disk` also
leaves out a side file whose `SIDE_FILES` entry has `listed=False`, whether or not the walk
reached its instance. Names are written as given, with no `.v` appended.

## 8. Control flags

Selected flags (`genesispy --help` is authoritative for the full list, including
`--synth-top`, `--out-dir`, `--synth-dir`, `--verif-dir`, `--cfg`, `--cfg-path`,
`--depend`, `--path`, `--debug`, `--log`):

| Flag                          | Effect                                                                        |
|-------------------------------|-------------------------------------------------------------------------------|
| `--clean`                       | Delete outputs and `raw_dir`; skip parse/elaboration.                                                                           |
|---------------------------------|---------------------------------------------------------------------------------------------------------------------------------|
| `--gen-only`                    | Skip parse; expect `genesis_raw/*.py` already present, then elaborate.                                                          |
| `--no-module-cache`             | Disable `MODULE_CACHE` (every `unique_inst` re-elaborates).                                                                     |
| `--use-tmp` / `--keep-tmp`      | Move `raw_dir` to `/tmp/genesispy_*`; optionally preserve the scratch.                                                          |
| `--gen-raw`                     | Also write emitted Verilog into `raw_dir` for inspection.                                                                       |
| `--stdout`                      | Concatenate the Verilog cache to stdout; skip `.vlist`/`.depend`/clean script.                                                  |
| `--out-type synth\|verif\|both` | Filter outputs by flavour.                                                                                                      |
| `--unq-style numeric\|param`    | Selects `generate(...)` dispatch (numeric suffix vs. param-encoded names).                                                      |
| `--input-list FILE`             | Recursively expand a listfile of `--input` / `--src-path` / `--inc-path`.                                                       |
| `--extension EXT_IN=EXT_OUT`    | Map an input to an output extension (repeatable; default `.vpy=.v`, `.svpy=.sv`); suffixes `:nolist`, `:comment=PREFIX`.        |
| `--system-verilog` / `-sv`      | Shorthand for `--extension .vpy=.sv`. Conflicts with an explicit `--extension .vpy=...`.                                        |
| `--product FILE.ext`            | Write `FILE.ext` / `FILE.synth.ext` / `FILE.verif.ext` (Genesis2 semantics).                                                    |
| `--j2` / `-j2`                  | Parse templates in the j2 directive flavour instead of `//;` + backticks.                                                       |
| `--source-comment PREFIX`       | Line-comment prefix of the source language; sets the `<comment>;` sentinel.                                                     |
| `--output-comment P\|O,C`       | Comment style genesispy emits (module banner, parameter footer, `--stdout` separator).                                          |
| `--no-param-footer`             | Omit the resolved-parameter provenance block that follows each generated module by default.                                     |
| `--param-footer`                | Deprecated; does nothing (the footer is on by default).                                                                         |
| `--vf-out FILE`                 | Single-file product list (auto-appends `.vf`; no `.synth`/`.verif` side-files, unlike `--product`); conflicts with `--product`. |
| `--json-out`                    | Dump resolved configuration tree.                                                                                               |

## 9. `gvpy` CLI

`gvpy_cli.py` is a lightweight flat-preprocessor entry that wraps `template.parser` with a stripped-down
`_GvpyManager` (one or more input files, each emitted in turn to stdout, no `genesis_synth/` /
`genesis_verif/` split, `pp()` formatter helper). It builds module classes in memory instead of
writing `.py` files, but shares
`Manager`'s file search (`manager.find_file` / `manager.resolve_cfg_path`), its `_loaded_classes`
registry contract (a `synonym()` target resolves in a later string-named `generate()`), and its
`synonym_class` refusals. The argparse helpers both command lines use (deprecated aliases, comment-prefix
validators) live in `cli_common.py`. Useful for one-off `.vpy` expansion outside the full elaboration
flow. The flat-parameter flag is `--parameter` / `-p`, matching genesispy; `--defparam` is retained as a
hidden alias indefinitely and emits a one-time deprecation warning.

`gvpy` writes no file list and no `.depend`. [User guide](./user-guide.md) section 10 states which
side files it writes.

## 10. Pointers

- [`interfaces.md`](./interfaces.md) -- module-boundary interfaces: every attribute, method, exception, and
  exec-namespace key the modules expose to each other. The source of truth for signatures.
- [`../README.md`](../README.md) and [`user-guide.md`](./user-guide.md) -- run instructions and end-user
  template guide.
