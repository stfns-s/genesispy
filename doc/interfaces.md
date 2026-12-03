# genesispy -- code interfaces

Canonical interfaces for the package in `genesispy/src/genesispy/`. These
signatures are the critical boundary between modules; coordinate before
changing them.

## genesispy.reporting

```python
# `code` is a stable string identifier on every subclass -- assert on it
# in tests rather than matching prose. `msg` is the constructor argument
# preserved verbatim.
class GenesisPyError(Exception):
    code: str = "genesispy_error"
    msg: str
    # Optional location string (e.g. "file.vpy:42") appended to the
    # formatted message as " (at <location>)".
    location: Optional[str]
    def __init__(self, msg: str = "", location: Optional[str] = None) -> None: ...
class ParseError(GenesisPyError):       code = "parse_error"
class ConfigError(GenesisPyError):      code = "config_error"
class ParameterError(GenesisPyError):   code = "parameter_error"
class ElaborationError(GenesisPyError): code = "elaboration_error"
# Raised by Manager.gen_verilog when a --strict-unused kind has unused
# items and prints nothing. It carries one note (`__notes__`) per strict
# item, and `items`, every reported (level, msg) in report order with level
# "error" (strict kind) or "warning". Manager.execute replays `items` in
# order, with no summary line, and returns 3. The class default of `items` is
# an empty tuple, and Manager.gen_verilog sets a list on each instance it raises.
class UnusedError(GenesisPyError):
    code = "unused"
    items: Sequence[tuple[str, str]] = ()

# Severity helpers. Each write colors its tag (red `error:`, yellow
# `warning:`, cyan `info:`, then a reset) only when the current
# sys.stderr.isatty() is true, NO_COLOR is not in the environment and
# colorama can be imported. A stream with no isatty, or a closed one,
# counts as not a terminal. No genesispy module replaces sys.stdout or
# sys.stderr. Each helper tees an uncolored copy to the `--log` sink set
# via `set_log_file`.
# `cls=` lets the call site preserve subclass discrimination at the
# raise. The default is GenesisPyError. fatal=True raises cls(msg) and writes
# nothing, neither to stderr nor to the log. fatal=False prints and logs,
# then returns. The top level that catches the raised error (cli.main,
# Manager.execute, gvpy_cli.main) prints it once with fatal=False.
def error(msg: str, *, fatal: bool = True, cls: type = GenesisPyError) -> None: ...
def warning(msg: str) -> None: ...
def info(msg: str) -> None: ...
# Set `path` as the `--log` sink. Later info/warning/error calls tee
# their output to it. Removes a regular file already at `path`. The file is
# created on the first message, so a run without one leaves no log.
# Process-global state. Pass `None` to disable.
def set_log_file(path: Optional[str]) -> None: ...
# Write `text` unchanged to stderr and to the log. Manager.execute writes
# the remapped traceback of a template exception with it.
def write_traceback(text: str) -> None: ...
# Calls colorama.just_fix_windows_console() when colorama has it, else does
# nothing. cli.main, gvpy_cli.main and tools.jinja2j2.main call it first.
def fix_console() -> None: ...
```

## genesispy.manager.Manager

Attributes generated modules and other engine classes may read:

```python
class Manager:
    # Set in __init__; populated by load_config() / read_json() / read_cfg().
    # Treat as `ConfigHandler | None` at the type level.
    cfg_handler: "ConfigHandler | None"
    top: str | None
    # --top-name, else top: the name the top is emitted under (module, files,
    # instance name). gen_verilog builds the top as synonym_class(top, top_name).
    top_name: str | None
    debug: int
    src_path: list[str]
    # Resolved template paths: appended by parse_files() (one per --input
    # after find_file resolution) and by resolve_module_class() for every
    # module loaded on demand (an --input not yet parsed, or a name found on
    # src_path). Consumed together with cache.INCLUDED_FILES by
    # output_writer.write_file_lists as the `.depend` prerequisite list.
    parsed_source_files: list[str]
    inc_path: list[str]
    # --py-path dirs: prepended to sys.path in __init__ and searched first
    # by user_config._resolve_pyinclude.
    py_paths: list[str]
    output_dir: str
    # Scratch directory for generated .py files and (when --gen-raw is set)
    # raw Verilog dumps. Defaults to "./genesis_raw"; overridden by --raw-dir
    # DIR; relocated under <tmp_scratch>/genesis_raw when --use-tmp is set
    # (--raw-dir and --use-tmp are mutually exclusive). Persists after the
    # run. Removed by clean() and by --stdout at end of run, by the rule of
    # output_writer._dir_plan, and by the --use-tmp exit cleanup.
    raw_dir: str
    synth_dir: str
    verif_dir: str
    # Input -> output extension pairs. Defaults: {".vpy": ".v", ".svpy": ".sv"};
    # extended by repeatable --extension EXT_IN=EXT_OUT (and the -sv shorthand
    # which maps to ExtensionSpec(".vpy", ".sv")). The output extension paired with each
    # input is stamped onto the generated module class as _OUTPUT_SUFFIX in
    # template/emitter._header; UniqueModule._flush_outfile and
    # UniqueModule.synonym read type(self)._OUTPUT_SUFFIX at flush time.
    # Same dict object as `extensions.map`; later registrations are visible here.
    extension_map: dict[str, str]
    # Registry behind extension_map; also holds each extension's `listed` flag and
    # comment prefix. Built by ExtensionRegistry.from_specs(args.extensions);
    # a ValueError there is raised as GenesisPyError.
    extensions: ExtensionRegistry
    # Synthesis-top instance bounding the synth cone: either a top-level
    # instance name ("foo") or a dotted instance path ("top.foo.bar"); the
    # walker matches `path == synth_top or path.startswith(synth_top+".")`.
    # None means SynthTop=undef (Perl default) -> every emitted file is
    # tagged 'verif'. Set from --synth-top.
    synth_top: str | None
    # Every directory touched during elaboration: appended to by
    # find_file() and _resolve_cfg_path(); consumed by
    # output_writer.write_pathfile (the --path output). Plain list
    # of absolute directory paths in append order, deduped on append.
    touched_dirs: list[str]
    # Search path for `.cfg` config files; consumed by
    # output_writer.write_pathfile alongside src_path /
    # inc_path. Set from --cfg-path.
    cfg_path: list[str]
    # Output-type override for emitted Verilog ('synth', 'verif', or 'both'
    # -- default 'both'). Read by output_writer when tagging files. Set from
    # --out-type.
    out_type: str
    # If True, also write raw (pre-out_type-tagging) Verilog under raw_dir.
    # Set from --gen-raw.
    gen_raw: bool
    # Override path for the `.depend` file; None falls back to
    # output_dir/<top>.depend. Set from --depend.
    depend_file: str | None
    # Named product file (mirrors Genesis2 `$ProductFileName`). None when
    # neither --product nor --vf-out is set. Set from --product FILE, or
    # from --vf-out FILE (with `.vf` auto-appended). Drives
    # output_writer.write_product_lists and suppresses the default
    # <top>.vlist / <top>.vlist.verif when not None.
    product_file: str | None
    # True when product_file came from --vf-out (single-file mode: only
    # the master is written, no .synth/.verif side-files). False
    # otherwise (--product triple-file mode, or product_file is None).
    product_single: bool
    # Disable post-elaboration MODULE_CACHE dedup. Set from
    # --no-module-cache. Read by unique_module.unique_inst[_param].
    no_module_cache: bool
    # Selected template directive flavour: "genesis" (default; //; lines
    # and backtick inline expressions) or "j2" (Jinja2-like flavour:
    # {% %}, {{ }}, {# #} delimiters with full Python inside). Set from
    # --j2; threaded through to parse_vpy / write_module /
    # user_config._include.
    syntax: str
    # Line-comment prefix of the source/target language (default "//"). Set
    # from --source-comment (deprecated --comment alias). Drives the directive
    # sentinel "<comment>;" and is threaded through parse_vpy / write_module /
    # user_config._include.
    source_comment: str
    # Style for comments emitted into the output stream. Set from
    # --output-comment; inherits source_comment when unset. A str is a line
    # prefix; a (open, close) tuple is a wrapping block (e.g. ("/*", "*/")).
    # Read by UniqueModule.to_verilog (banner),
    # UniqueModule.emit_param_footer (parameter footer block) and
    # output_writer.dump_to_stdout (--stdout separator).
    output_comment: "str | tuple[str, str]"
    # True unless --no-param-footer is given (dest="param_footer", default True).
    # When true, every generated module appends a comment block listing each
    # resolved parameter with its value and the configuration source that
    # supplied it. Read at elaboration time by UniqueModule.emit_param_footer.
    # The old --param-footer flag is a deprecated no-op
    # (cli_common._DeprecatedNoopAction): it warns once and leaves the
    # namespace untouched, so it never overrides --no-param-footer.
    param_footer: bool
    # A RunConfig, built by cli.parse_args() or by the API. Engine classes
    # (ConfigHandler) read late-bound flags directly off this (e.g.
    # args.unq_style, args.parameter).
    args: "RunConfig"

    # Seeds cache.WIDEN_FORM from args.verilog_default_widen_form, before any
    # .cfg is read, so a .cfg's verilog.set_widen_form overrides the flag.
    def __init__(self, args: RunConfig) -> None: ...
    # Resolve a relative template path. With paths=None (the --input case,
    # manager.parse_files) the search order is src_path + inc_path + ['.'].
    # Callers that pass `paths` explicitly get exactly that list: notably
    # user_config._include passes inc_path + ['.'], so include() does NOT
    # search src_path. The split mirrors Perl, which resolves --input against
    # SourcesPath (Manager.pm:550) and include() against IncludesPath
    # (Manager.pm:716); searching inc_path for inputs too is a genesispy
    # relaxation. Records the resolved directory in touched_dirs.
    def find_file(self, name: str, paths: list[str] | None = None) -> str: ...
    # Exit status: 0 ok, 1 error, 3 UnusedError (--strict-unused). Runs inside
    # cache.run_active(), so genesispy.expand refuses a call made during it.
    def execute(self) -> int: ...
    # Phase gating: --parse-only stops after parse_files(); --gen-only skips
    # parse_files() and instead loads previously generated .py modules from
    # raw_dir via _discover_generated_modules() -- no --input required, but
    # --top is mandatory and raw_dir must exist (GenesisPyError otherwise).
    # parsed_source_files is empty in gen-only mode, so .depend prerequisites
    # will be absent.

    # CLI orchestration entry points (also called directly by tests).
    # parse_files registers each input in _generated_modules under
    # emitter.module_name_from_path(src, name_suffix(src, extension_map)), the
    # sanitised file name less its last extension when that is registered, else
    # less the longest registered one: my-blk.vpy is module my_blk, b.x.foo
    # under --extension .x.foo=.v is module b, and under .x.foo and .foo it is
    # module b_x, next to b.foo as module b. Parsing, the output extension and
    # _INPUT_EXT use match_suffix. load_top_module and resolve_module_class find it only by
    # that name. Asked for by its raw stem, they raise GenesisPyError
    # "Top module 'my-blk': the module of my-blk.vpy is named 'my_blk'"
    # (resolve_module_class: "Module 'my-blk': ..."). For a file found on the
    # search path, resolve_module_class adds ", and my-blk.vpy must be given as
    # an input to be used under that name". gvpy_cli._process uses its FILE as
    # given when it exists from the working directory, else searches
    # inc_path + ['.'], and names the module
    # the same way unless --mname is given, but strips the match_suffix match,
    # with .gvpy counted as registered: b.x.foo is module b under .x.foo, also
    # with .foo registered.
    def parse_files(self) -> None: ...
    def load_top_module(self) -> type: ...
    # Sets cache.ELABORATING after the config is read and clears it in a
    # finally once the top's parameters are locked.
    # Elaborates, then collects each report_unused() message as "error" when
    # its kind is in args.strict_unused (a frozenset of UNUSED_KINDS) or as
    # "warning". A message whose kind is in args.ignore_unused and not in
    # args.strict_unused is dropped. With no strict item it prints the
    # warnings via reporting.warning. Otherwise it prints nothing and raises
    # UnusedError (items and notes set) before flush_outputs, so nothing is
    # written. Manager.execute replays the items in order.
    def gen_verilog(self) -> None: ...   # elaborate(), then flush_outputs()
    # Everything gen_verilog does before writing: load and instantiate the top,
    # execute it, lock its parameters, check --top-name, then the unused-item
    # check above. Writes no output file. The top's text is
    # self._top_inst.get_output_text().
    def elaborate(self) -> None: ...
    # Writes the Verilog files, then --json-out, then the file lists, the clean
    # script, the products and --path. A failing --json-out raises GenesisPyError
    # before any list is written, so the .depend target keeps its mtime.
    def flush_outputs(self) -> None: ...
    # Removes everything _clean_targets names: raw/synth/verif dirs, the
    # default lists, and the products of --depend, --path, --product /
    # --vf-out (with side-files), --json-out (all three) and --log. A dir is
    # removed whole or file by file, as output_writer._dir_plan decides. Reads
    # the same attributes the generating run used, so --clean takes the
    # same output flags.
    def clean(self) -> None: ...

    # Load a generated .py: compile its source text and exec it into a fresh
    # module `_gpy_generated_<name>` (not entered in sys.modules), with raw_dir
    # on sys.path for the duration. No bytecode file is read or written, so an
    # edit of the same size within the same second, or a .pyc an older version
    # left in raw_dir, cannot hide the current source. GenesisPyError when the
    # file cannot be read or does not define class `name`.
    def _import_generated(self, name: str, py_path: str) -> type: ...

    # Look up a generated module class by name (string form is what
    # user .vpy code passes to unique_inst / ununique_inst). Lookup order:
    #   1. _loaded_classes cache,
    #   2. _generated_modules cache,
    #   3. CLI input_files (parse + emit on demand), matched by sanitised stem,
    #   4. ["."] + src_path fallback over every registered input extension,
    #      as Perl's load_base_module does (UniqueModule.pm:3210-3230,
    #      Manager.pm:1081-1136). inc_path serves include() only. The file is
    #      `<name><ext>`, so a non-identifier stem is not found here by its
    #      sanitised name, and its raw name raises the error above.
    # Raises GenesisPyError on miss.
    def resolve_module_class(self, name: str) -> type: ...

    # Module-level helpers shared with gvpy_cli._GvpyManager, which has no
    # source path and no raw dir but the same search and error contract.
    # find_file: absolute name as-is, else first hit under `paths`; `record`
    # receives each hit's directory. ParseError on a miss, naming `paths`.
    # resolve_cfg_path: absolute or existing relative name as an absolute
    # path, else first hit under `cfg_path`, else `name` unchanged.
    # absolute_path: os.path.abspath, unless a `..` follows a symlink in the
    # path: then the path joined to the working directory with only its `.`
    # and empty components dropped, so it opens the file the system finds.
    # Both searches and ConfigHandler.read_cfg return their path through it,
    # gvpy_cli._process and expand() make an input that exists as given
    # absolute with it, and output_writer uses it for .depend, list and --path
    # entries.

# def absolute_path(path: str) -> str: ...
# def find_file(name: str, paths: list[str], record=None) -> str: ...
# def resolve_cfg_path(name: str, cfg_path: list[str], record=None) -> str: ...

    # Class-level synonym (mirrors Perl `synonym(src, target)`):
    # registers `target_name` as a dynamic subclass of `src_name`'s
    # generated class, so resolve_module_class(target_name) returns it
    # and ununique_inst derives unique names from `target_name`.
    # Stamps the new class with `_synonym_for = src_name` so that
    # UniqueModule.sname on instances of the synonym class returns
    # the original source template name (Perl get_source_name parity).
    # Idempotent: re-registering the same (src, target) pair returns
    # the existing subclass; rebinding `target_name` to a different
    # `src_name` raises GenesisPyError, as does a `target_name` that names
    # a template on the input list or the search paths (Perl
    # UniqueModule.pm:1758-1764).
    def synonym_class(self, src_name: str, target_name: str) -> type: ...
```

## genesispy.config_handler.ConfigHandler

```python
# Human-readable source name per rung of the Priority ladder, keyed by the
# stored integer rather than the enum: define_param writes a bare
# flags.get("priority", 0), so an untouched default is 0, not DECLARATION.
# priority_label() falls back to the nearest rung at or below an unlisted
# value (configure() accepts any integer) and appends the raw number.
# Consumed by UniqueModule.emit_param_footer for the parameter footer, which also
# saves a forced parameter's prior label for write_json's InputSource.
PRIORITY_LABELS: dict[int, str]
# Priority ladder: DECLARATION=5 < MODULE_DEFAULT=7 (--defaults) <
# EXTERNAL_CONFIG=10 < EXTERNAL_PARAM_FILE=20 < CMD_LINE=30 <
# INHERITANCE=40 < IMMUTABLE=50.
class Priority(IntEnum): ...
def priority_label(priority: int | None) -> str: ...

class ConfigHandler:
    # Ingests manager.args.parameter (-p) and manager.args.parameter_values
    # (a mapping of "NAME" or "PATH.NAME" to a Python value, split at the
    # rightmost "."). A parameter_values value is deep-copied when the
    # ConfigHandler is built, which is when elaboration starts, so a later change
    # to the caller's object has no effect. It is stored uncoerced at
    # command-line priority. With --json-out it must be JSON-representable.
    # A key present in both stores raises ParameterError (duplicate override).
    # A spec or key without an instance path raises ParameterError unless
    # manager.args.params_global is true (--params-global, which gvpy's
    # _GvpyManager always sets). A message about a parameter_values key
    # names it as "parameter_values key '<key>'" where a -p message names
    # "-p '<spec>'" or "-parameter spec '<spec>'". Then loads every
    # manager.args.defaults file through read_defaults, each resolved with
    # manager._resolve_cfg_path (as --cfg is) and named in messages as given
    # on the command line.
    # Sets top_entry from manager.args.defaults_entry (--defaults-entry);
    # a name no loaded file holds raises ConfigError, and the entry counts
    # as read.
    def __init__(self, manager: "Manager") -> None: ...
    # Entry the top module reads before its own; None without the flag.
    top_entry: str | None
    # Load a --defaults tree: a .py file's BLOCK_PARAMS dict or a .json
    # file's top-level object. Every top-level value is an entry and must be
    # a dict; inside an entry a dict value is a child entry, which only
    # groups (no inheritance, and not a value of its parent). An entry name
    # may sit at any depth, once across all files. ConfigError on a missing
    # file, another extension, a .py without BLOCK_PARAMS, a non-dict entry
    # or a repeated name; `shown` is the name those messages use.
    def read_defaults(self, path: str, shown: str | None = None) -> None: ...
    # (True, value) from the first of `names` whose entry holds `name`, else
    # (False, None). Every entry in `names` counts as read for report_unused,
    # and key `name` in each counts as taken, or as forced when `forced`.
    # UniqueModule.parameter calls it on every call, whichever source wins,
    # with (top_entry for the top, bname, sname); it uses the value, at
    # Priority.MODULE_DEFAULT, only when no other source has the name. A
    # list or dict value is a deep copy, as is a bare command-line value.
    def module_default(self, names: Iterable[str | None], name: str, *,
                       forced: bool = False) -> tuple[bool, object]: ...
    # read_json validates the HierarchyTop shape (ConfigError names the
    # offending node) and merges into the in-memory database. A later file
    # merges SubInstances on InstanceName and Parameters on Name,
    # recursively. A parameter both files set takes the later value and
    # warns "json config: redefinition of '<path>.<name>' (was set at
    # '<file1>', now at '<file2>')". Another node key of the later file
    # replaces the earlier one. A non-empty root without a string InstanceName
    # is a ConfigError naming the file. An empty root takes the other's name,
    # and two different root names raise ConfigError. `shown` is the file
    # name those messages use (default `path`). A name repeated inside one
    # file stays a ConfigError. Legacy XML inputs must be converted via
    # genesispy-xml2json first. ConfigHandler no longer reads or writes XML.
    def read_json(self, path: str, shown: str | None = None) -> None: ...
    def read_cfg(self, path: str) -> None: ...
    # Writes a HierarchyTop snapshot of the elaborated module tree at
    # ``top_inst`` -- port of Perl ConfigHandler.pm::WriteXml /
    # extract_stats. Emits three sibling files in dirname(path):
    # ``path`` (full: every parameter incl. declared defaults, those at
    # priority >= INHERITANCE under ImmutableParameters, as in Perl),
    # ``<stem>-small<ext>`` (no ImmutableParameters), ``<stem>-tiny<ext>``
    # (EXTERNAL_PARAM_FILE <= priority < INHERITANCE only), where ``<stem>``/``<ext>`` come from
    # splitext(basename(path)). Every node, clone and synonym stubs included,
    # carries InstanceName, UniqueModuleName, BaseModuleName (emitted class
    # name) and TemplateName (sname); read_json ignores the name fields.
    # A forced item with input_source also carries it as InputSource, which
    # read_json ignores and genesispy-json2xml drops, since Genesis2 discards
    # Range and Doc and then allows only Name and one value key in an item.
    # Values are written under ``Val``, which read_json accepts alongside
    # ``__Val__``. A UniqueModule value is written as ``InstancePath`` (its
    # dotted path, as unique_module.instance_path gives it), which read_json
    # accepts, ignores and warns about. A UniqueModule inside a list, tuple or dict, at any
    # depth, is written as {"InstancePath": path} in its place under ``Val``.
    # A Parameters entry whose value holds such a dict at any depth has no
    # effect on read, like a bare InstancePath item, and read_json gives one
    # warning per such entry or item naming the parameter's dotted path. A value JSON cannot
    # hold raises TypeError naming the instance path and the parameter, and
    # no file of the three is created or changed (json_io.write_json serialises before it opens the
    # file, and the full tree is written first). ``top_inst`` is required;
    # passing None raises GenesisPyError.
    def write_json(self, path: str, top_inst: "UniqueModule" = None) -> None: ...

    # Legacy name; underlying store is JSON-only. Reads the root node's
    # Parameters. Returns None for absence OR for an explicit null value;
    # use exists_configuration to disambiguate.
    def get_param_val(self, name: str) -> object | None: ...
    def get_cmdln_param_val(self, name: str) -> object | None: ...

    # The .cfg API addresses a parameter as `path.name` (at least one \w+
    # segment before the name; the first is the top's instance name), as
    # Genesis2 does (ConfigHandler.pm:1349-1356); a bare name raises
    # ConfigError. With `instance_path` (the engine's form) `name` is bare
    # and the tuple is the path. Scoped overrides (`--parameter
    # top.child.x=2`, `configure("top.child.x", v)`) match by exact-path
    # equality, JSON Parameters are read from the node at that path only,
    # and a bare `--parameter NAME=VALUE` (--params-global) applies at every path. A scoped
    # CMD_LINE match wins outright. Every source that names the parameter
    # is marked consumed for report_unused. get_configuration raises
    # ConfigError when no source defines the parameter (ConfigHandler.pm:1512).
    def configure(self, name: str, value: object, **flags) -> None: ...
    def get_configuration(
        self, name: str, *, instance_path: tuple[str, ...] | None = None,
    ) -> object | None: ...
    def exists_configuration(
        self, name: str, *, instance_path: tuple[str, ...] | None = None,
    ) -> bool: ...
    def remove_configuration(self, name: str) -> None: ...
    def print_configuration(self) -> str: ...

    # `.cfg` sandbox namespace (read_cfg-time, ConfigHandler.pm:244-258 parity):
    # configure, get_configuration, exists_configuration, remove_configuration,
    # include, print_configuration, get_top_name, get_synthtop_path, error,
    # warning (Python extension over Perl, kept for `.vpy`/`.cfg` symmetry).
    # `get_top_name` and `get_synthtop_path` reach Manager.top_name and synth_dir
    # via the active manager context (user_config.context()).

    # Read-only shallow copies of the backing override stores. Used by
    # UniqueModule._scoped_*  helpers (cross-class internal access) and by
    # tests; mutating the returned dict does not affect the ConfigHandler.
    def cmdln_db_snapshot(self) -> dict[str, dict]: ...
    def cmdln_scoped_db_snapshot(
        self,
    ) -> dict[tuple[tuple[str, ...], str], dict]: ...
    # (path relative to instance_path, name, value), unordered, of every
    # path-addressed value at instance_path or below it, from the three
    # stores. Each (path, name) holds the value get_configuration_with_priority
    # returns there: the command-line scoped value when there is one, else the
    # .cfg or JSON value of higher stored priority, .cfg on a tie. A .cfg value
    # set with configure(..., priority=N), N >= 20, outranks JSON. Feeds
    # UniqueModule._scoped_subtree_signature, so a value on one instance or
    # its descendants keeps it from deduplicating onto a sibling without it.
    # The instance itself reads the values in parameter(), through
    # get_configuration_with_priority, at the priority of their source.
    # The merged map, indexed by every path prefix, is built on first use.
    # Every write to one of the three stores after construction (configure,
    # remove_configuration, read_json) calls _drop_scoped_map, the one
    # invalidation point. A new writer must call it too. The command-line
    # store is filled in __init__, before the map can exist.
    def scoped_entries_below(
        self, instance_path: tuple[str, ...],
    ) -> list[tuple[tuple[str, ...], str, object]]: ...
    def _drop_scoped_map(self) -> None: ...
    # {name: value} of the .cfg and command-line scoped values addressed to
    # exactly instance_path, command line on top. Marks nothing used. With the
    # parent's keywords on top it names a unique_inst_param module and keys an
    # ununique_inst registry entry. Nothing from it is stored on the child.
    def scoped_overrides_for(self, instance_path: tuple[str, ...]) -> dict[str, object]: ...
    # Records every lookup made at src_path or below as made at the same
    # relative path under dst_path. UniqueModule._clone_from_cached calls it on
    # every cache hit, so an override addressed to a clone counts as used
    # exactly where the override at the source's path did. Lookups are filed
    # under every prefix of their path, so a call visits only src_path's subtree.
    def mirror_reads(self, src_path: tuple[str, ...], dst_path: tuple[str, ...]) -> None: ...
    # (kind, message) pairs: "overrides" per command-line / .cfg override no
    # lookup consumed; "entries" for "default ENTRY was never used
    # (--defaults FILE)" per entry no module read; "keys" for "default
    # ENTRY.KEY was never used (--defaults FILE)" per key of a read entry no
    # parameter() named, or "... is forced ..." when only force=True
    # declarations named it. Manager.gen_verilog reports them after
    # elaboration (Perl Finalize dies instead). JSON parameters are not
    # checked, as in Perl.
    def report_unused(self) -> list[tuple[str, str]]: ...

    # Variant returning ``(value, priority)`` so callers can stamp the
    # winning source's priority onto a UniqueModule param. Used by
    # UniqueModule.parameter() so the resulting _params['priority']
    # reflects EXTERNAL_PARAM_FILE / EXTERNAL_CONFIG / CMD_LINE rather than
    # the declaration default (drives the --json-out tiny variant).
    def get_configuration_with_priority(
        self, name: str, *, instance_path: tuple[str, ...] | None = None,
    ) -> tuple[object | None, int | None]: ...
    # The same lookup at instance_path, marking nothing used. Gives the value
    # a unique_inst_param name shows.
    def peek_configuration(
        self, name: str, *, instance_path: tuple[str, ...],
    ) -> tuple[object | None, int | None]: ...

    # Module uniquification style ('numeric' | 'param'); read by
    # UniqueModule.generate to dispatch unique_inst vs unique_inst_param.
    unq_style: str  # default 'numeric', from --unq-style CLI flag (validated in __init__)
```

## genesispy.unique_module.UniqueModule

```python
class UniqueModule:
    # Shared state (MODULE_CACHE / MODULE_NAME_NUM_DERIVS /
    # OUTFILE_CONTENT_CACHE) lives in :mod:`cache`; access it there.

    # Lowercased extension of the template that generated the class (stamped
    # by template/emitter._header and gvpy's class factory next to
    # _OUTPUT_SUFFIX; gvpy stamps ".vpy" for a ".gvpy" input, the extension
    # it also maps the suffix by); None for classes not built from a template.
    _INPUT_EXT: str | None
    # Comment style of this module's output file: manager.extensions.comment(
    # _INPUT_EXT) when _INPUT_EXT is set and the registry has a comment for it,
    # else manager.output_comment, else "//". A manager without `extensions`
    # falls through to output_comment.
    def _comment_style(self) -> str | tuple[str, str]: ...

    # Param-state sentinels exposed for tests; values are opaque strings
    # ("DEFINED" / "OVERRIDDEN" / "FORCED"). Use the public predicates
    # rather than indexing into _params directly.
    # These are module-level constants of genesispy.unique_module, not
    # class attributes: import as unique_module.STATE_DEFINED, etc.
    # STATE_DEFINED: str    (module-level)
    # STATE_OVERRIDDEN: str (module-level)
    # STATE_FORCED: str     (module-level)

    # Comment-emission width, module-level. _COMMENT_LINE_WIDTH is the total
    # budget for an emitted comment line, prefix included;
    # _PARAM_FOOTER_VALUE_WIDTH caps the parameter footer value column so one
    # wide value cannot pad every other row out to its width.
    # _COMMENT_LINE_WIDTH: int        (module-level)
    # _PARAM_FOOTER_VALUE_WIDTH: int  (module-level)

    # Render `value` across as many lines as `width` allows: the first line
    # bare (it follows the caller's "NAME = " prefix), continuations indented
    # by `indent` so they hang under the value column. `width` covers the
    # whole line, indent included. A value that fits returns one line equal to
    # the repr of its shown value (the banner rule below). pprint fills
    # sequences but not dicts, so an oversized dict still renders one key per
    # line, and a long string never splits.
    # def _value_lines(value: Any, indent: int, width: int) -> list[str]
    #     (module-level)

    # Banner rule, applied by _value_lines for the banner and the footer: a
    # UniqueModule value prints as its dotted instance path (instance_path),
    # another object prints by its own __repr__, and an object whose class
    # keeps object.__repr__ prints as "<module.Class object>" (__module__ and
    # __qualname__ of its class). The rule recurses into exact list, tuple
    # and dict values (dict keys too), and object keys sort by their shown
    # text. A set, frozenset, subclass of list, tuple or dict (namedtuple,
    # OrderedDict), or a value whose own __repr__ holds an address (a
    # function) prints by its repr and may still show an address.

    # The dotted instance path of a UniqueModule value (Perl InstancePath,
    # e.g. "topa.cfg_ifc"), None for any other value.
    # def instance_path(value: Any) -> str | None   (module-level)

    # construction
    def __init__(self, manager: "Manager") -> None: ...
    @classmethod
    def _new_as_son(cls, parent: "UniqueModule") -> "UniqueModule": ...
    # A clone's parameter entries are its own dicts, and their values are the
    # source's objects by reference. clone._sub_instances is
    # src._sub_instances (Perl UniqueModule.pm:306-321), so get_subinst,
    # exists_subinst, get_subinst_array, get_instance_obj and search_subinst
    # see the source's children through a clone, and those children report
    # the source's instance path. Applies to clone_inst and to every cache hit.
    # On a cache hit Genesis2 gives the instance no sub-instances
    # (genesis2-incompatibilities.md section 7).
    @classmethod
    def _new_as_clone(cls, src: "UniqueModule",
                      parent: "UniqueModule") -> "UniqueModule": ...

    # Source instance for clones; None on non-clones. Set by
    # _new_as_clone, read by config_handler.extract_stats (module-level
    # function) to emit CloneOf.InstancePath in --json-out snapshots.
    _clone_of: "UniqueModule | None"

    # parameters. `name` must match \w+ (ParameterError otherwise): a dotted
    # name would collide with the `-p PATH.NAME` grammar.
    # define_param() resolves the value as parameter() does, without a range,
    # and returns it (Perl UniqueModule.pm:387-441).
    def define_param(self, name: str, default=None, doc: str | None = None,
                     type: str | None = None, **flags) -> object: ...
    # parameter(): a value already OVERRIDDEN/FORCED stays; otherwise
    # ConfigHandler.get_configuration_with_priority, then the --defaults
    # value, then the default. ConfigHandler.module_default((top_entry if
    # top, bname, sname), name) runs on every call, force= included, so the
    # entries are marked used whichever source wins.
    # Perl-compat kwargs (UniqueModule.pm:1981) -- force/doc
    # plus min/max/step XOR list (range guard) plus opt store-only.
    # Range checked at register-time AND on every subsequent override.
    #
    # Range combination rules (mirrors Perl UniqueModule.pm:621-670):
    #   - min/max/step and list are mutually exclusive.
    #   - step requires min or max; step == 0 is an error.
    #   - When both min and max are given: min <= max.
    #   - When min, max, and step all given: (max - min) must be an
    #     integer multiple of step.
    # Value rules (Perl:705-723):
    #   - When step and min defined: (value - min) / step must be integer.
    #   - When step and only max defined: (max - value) / step must be integer.
    #
    # Re-defining a range (calling parameter() with range kwargs when a
    # range is already set, or calling param_range() after one is set)
    # raises ParameterError: "Re-definition of range for parameter ...".
    def parameter(
        self, name: str, default=None, *,
        force: bool = False,
        doc: str | None = None,
        min: object = None,
        max: object = None,
        step: object = None,
        list: object = None,
        opt: str | None = None,
    ) -> object: ...
    # Late-bind documentation / range; mirror older Perl APIs.
    # param_range() enforces the same combination and value rules as
    # parameter() above. Re-definition raises ParameterError.
    def doc_param(self, name: str, msg: str) -> None: ...
    def param_range(
        self, name: str, *,
        min: object = None, max: object = None,
        step: object = None, list_: object = None,
    ) -> None: ...
    # Writes (define_param, parameter, override_param, force_param) are
    # allowed until the body has run, and not on a clone or on the parent
    # while a child elaborates: ParameterError otherwise (UniqueModule.pm:833,
    # 1246, 314-326). Declaring a name twice is fatal; a parent's keyword
    # (override_param) does not count as a declaration.
    # get_param: ParameterError for an unknown name and for a name only a
    # parent's keyword set (UniqueModule.pm:2296).
    def get_param(self, name: str) -> object: ...
    def override_param(self, name: str, value: object) -> None: ...

    # hierarchy. module_cls accepts a class OR a registered module name
    # string (resolved via Manager.resolve_module_class).
    # All four instantiation entry points (unique_inst, unique_inst_param,
    # clone_inst, ununique_inst) raise ElaborationError if inst_name (or
    # new_name for clone_inst) is already registered under self, mirroring
    # Perl UniqueModule.pm:1158.  On execute() failure the failed entry is
    # removed from _sub_instances so the same name can be retried.
    def unique_inst(self, module_cls: type | str, inst_name: str,
                    **params) -> "UniqueModule": ...
    # unique_inst_param emits the module under a name that encodes the
    # resolved parameters: <Base>_<KEY>_<VAL>[_<KEY>_<VAL>...], keys in
    # sorted order (mirrors Perl _${abbrev}_${val}, UniqueModule.pm:2718).
    # Non-word values fall back to <KEY>_<8-hex-digest>.
    # When the instance sits on a scoped-override path, appends _unqN. So does a
    # value for which dedup_signature gives None, which takes no cache hit.
    # A name from scoped_overrides_for takes the value peek_configuration
    # returns at the instance's path: an outranking JSON or global command-line
    # value shows, including JSON above a configure(priority=N) value below it.
    # A source that adds no name adds no pair.
    def unique_inst_param(self, module_cls: type | str, inst_name: str,
                          **params) -> "UniqueModule": ...
    # src_inst may be the instance or its dotted instance path (get_instance_obj).
    def clone_inst(self, src_inst: "UniqueModule | str",
                   new_name: str) -> "UniqueModule": ...
    # ununique_inst preserves the bare base name on first call (no `_unqN`).
    # Second call for the same base name:
    #   - identical resolved params AND identical scoped-subtree signature
    #     -> aliases the previous instance under the new inst_name (Perl
    #     UnUniquifiedModules parity);
    #   - differing params, same subtree signature -> raises ElaborationError;
    #   - differing subtree signatures -> re-elaborates under a temp name and
    #     compares the generated body (blank lines and comments ignored)
    #     against the previous UN-uniquified generation (Perl
    #     UniqueModule.pm:1674): identical bodies reuse the previous file,
    #     divergence raises ElaborationError. On reuse the side files the
    #     temp run recorded under the child's instance path are deleted from
    #     OUTFILE_CONTENT_CACHE and SIDE_FILES, and the child takes a copy of
    #     the previous instance's _side_files and _synonyms. synonym() called
    #     by the temp instance does nothing: it registers no name and writes
    #     no synonym file.
    # Tracked via cache.UNUNIQUE_REGISTRY.
    def ununique_inst(self, module_cls: type | str, inst_name: str,
                      **params) -> "UniqueModule": ...
    # Raises ElaborationError when <name><_OUTPUT_SUFFIX> is in cache.SIDE_FILES.
    # A no-op on the temp instance of an ununique_inst comparison run.
    def synonym(self, name: str) -> None: ...
    # Register the template extension in_ext -> out_ext on manager.extensions for later
    # generate calls. listed=False keeps the outputs of in_ext out of every file list;
    # comment is their comment prefix. A conflicting existing mapping, or comment="",
    # raises ElaborationError (the ValueError of ExtensionRegistry.register, converted).
    def register_extension(self, in_ext: str, out_ext: str, *, listed: bool = True,
                           comment: str | None = None) -> None: ...

    # Forced override (pinned, cannot be re-overridden by parameter()). A
    # second force of the same name is fatal (UniqueModule.pm:2443). When the
    # name already had an entry, the footer label it carried until then is
    # saved as input_source, the source the force replaced.
    def force_param(self, name: str, value: object) -> None: ...
    # {name: value} for all parameters (Perl get_mod_param_list, :2691).
    def get_mod_param_list(self) -> dict[str, object]: ...
    # Perl-compat accessors (UniqueModule.pm:496/:550/:515).
    def exists_param(self, name: str) -> bool: ...   # declared by the body (Perl 'Used')
    def get_top_param(self, name: str) -> object: ...
    def list_params(self) -> list[str]: ...  # sorted names, distinct from get_mod_param_list

    # Perl-compat shortcuts (UniqueModule.pm:1846+).
    def generate(self, module_cls, inst_name: str,
                 **params) -> "UniqueModule": ...
    def generate_w_name(self, base_module_name: str,
                        gen_module_name: str,
                        inst_name: str, **params) -> "UniqueModule": ...

    # name/path
    def get_module_name(self) -> str: ...        # unique (emitted) name, as in Perl
    def get_unique_module_name(self) -> str: ... # same value
    def get_base_name(self) -> str: ...          # template name
    def get_instance_name(self) -> str: ...
    def get_instance_path(self) -> str: ...      # "."-joined from the top's name
    def get_parent(self) -> "UniqueModule | None": ...
    def get_top(self) -> "UniqueModule": ...
    # Shallow copy of synonym names registered via synonym(); read-only
    # accessor for tests instead of touching ``_synonyms`` directly.
    def get_synonyms(self) -> list[str]: ...

    # Product-list DFS for synth/verif partitioning (Manager.flush_outputs
    # walks this to populate cache.OUTFILE_TAGS and cache.OUTFILE_ORDER).
    # ``synth_top`` is the **dotted** instance path bounding the synth cone;
    # None matches Perl SynthTop=undef -> every (inst, is_synth) pair has
    # is_synth=False.  The walk order is the single source of truth for all
    # product-list ordering (vlist, vf, synth-side, verif-side).
    # Mirrors UniqueModule.pm::_get_prod_list_insts.
    def get_prod_list_insts(
        self, synth_top: str | None,
    ) -> list[tuple["UniqueModule", bool]]: ...

    # Genesis2 short-name properties. Each returns a StrCallable (str
    # subclass whose __call__ returns self) so both ``obj.mname`` and
    # ``obj.mname()`` work uniformly, matching Perl's ``$obj->mname()``
    # and bare ``mname`` usage. StrCallable preserves str semantics for
    # comparison, concatenation, f-strings, json.dumps, etc.
    mname: "StrCallable"  # unique module name
    iname: "StrCallable"  # instance name
    bname: "StrCallable"  # base module name
    sname: "StrCallable"  # source template name: _synonym_for if class was built
                          # via Manager.synonym_class, else bname (mirrors Perl
                          # get_source_name; UniqueModule.pm:377)

    # Sub-instance navigation (Perl UniqueModule.pm:760/780/797/932/1087).
    def get_subinst(self, name: str) -> "UniqueModule": ...
    def exists_subinst(self, name: str) -> bool: ...
    def get_subinst_array(self, pattern: str = "") -> list["UniqueModule"]: ...
    def get_instance_obj(
        self, inst: "str | UniqueModule"
    ) -> "UniqueModule": ...
    # DFS hierarchy walker with regex/predicate filters. Kwarg names are
    # snake_case (Perl wiki uses CamelCase: PathRegex, INameRegex,
    # MNameRegex, BNameRegex, SNameRegex, HasParamRegex, ApplyMap,
    # From/Depth/Reverse); rename on port.
    def search_subinst(
        self, *,
        start_from: "UniqueModule | str | None" = None,
        depth: int = 10000,
        reverse: bool = False,
        path_regex: str | None = None,
        iname_regex: str | None = None,
        mname_regex: str | None = None,
        bname_regex: str | None = None,
        sname_regex: str | None = None,
        has_param_regex: "str | list[str] | None" = None,
        apply_map: object = None,
    ) -> list["UniqueModule"]: ...

    # Diagnostics (Perl UniqueModule.pm:2803/:2863). Both bare-name
    # error/warning in .vpy bodies AND self.error/self.warning prefix
    # the user's message with `<module>@<instance-path>:` before
    # delegating to reporting.error / reporting.warning.
    def error(self, msg: str) -> None: ...
    def warning(self, msg: str) -> None: ...
    # pprint-based debug serialiser (Perl UniqueModule.pm:2911).
    # Self-method only; no bare-name alias.
    def to_string(self, *args: object) -> str: ...

    # emission
    def emit(self, text: str) -> None: ...
    def instantiate(self, **ports: object) -> str: ...
    # Banner: generated/source names, source file, then one "  NAME = value"
    # row per parameter. A value too wide for the line budget wraps through
    # _value_lines.
    def to_verilog(self, infile: str | None = None) -> None: ...
    # Emit `lines` as one comment block in _comment_style() style. A str
    # style prefixes every line; an (open, close) tuple puts the delimiters on
    # their own whole lines -- required by _comparable_lines, which strips
    # comments for structural diffing and keys on whole-line delimiters.
    # Shared by to_verilog and emit_param_footer.
    def _emit_comment_block(self, lines: list[str]) -> None: ...
    # Width left for a comment block's payload after its prefix:
    # _COMMENT_LINE_WIDTH (100) minus len(style)+1 for a str style, minus 1
    # for the (open, close) tuple style.
    def _comment_budget(self) -> int: ...
    # Append the parameter footer provenance block. No-op when
    # manager.param_footer is False (--no-param-footer) or self._params is empty. Called from
    # template/emitter.CLASS_BODY_TAIL after the user body and before the
    # final _flush_outfile(), so it sees the fully resolved parameter set --
    # unlike the to_verilog banner, written before the body runs. Rows read
    # "NAME : value <- source"; a forced row with input_source reads
    # "NAME : value <- forced (force_param) <- source". The separator is ':' not '=' because
    # tests/_parity_normalize.parse_header scans for "// NAME = value" rows
    # with an unbounded window on files that have no `module` keyword. A wide
    # value wraps through _value_lines and the source label trails the last
    # of its lines; the provenance column is reserved off the budget for the
    # whole table so every row wraps at the same margin, and the value column
    # shrinks to fit what remains.
    def emit_param_footer(self) -> None: ...
    # Runs child.execute() with user_config.context bound to the child, so
    # include() and other bare-name helpers inside a sub-instance body resolve
    # self to the child (not the parent). Used by unique_inst /
    # unique_inst_param / ununique_inst. Mirrors the top-level
    # user_config.context() wrap in Manager.gen_verilog.
    def _execute_child(self, child: "UniqueModule") -> None: ...
    def execute(self) -> None: ...
    # Called by template/emitter._FOOTER after the user body runs (and after
    # emit_param_footer, which _FOOTER invokes first) to
    # finalise the buffer into cache.OUTFILE_CONTENT_CACHE under
    # _unique_module_name and every registered synonym. Plain subclasses
    # rely on execute() to call this; generated subclasses re-flush in
    # the footer to overwrite the base-class banner with body content.
    # Write the buffer to OUTFILE_CONTENT_CACHE under the unique name and
    # every synonym. final=True also sets _output_final (starts False,
    # copied by _new_as_clone); only the generated footer passes it.
    def _flush_outfile(self, final: bool = False) -> None: ...
    # Complete text of this instance's output file: the cache entry for
    # _outfile_name, footer included. Raises ElaborationError naming the
    # instance path while _output_final is False (the instance is still
    # elaborating; the base execute() flush holds the banner alone). A
    # method on the child, no bare name.
    def get_output_text(self) -> str: ...
    # Text this instance has emitted so far: the whole buffer, banner included. While the
    # instance elaborates, the parameter footer is not yet in the text. On a finished child
    # the footer is present and the text equals get_output_text(). Returns "" before
    # execute() opens the buffer. Reads only: no flush, no allocation. Includes text from
    # include()d snippets and works under gvpy. clone selects the result on a clone
    # (_clone_of is not None), which emits no text of its own: "source" (default) returns
    # get_output_text(), the original's text, "raise" raises ElaborationError naming the
    # instance path, "empty" returns "". A child that generate or unique_inst returns for an
    # already elaborated module with equal parameters is a clone, as is one from
    # clone_inst. On a non-clone the argument has no effect. Any other clone value raises
    # ElaborationError, checked first on every instance. A method, no bare name.
    def get_emitted_text(self, *, clone: str = "source") -> str: ...

    # Write text as the file name, listed before this instance's own output in the file lists
    # and in its synth/verif directory. name is a bare file name with an extension, else
    # ElaborationError. The text goes to cache.OUTFILE_CONTENT_CACHE and an entry to
    # cache.SIDE_FILES; the name is kept as given (no .v suffix). A text that is not a str
    # raises ElaborationError. A repeat of a name needs equal text and equal listed (the call
    # then writes nothing); a different text or listed, or a name that is a template output,
    # raises ElaborationError naming both instance paths. A call on an instance whose
    # _output_final is True (a child after generate returned, a clone of one) raises
    # ElaborationError: an instance writes side files only while it elaborates. listed=False
    # writes the file but keeps it out of every file list. A bare name in a template body and a
    # method on the instance. gvpy_cli._process writes the tree's side files to the current
    # directory after a successful execute(), once per name in walk order and only when the
    # content changed; it writes nothing on failure, no child output, file list or .depend, and
    # ignores listed. Under --gvpy-strict only the top instance's side files exist.
    def write_side_file(self, name: str, text: str, *, listed: bool = True) -> None: ...
    # Side file names this instance wrote, call order, no repeats (copied by _new_as_clone).
    _side_files: List[str]
    # Append path to cache.INCLUDED_FILES, so the .depend file names it as a prerequisite
    # (listed once; deduped by abspath). A path that is not a str raises ElaborationError.
    def add_depend(self, path: str) -> None: ...
    # Absolute path of name. Search order: --src-path, --inc-path, "." (gvpy: --inc-path, "."),
    # via Manager.find_file. An absolute name is returned as given when it exists. Writes nothing
    # and adds no prerequisite. A name that is not a str raises ElaborationError
    # "find_file: name must be a str, not <type>". A miss raises ElaborationError
    # "find_file: <instance path>: <reason>", where the reason names the file and, for a relative
    # name, the search paths.
    def find_file(self, name: str) -> str: ...
    # Copy the file name, found by find_file, into the output directory. In order: find_file,
    # read as UTF-8, add_depend(path), text = edit(text) when edit is given, then
    # write_side_file(os.path.basename(path), text, listed=listed). The copy takes the base name
    # of the source, also for a subdirectory or absolute name, so the source name needs an
    # extension. The source is read with newline="", so a copy with no edit keeps its line ends.
    # edit takes the text as a str and returns the text to write. It does not change the name,
    # and an exception it raises passes through. Everything else is write_side_file: a repeat
    # with the same text leaves one copy and one list entry, and two instances that give
    # different text under one base name fail the run. A miss raises as find_file does. A file
    # that cannot be read or is not UTF-8 raises ElaborationError
    # "copy_side_file: cannot read <path>: <reason>". A non-str result of edit raises as
    # write_side_file does. When the text to write differs from the text read and the
    # source directory is, by real path, Manager.synth_dir or Manager.verif_dir (gvpy: the
    # current directory), it raises ElaborationError "copy_side_file: <path>: the edited copy
    # would overwrite the source because the source is in the output directory" before writing.
    # An unchanged copy onto its own source is a no-op. Works only while the instance elaborates.
    def copy_side_file(
        self, name: str, *, listed: bool = True, edit: Optional[Callable[[str], str]] = None
    ) -> None: ...

```

## genesispy.template.parser

```python
def parse_vpy(
    path: str,
    allowed: Iterable[str] | None = None,
    *,
    syntax: str = "genesis",
    comment: str = "//",
) -> str:
    """Parse a template file and return Python source text.

    ``allowed`` is the set of accepted input extensions (e.g. the keys of
    ``Manager.extension_map``); defaults to the built-in
    ``DEFAULT_EXTENSION_MAP`` keys (``.vpy``, ``.svpy``). Raises
    ParseError on .vp/.svp legacy extensions and on a file name that no
    extension in ``allowed`` ends (``match_suffix``).

    ``syntax`` selects the directive flavour:

    * ``"genesis"`` (default): ``//; stmt`` lines and ``\`expr\``` inline.
    * ``"j2"``: Jinja2-*like* flavour. ``{% stmt %}`` lines,
      ``{{ expr }}`` inline, ``{# comment #}`` stripped. Shares the
      delimiter set with the canonical Jinja2 library, but the
      embedded language is full Python (no filter pipes, no
      ``is``-tests, no macros, no ``extends``/``block``/``include``
      etc.). Whitespace modifiers ``{%-``/``-%}``/``{{-``/``-}}`` are
      accepted as a syntactic no-op. All three forms may span multiple
      physical lines, and a traceback names the line of the failing code.

    ``comment`` is the line-comment prefix of the source/target language
    (default ``"//"``, set per-run by ``--source-comment`` on both
    ``genesispy`` and ``gvpy``; deprecated ``--comment`` alias also accepted).
    In genesis flavour it determines the directive sentinel: ``<comment>;``
    lines are treated as Python; the default ``"//"`` keeps the historical
    ``//;`` behaviour. j2 flavour is unaffected. Fed from
    ``Manager.source_comment`` / ``_GvpyManager.source_comment``.

    Indent rules, block-opener detection (trailing ``:``), and the
    ``# line N "path"`` traceback directives are identical across
    flavours. A statement gets one directive, before its first line: none is
    written inside an open statement (unclosed bracket, open triple-quoted
    string, trailing backslash). A ``//;`` line inside an open string is copied
    as it stands after the one optional space, with no indent check. In j2 mode
    a directive that ends inside an open statement (a trailing backslash, or a
    ``#`` comment that ends the directive inside brackets) continues it in the
    next directive, which gets no directive line and takes the first one's
    indent. After such a comment every continuation directive, the one that
    closes the bracket included, must also end in a ``#`` comment: in
    ``{% z = (1,  # c %}`` followed by ``{%     2) %}`` the second directive
    raises ``unterminated {% ... %}``. Block close: genesis mode uses the
    lower-indent + sentinel-comment convention (``//; # endfor`` /
    ``# endif`` / ``# endwhile``). j2 mode
    accepts both the bare keyword form (``{% endfor %}`` / ``{% endif %}`` /
    ``{% endwhile %}``, matching the upstream Jinja2 spelling) and the sentinel-comment form
    (``{% # endfor %}`` etc., for symmetry with genesis mode). Both
    forms pop the same parser-side block stack, so an unmatched close
    raises ``ParseError("without matching opener")`` regardless of
    spelling. Each j2 stack entry holds the indent and the opener keyword
    of its block (``async`` dropped). A statement at indent k drops the
    entries at indent k or deeper, then pushes one if it opens a block. A
    continuation (``else``/``elif``/``except``/``finally``) keeps the
    keyword of the block it continues. A plain comment leaves the stack
    alone. A close ignores its own indent and pops through to the
    innermost entry of its keyword, or pops the top when none matches.
    ``# end<word>`` / ``# end <word>`` for ``try``, ``with``, ``def``,
    ``class``, and ``# end if`` / ``# end for`` / ``# end while``, pop
    through to the innermost entry of that keyword and are plain comments
    when there is none. The emitted ``# end...`` line and the following
    emit indent take the indent of the matched entry. A multi-line
    directive takes its indent from its first non-blank inner line and its
    keyword from the last inner line at that indent that starts with a
    block keyword (``match`` and ``case`` included). When that keyword is a
    continuation, the nearest earlier line at that indent that opens a block
    gives the keyword, and only a directive without such a line continues
    the stack entry at its indent. Without any block keyword the entry
    has the kind ``any``, which a close or an end comment matches only
    when it is the top entry. Selected per run by ``--j2`` on both ``genesispy`` and
    ``gvpy``; reflected in ``Manager.syntax`` / ``_GvpyManager.syntax``.
    """
```

## genesispy.api

Runs one template in-process. `genesispy.expand` reaches it through a module `__getattr__` in
`genesispy/__init__.py`, so `import genesispy.lib.verilog` does not import `genesispy.manager`.
The module `__dir__` lists `expand`, `add_parameter_arguments` and `parameter_kwargs` with the
module's own names, without importing them.

```python
def expand(path: str | os.PathLike, name: str | None = None, **settings: Any) -> str: ...
```

`expand` returns the text of the top module and writes nothing in the working directory. `path`
is the one input and names the top by its stem. `name` renames the top (`top_name`). `settings`
are `RunConfig` field names. `_config` checks the settings, and `expand` checks `path` and
`name`, before the session starts:

- `None` for any setting counts as not given.
- A name that is not a field raises `TypeError("unknown setting '<x>'")`. An output-only field
  (`OUTPUT_ONLY`), `input`, `top` and `top_name` raise
  `TypeError("setting '<x>' is not supported by expand()")`.
- `SETTING_TYPES: dict[str, str]` maps each accepted setting, in `RunConfig` field order, to a
  type label. `_config` checks every given setting against its label:

  | Label          | Accepts                                                        |
  |----------------|----------------------------------------------------------------|
  | `bool`         | `bool`                                                         |
  | `int`          | `int` that is not a `bool`                                     |
  | `str`          | `str`                                                          |
  | `path`         | `str` or `os.PathLike`, stored as `str`                        |
  | `list of str`  | `list` or `tuple` of `str`                                     |
  | `list of path` | `list` or `tuple` of `str` or `os.PathLike`, stored as `str`   |
  | `kinds`        | `list`, `tuple`, `set` or `frozenset` of `str`                 |
  | `list of spec` | `list` or `tuple` of `str` or `ExtensionSpec`                  |
  | `comment`      | `str`, or a `(open, close)` tuple of `str`                     |
  | `mapping`      | `Mapping` with `str` keys without `=`, stored as a `dict` copy |

- A value of another type raises `TypeError("<name> takes <type>, not <given>")`. The
  `<type>` text carries its article: `an int`, `a list` for the four list labels, `a mapping`
  for `mapping`. `<given>` is the name of the value's type with `a`, or `an` before a vowel, as
  in `debug takes an int, not a bool` and `j2 takes a bool, not an int`. A list entry of
  another type raises `TypeError("<name>: entry <entry!r> is not a <type>")`. A `mapping` key
  that is not a `str` or contains `=` raises a `TypeError` naming `parameter_values`.
- A `str` given to `source_comment` or `output_comment` goes through the command's converter
  (`cli_common._comment_arg`, `cli_common._output_comment_arg`), so `output_comment="/*,*/"`
  gives a block comment. A value the converter rejects raises `GenesisPyError` with the
  converter's message, the setting name in place of the option, as in
  `output_comment ' ': empty/whitespace-only comment prefix`. An `output_comment` tuple with an
  empty or whitespace-only half raises
  `GenesisPyError("output_comment <tuple!r>: both OPEN and CLOSE must be non-empty")`.
- A `verilog_default_widen_form` that is not one of `run_config.WIDEN_FORMS`, the `choices` of
  `--verilog-default-widen-form`, raises
  `GenesisPyError("verilog_default_widen_form: <value!r> is not one of 'concat', 'cast'")`. A bad
  `unq_style` raises the `GenesisPyError` of `ConfigHandler`. Both are raised before any
  template runs.
- An empty `raw_dir` raises `GenesisPyError("raw_dir: empty path")`. The command reads an empty
  `--raw-dir` as `genesis_raw`.
- An empty or whitespace-only `py_import` entry raises
  `GenesisPyError("py_import: entry <entry!r> is empty")` before any template runs. The command
  leaves such an entry to `importlib`.
- `path` must be a `str` or `os.PathLike`, else
  `TypeError("path takes a str or os.PathLike, not <given>")` is raised.
- A `name` that is not a `str` raises `TypeError("name takes a str, not <given>")`. A `name`
  that is not a legal module name raises `GenesisPyError` with the message
  `name: '<name>' is not a legal module name`.

`params_global` defaults to true, `log` is `None`, and `raw_dir` defaults to a temporary directory
that is removed afterwards. A top file whose extension is not mapped gets an unlisted mapping.
`path` is used as given when it exists from the working directory, and `src_path + inc_path +
['.']` is searched only when it does not. The command's `--input` searches that list in that
order even for a path that exists.
Children are found as the command finds them, from the working directory and `src_path`.
A template file whose stem is not a Python identifier (`my-blk.vpy`) defines the module named after
its sanitised stem (`my_blk`), in `expand` and in the command alike.

Each call runs in a session with these effects:

- It holds a process-wide lock, taken without blocking. A call made while another runs, including
  one from template code, raises `GenesisPyError` with the message
  `genesispy: an API call is already running in this process`. One call runs at a time.
- A call made while a command run is active (`cache.RUN_ACTIVE` or `cache.ELABORATING` is set),
  for example from a `.cfg` file, a `--defaults` file or a template, raises `GenesisPyError` with
  the message `genesispy: a command run is active in this process` and changes no process state.
- It resets the process globals (`cache.clear_all()`) at start and end.
- It sets `sys.dont_write_bytecode` for the call and restores the previous value at the end, so
  bytecode files are not written during a call.
- A relative `py_path` entry is resolved against the working directory at the start of the
  call, so the entry that reaches `sys.path` is absolute.
- `sys.path` is restored at the end. The call's own directories are each `py_path` entry that
  was not in `sys.path` at the start, `raw_dir`, each absolute `str` entry of `sys.path` present
  at the end that was not present at the start, and each relative `str` entry present at the end,
  whether or not it was present at the start. A relative entry names a different directory after
  each `chdir`, so it is never the caller's. Such an entry is resolved against the working
  directory at the end of the call, and its `sys.path_importer_cache` entry is removed when it is
  relative.
  Other entries are ignored. A module added to `sys.modules` during the call is removed when
  its top-level package lies directly in one of those directories: the top-level module's file
  is `<dir>/<name>.py` or another single-file form, or its package directory is `<dir>/<name>/`.
  Directories match exactly, as real paths. A submodule follows its top-level package. A
  top-level package is kept whole when any of its new modules is an extension module (its
  `__file__` ends with one of `importlib.machinery.EXTENSION_SUFFIXES`), because Python cannot
  load such a module twice. Modules present at the start are never removed, and neither is a
  module under the top-level package `genesispy`, wherever it was found. The next call
  therefore imports a helper from its own directories again. A caller that keeps a reference to
  such a module from an earlier call holds a stale object: the next call imports a new copy.

Errors:

- A bad setting value (`normalise` raised `ValueError`) becomes `GenesisPyError`.
- A `GenesisPyError` from the engine propagates unchanged, and nothing is printed. For an
  `UnusedError`, the warning items of `items` are printed with `reporting.warning` first.
- A `SyntaxError` in generated code becomes `ParseError` located at the template file and line.
- Any other exception from template code keeps its type and gains a note holding the traceback
  in template file and line terms.

Private helpers: `_config(settings, *, reject)` builds the `RunConfig`, and
`_session(cfg)` is the context manager that yields a `Manager`.

## genesispy.cli_common: parameter options

Lets another program offer the parameter and search-path options of the `genesispy` command and
pass the parsed values to `expand`. The command builds its own parser from the same function, so
the two cannot differ. `genesispy.add_parameter_arguments` and `genesispy.parameter_kwargs`
reach it through the module `__getattr__` in `genesispy/__init__.py`.

```python
PARAMETER_DESTS = ("parameter", "json_cfg", "cfg", "defaults", "defaults_entry", "strict_unused",
                   "ignore_unused", "cfg_path", "src_path", "inc_path", "py_path", "py_import")

def add_parameter_arguments(parser, *, paths=None) -> None: ...
def parameter_kwargs(options: argparse.Namespace) -> dict[str, Any]: ...
```

`add_parameter_arguments` adds the 12 options of `PARAMETER_DESTS` with the spellings, `dest`,
`action`, `metavar` and help text of the command, except for `-p`. The `genesispy` command
overrides the `-p` metavar with `PATH.NAME=VALUE` and adds to its help that a bare
`NAME=VALUE` needs `--params-global`. The function keeps `NAME=VALUE`, which `expand` and
gvpy accept. The four `*_path` options and `--py-import` go
to `paths` when it is given, else to `parser`. The options carry no default, so an option the
user did not give is `None` in the parsed namespace. `--params-global`, `--extension` and the
deprecated spellings are not added. If the parser already defines one of the option strings,
`argparse` raises its usual `ArgumentError` for the conflict.

`parameter_kwargs` returns the `PARAMETER_DESTS` whose value in `options` is not `None`, as a
dict for `expand(path, **kwargs)`. A namespace that lacks a dest is treated as not given. For a
parser built with `add_parameter_arguments`, the values are the lists and strings argparse
produced. For the command's own `RunConfig` namespace (`cli.parse_args`), every list option is
returned, with `RunConfig`'s defaults (`[]`) and normalised values (`strict_unused` and
`ignore_unused` are `frozenset`s). `expand` accepts both forms.

## genesispy.run_config

The settings of one run and the one copy of their defaults. `cli.parse_args` returns a
`RunConfig`: argparse fills it as its namespace, and the parser holds no defaults of its
own for a field. It imports nothing from the engine.

```python
UNUSED_KINDS = ("overrides", "entries", "keys")
# The choices of --verilog-default-widen-form and the forms lib.verilog accepts.
WIDEN_FORMS = ("concat", "cast")

@dataclass
class RunConfig:
    # One field per parser dest, plus parameter_values (no command-line option).
    # Lists use default_factory. Defaults are the command-line defaults.
    ...
    # Internal, a class attribute and not a field: no option, no expand() setting, absent from
    # fields() and OUTPUT_ONLY. cli.parse_args sets it to each --input-list directive argument
    # (--input, --input-list, --src-path, --inc-path), joined to the directory of the real
    # listfile as the run joins it, links and ".." unresolved. Read by the cleanup of output_writer.
    listfile_named = ()

OUTPUT_ONLY: frozenset[str]   # fields whose metadata is {"output": True}

def check_module_name(flag: str, name: str) -> None:
    """Raises ValueError("<flag>: '<name>' is not a legal module name") unless name is an
    ASCII identifier that is not a keyword. normalise calls it with "--top-name", expand
    with "name"."""

def normalise(cfg: RunConfig) -> None:
    """Raises ValueError. Turns strict_unused / ignore_unused into frozensets of
    UNUSED_KINDS, checks top_name, applies system_verilog as ExtensionSpec(".vpy", ".sv")
    and parses str entries of extensions. The messages are those of the command.
    A frozenset is read as the list form, so "all" expands and an unknown kind raises."""

def fill_missing(namespace: object) -> None:
    """Sets each RunConfig field the object lacks to its default."""
```

`cli.parse_args` calls `normalise` and reports a `ValueError` through `parser.error`.

## genesispy.extensions

Input -> output extension mapping shared by `cli`, `Manager`, `parse_vpy` and `gvpy_cli`.

```python
# The built-in pairs, used when the user passes no --extension/-sv.
DEFAULT_EXTENSION_MAP: dict[str, str] = {".vpy": ".v", ".svpy": ".sv"}

class ExtensionSpec(NamedTuple):
    in_ext: str
    out_ext: str
    listed: bool = True          # False: ":nolist" suffix
    comment: str | None = None   # ":comment=PREFIX" suffix
    # The spec in --extension form, e.g. ".x=.y:nolist:comment=#".
    def __str__(self) -> str: ...

# Parse one `--extension EXT_IN=EXT_OUT[:nolist][:comment=PREFIX]` value. Both
# extensions are lowercased and gain a leading dot if missing. Everything after
# ":comment=" is the prefix, verbatim. Raises argparse.ArgumentTypeError on
# malformed input (empty prefix, unknown suffix, repeated ":nolist"), so it
# works directly as an argparse `type=`.
def parse_extension_spec(raw: str) -> ExtensionSpec: ...

# The longest of `registered` that ends the file name of `path`, case ignored,
# returned as registered, or None. The file name must be longer than the
# extension. parse_vpy, emit_module / write_module, both class factories
# (Manager, gvpy_cli._build_class_from_vpy), expand() and pyinclude() match a
# template file with it: b.x.foo under .x.foo and .foo is .x.foo, b.foo is .foo.
def match_suffix(path: str, registered: Iterable[str]) -> str | None: ...

# The extension a genesispy module name strips: the last one of `path`,
# lowercased, when it is registered, else match_suffix(path, registered).
# Manager, emit_module / write_module, expand() and the clean plan
# (output_writer._generated_py) name modules with it. gvpy names by match_suffix.
def name_suffix(path: str, registered: Iterable[str]) -> str | None: ...

# Merge user pairs over DEFAULT_EXTENSION_MAP (user entries win) and return
# the result. This is what Manager.extension_map holds. Raises ValueError
# when two pairs give the same input extension different outputs -- the
# check behind the -sv / --extension .vpy=... conflict error.
def build_extension_map(pairs: Iterable[tuple[str, str]]) -> dict[str, str]: ...

class ExtensionRegistry:
    map: dict[str, str]    # in_ext -> out_ext; mutated in place, never rebound

    # Defaults overridden by `specs`. ValueError when two specs for one
    # in_ext differ in any field; the message gives both in --extension form.
    # Manager converts it to GenesisPyError; gvpy_cli.main prints it as one
    # error line and returns 1.
    @classmethod
    def from_specs(cls, specs: Iterable[ExtensionSpec]) -> ExtensionRegistry: ...

    # Normalises both extensions as parse_extension_spec does. An identical
    # existing mapping is a no-op; any other existing mapping for in_ext
    # (default, CLI or earlier call), comment == "" and an empty or "."
    # extension raise ValueError. Its messages do not name --extension.
    def register(self, in_ext: str, out_ext: str, *, listed: bool = True,
                 comment: str | None = None) -> None: ...

    def listed(self, in_ext: str | None) -> bool: ...        # True for None or unmapped
    def comment(self, in_ext: str | None) -> str | None: ...  # None for None or unmapped

# Sorted list of accepted input extensions; the `allowed` argument threaded
# into parse_vpy / write_module.
```

## genesispy.template.emitter

```python
# Statements appended to every generated execute() after the user body:
# currently the emit_param_footer() call. _FOOTER is CLASS_BODY_TAIL plus the
# final flush, _flush_outfile(final=True). Both class factories, emit_module
# and gvpy_cli._build_class_from_vpy, append _FOOTER, so the two cannot
# drift and a gvpy child's cache entry holds its whole text.
CLASS_BODY_TAIL: str

def module_name_from_path(vpy_path: str, suffix: str | None = None) -> str:
    """The file stem with each non-identifier character replaced by ``_``, and ``_``
    before a leading digit. ``suffix`` is the extension to strip, by its length, in place
    of the last one. Raises ParseError when the result is a Python keyword."""

def write_module(
    vpy_path: str,
    output_dir: str,
    *,
    output_suffix: str = ".v",
    allowed: Iterable[str] | None = None,
    syntax: str = "genesis",
    comment: str = "//",
) -> str:
    """Forward ``syntax`` and ``comment`` to ``parse_vpy``; otherwise unchanged.

    Parses ``vpy_path``, wraps it via emit_module (with ``allowed``), writes
    ``<output_dir>/<stem>.py``, registers the line map, returns that path.
    ``<stem>`` strips the extension ``name_suffix`` gives for ``allowed``.
    """

def emit_module(
    vpy_path: str,
    parsed_body: str,
    *,
    module_name: str | None = None,
    output_suffix: str = ".v",
    allowed: Iterable[str] | None = None,
) -> str:
    """Return the Python source of a generated module file, without writing it.

    ``parsed_body`` is the column-zero output of ``parse_vpy``; it is indented
    eight spaces (class + def execute) before insertion, except the lines that
    continue a multi-line string literal (gvpy's class factory does the same), and its
    ``# line N "file.vpy"`` directives are preserved verbatim. The input
    extension is ``match_suffix(vpy_path, allowed)`` (default: the
    ``DEFAULT_EXTENSION_MAP`` keys), else the last extension. ``module_name``
    defaults to ``module_name_from_path(vpy_path, name_suffix(vpy_path, allowed))``.
    ``output_suffix`` is stamped on the class as ``_OUTPUT_SUFFIX``, which
    ``UniqueModule._flush_outfile`` and ``UniqueModule.synonym`` read at flush time.
    The lowercased input extension is stamped as ``_INPUT_EXT`` for
    ``UniqueModule._comment_style``.

    Split out from write_module so callers can compile a module without
    touching the filesystem; exercised directly by tests/test_emitter.py.
    """
```

## genesispy.template.aliases

Single source of truth for the Genesis2 bare-name alias table. Three consumers must agree: the
emitter's generated prelude, `user_config._include`'s exec namespace and the gvpy class factory
(`gvpy_cli._build_class_from_vpy`). All three are produced here, so they cannot drift.

```python
# (bare_name, UniqueModule method name) pairs for the plain forwards.
# Does NOT include the short names, `include`, `pyinclude` or `pinclude` --
# those are bound separately because they are not simple method forwards.
SIMPLE_ALIASES: tuple[tuple[str, str], ...]

# Every name a .vpy body may rely on: SIMPLE_ALIASES keys plus
# mname/iname/bname/sname, include, pyinclude, pinclude, verilog. This is the
# complete set, and the one user-guide section 7.3 enumerates.
EXPECTED_ALIAS_KEYS: frozenset[str]

# Import lines placed in the generated module's globals, after the runtime
# imports, by template/emitter._header and the gvpy class factory:
# "from genesispy.lib import verilog\n". Globals rather than execute() locals,
# so a pyinclude'd file sees them from a template body too. Modules only: a
# global is shared by every instance of the template.
MODULE_GLOBALS_SOURCE: str

# Render the local-binding prelude injected at the top of every generated
# execute() by template/emitter._header. `indent` is the leading whitespace
# for each emitted line (two levels by default). The pyinclude/pinclude lines
# it renders read globals(), which inside execute() is the generated module's
# own dict.
def alias_prelude_source(indent: str = "        ") -> str: ...

# Build the equivalent name -> callable mapping for an exec namespace, bound
# to `self_obj`. Used by user_config._include. `ns` is the namespace
# pyinclude/pinclude populate -- normally the same dict the caller merges the
# result into; omitting it binds both to a stub raising RuntimeError. Also
# binds verilog, the module MODULE_GLOBALS_SOURCE imports.
def alias_dict(self_obj: Any, ns: dict | None = None) -> dict[str, Any]: ...
```

## genesispy.template.runtime

Helpers used by generated module code:

```python
# Available in the exec namespace of generated modules
self  : UniqueModule            # the current instance

# Genesis2 short-name aliases (StrCallable: works as `mname` or `mname()`)
# Bound by both the emitter prelude AND user_config._include's exec namespace
# via genesispy.template.aliases.alias_dict / alias_prelude_source.
mname, iname, bname, sname

# Perl-compat bare-name aliases bound at the top of every execute()
# (also injected into user_config._include()'s exec namespace).
# Canonical table: genesispy.template.aliases.SIMPLE_ALIASES.
parameter, define_param, doc_param, param_range, instantiate, emit
exists_param, get_top_param, list_params
error, warning          # route to self.error / self.warning (UniqueModule.pm:2803/:2863)
get_subinst, exists_subinst, get_subinst_array
get_instance_obj, search_subinst
synonym                 # arity dispatcher:
                        #   synonym(name)      -> self.synonym(name)   (outfile mirror)
                        #   synonym(src, trgt) -> Manager.synonym_class(src, trgt)
                        #                                              (class rename, Perl semantics)
unique_inst, unique_inst_param, clone_inst, ununique_inst
generate                # dispatches via cfg_handler.unq_style
generate_unq_numeric    # alias for unique_inst
generate_unq_param      # alias for unique_inst_param
generate_base           # alias for ununique_inst
generate_w_name         # synonym_class + ununique_inst
clone                   # alias for clone_inst
register_extension      # self.register_extension
add_depend              # self.add_depend
find_file               # self.find_file
copy_side_file          # self.copy_side_file
write_side_file         # self.write_side_file
include                 # user_config._include (Perl-style //;include(...))
pyinclude               # raw-Python include into this module's own namespace
pinclude                # deprecated spelling of pyinclude; warns once
```

These are plain Python locals: a user `.vpy` may rebind them (e.g. `parameter = ...`) and standard Python
scoping wins.

`user_config._include` builds that namespace fresh for each included file -- `self`, the aliases above,
`__file__`, `__name__`, `__builtins__` -- and discards it after `exec`. The caller's `execute()` locals
are not visible to the included body, and names the body binds are not returned to the caller. `self` is
the only channel between the two. Demos pass arguments as a `self.include_params` dict; that attribute is
a user-level convention, not framework state (nothing in `src/` reads, writes, or clears it).

`pyinclude(path)` is the raw-Python counterpart, and inverts that rule: instead of a fresh
namespace it `exec`s the file into the calling code's own globals, so the file's top-level names
stay reachable exactly where the caller's own top-level names are. In a module body that is the
generated module's dict, so the names are bare-callable anywhere in that module and in no other
module; inside an `include()`'d snippet it is that snippet's namespace, so they die with it.

Nothing is seeded into the namespace -- a generated module's globals are shared by every instance
of that template, so a captured `self` would go stale as soon as elaboration nested. A helper that
needs the module takes it as an argument. For the same reason the file is re-`exec`'d once per
instantiation; `cache.INCLUDED_FILES` dedups by abspath, so `.depend` still lists it once.

Resolution order is absolute, cwd, `--py-path`, `--inc-path`, then `"."` (`Manager.py_paths` and
`Manager.inc_path`; `_GvpyManager` mirrors both). A target whose extension is in
`Manager.extension_map` is rejected with a message naming `include()`.

`pinclude` is a deprecated spelling of `pyinclude` with identical behaviour, warning once per
process. gvpy additionally binds both as instance attributes so the historical `self.pinclude(...)`
form keeps working; they resolve to the same namespace the bare names do.

The module's own API, used by the engine rather than by `.vpy` bodies:

```python
# str subclass whose __call__ returns self, so a .vpy may write either
# `mname` or `mname()`. Backing type of the four short names; do not
# replace with a bare str (user templates rely on both spellings).
class StrCallable(str):
    def __call__(self) -> "StrCallable": ...

# Generated-file path -> {generated_lineno: (source_path, source_lineno)}.
# Process-global; cleared by cache.clear_all() via clear_line_maps().
LINE_MAP: dict[str, dict[int, tuple[str, int]]]

# Scan generated Python for `# line N "path"` directives and return the
# mapping. The code line after a directive maps to N and each further one up
# to the next directive to the next source line. With tail (the source carries
# CLASS_BODY_TAIL, as the emitter's and gvpy's class sources do), after the last
# LINE_MAP_END line ("# end of template body", which CLASS_BODY_TAIL starts
# with) every line maps to the last mapped line, so a footer frame names the
# last template line. Any other line of that text is a template comment and
# maps as code. include() passes tail=False, since a snippet has no tail.
# Callers pair it with register_line_map.
def build_line_map(generated_source: str,
                   tail: bool = True) -> dict[int, tuple[str, int]]: ...

# Record a mapping under `generated_path`. Called by template.emitter
# (for written modules), user_config._include (for included .vpy files),
# and gvpy_cli (for its synthetic single-file module).
def register_line_map(generated_path: str, mapping: dict[int, tuple[str, int]]) -> None: ...

# Format `exc`'s traceback with generated-file frames rewritten back to
# .vpy positions. Falls back to the unmapped text for frames with no
# LINE_MAP entry. Used by Manager.execute and gvpy_cli.main as the
# last-resort handler for an exception from template code that is not a
# GenesisPyError, which they report by its message alone.
def remap_traceback(exc: BaseException) -> str: ...

# Drop every registered map. Called from cache.clear_all(); test-only.
def clear_line_maps() -> None: ...
```

## genesispy.user_config

Runtime context for `.vpy` bodies and `.cfg` files. Holds the module-level "which module is
elaborating right now" state that the bare-name helpers read.

```python
# Bind `manager` and `module` as the active context for the duration of the
# block. Saves and restores the previous pair, so nested include() and
# child execute() calls keep the outer context intact. Entered by
# Manager.gen_verilog (around top.execute()), by
# UniqueModule._execute_child (around each child), and by gvpy_cli.
@contextmanager
def context(manager: "Manager", module: "UniqueModule") -> Iterator[None]: ...

# Backs the bare-name `include` in .vpy bodies. Resolution: an absolute
# path, or a relative path that already exists from the cwd, is used as-is;
# otherwise Manager.find_file searches inc_path + ['.'] (NOT src_path).
# Appends the resolved path to cache.INCLUDED_FILES for the .depend list,
# registers a line map, then execs the parsed body in a FRESH namespace:
# {self, __file__, __name__, __builtins__} plus aliases.alias_dict(module).
# The caller's execute() locals are not visible to the body and names the
# body binds do not return to the caller -- `self` is the only channel.
# Reads syntax / source_comment / extension_map off the active manager, so
# an included file is parsed in the same flavour as its caller.
# Reads the snippet on every call and parses it on a miss in _INCLUDE_CODE only, so a snippet
# rewritten during the run is parsed again. Compiles once per path spelling, and the line map
# is registered once per call under that spelling, so a traceback shows the path the call gave.
def _include(path: str) -> None: ...
# (absolute resolved path, SHA-256 of the file bytes, syntax, source_comment, frozenset of
# registered extensions or None) -> {resolved spelling: (parsed source, line map, code object)}.
# Cleared by _reset_pyinclude_state, so by cache.clear_all.
_INCLUDE_CODE: dict[tuple, dict[str, tuple[str, dict[int, tuple[str, int]], CodeType]]]
```

`ConfigHandler.read_cfg` binds its own bound methods (`configure`, `get_configuration`,
`exists_configuration`, `remove_configuration`, `print_configuration`, `include` ->
`_include_dispatch`) plus `_get_top_name`, `_get_synthtop_path`, `reporting.error` and
`reporting.warning` into the `.cfg` exec namespace under those names; the `_configure` ...
proxies above are the `.vpy`-side equivalents. User-facing list: user-guide section 11.6.

```python
# pyinclude: exec a raw .py into the namespace `ns` (the calling code's globals).
def _make_pyinclude(ns: dict) -> Callable[[str], None]: ...
# Deprecated spelling of the same, warning once per process.
def _make_pinclude(ns: dict) -> Callable[[str], None]: ...
# As-is when it exists from cwd, else the first hit under py_paths + inc_path;
# ParseError (via find_file) naming every candidate otherwise.
def _resolve_pyinclude(path: str) -> str: ...
# Clears _INCLUDE_CODE, the pyinclude compiled-body cache and the pinclude warning.
# Called by cache.clear_all.
def _reset_pyinclude_state() -> None: ...
```

## genesispy.output_writer

The output tail. Every helper takes a `Manager`-shaped object, duck-typed rather than the real
class; `tests/_stubs.StubManager` is the minimal stand-in. Attributes read across the module:
`debug`, `depend_file`, `gen_raw`, `out_type`, `output_dir`, `parsed_source_files`,
`product_file`, `raw_dir`, `synth_dir`, `top`, `touched_dirs`, `verif_dir`, plus `src_path` /
`inc_path` / `cfg_path` read through `getattr` by `write_pathfile`, and `input_files`,
`cfg_files`, `json_cfg`, `py_paths`, `clean_flag`, `args.defaults` and `args.input_list` read
through `getattr` by `_dir_plan`.

`_dir_plan(manager, dirs, outputs)` is the one rule for removing a raw, synth or verif directory,
followed by `clean_outputs`, `remove_raw_dir` and `write_clean_script`. A directory is unsafe when
its `realpath` is, or is an ancestor of, a shared directory. The working directory is shared, and so
is every directory on the path an input file, a source or a search directory is named by, and the
directory it resolves to. The sources (`_run_sources`) are `parsed_source_files` and
`cache.INCLUDED_FILES` of a generating run, and under `--clean` (`clean_flag`) the prerequisites of
the `.depend` file the same flags write (`_depend_path`: `depend_file`, else
`<output_dir>/<top>.depend`), read from its one-line-per-prerequisite rules. No such file gives no
sources, and every directory is then unsafe. A source is never removed. The input files are the
`-i`, `--input-list`, `--cfg`,
`--json-cfg` and `--defaults` files, found in the order the run searches, each named by the
unnormalised hit, whose directories include those of the path the run reads (`find_file` /
`resolve_cfg_path`). Each path a listfile directive names (`RunConfig.listfile_named`) is shared in
the same way and is never removed. The search directories are `src_path`, `inc_path`, `py_paths` and
`cfg_path`. `_path_dirs` walks the path as given, made absolute against the working directory, and
follows each symlink one step at a time, so the directory that holds each link of a chain is shared
and a `..` after a symlink climbs from the link's target. A safe directory is removed whole
(`shutil.rmtree`, `rm -rf`). In an unsafe one only the files the run names are removed, never an
input file or a symlink naming one: the outputs that resolve to a regular file directly in it, the
generated `<stem>.py` files when it is the raw directory, and under `--gen-raw` the raw copies of
the outputs. `_generated_py` names one `<stem>.py` per parsed template, else per input. Under
`--clean` it takes each `.depend` prerequisite with a template extension (`match_suffix`) in place
of the parsed templates, and names its `<stem>.py` only when the first line of that file is the
emitter header `# Auto-generated from <prerequisite> -- DO NOT EDIT`, both paths compared by
`absolute_path`. The outputs are the `flush_to_disk` result for the clean script, and for `--clean`
the entries with an output extension of `<top>.vlist`, `<top>.vlist.verif` and the `--product` /
`--vf-out` lists on disk. The unsafe directory is then removed when it is empty and is not the
working directory or an ancestor of it.

```python
# Walk cache.OUTFILE_CONTENT_CACHE, place each file in synth_dir or
# verif_dir per cache.OUTFILE_TAGS (untagged -> 'verif'), filtered by
# manager.out_type. Idempotent: content equal to what is on disk is left
# untouched. Returns {'synth': [...], 'verif': [...],
# 'synth_and_verif': [...], 'ordered': [(dest_path, tag), ...],
# 'unlisted': [...]}; 'ordered' follows cache.OUTFILE_ORDER (DFS first-seen)
# and is what every list writer below iterates, so all products share one
# ordering. A file in cache.OUTFILE_UNLISTED is written to its tagged
# directory and appears only in 'unlisted', in no other key; so does a name whose
# cache.SIDE_FILES entry has listed=False. A name in cache.SIDE_FILES is
# written as given, without _canonical_filename.
def flush_to_disk(manager) -> dict[str, list]: ...

# Write <top>.vlist (every emitted file) and, when at least one verif file
# exists, <top>.vlist.verif (verif + synth_and_verif). Without one it removes
# an existing <top>.vlist.verif. <top>.vlist gets a new mtime also when its
# content is unchanged, since it is the .depend target. Always writes
# <top>.depend, whose prerequisites are manager.parsed_source_files plus
# cache.INCLUDED_FILES. With emit_vlist=False (the caller asked for
# --product/--vf-out) only .depend is written, retargeted at the named
# product file. Returns the written paths by role.
def write_file_lists(manager, written: dict, emit_vlist: bool = True) -> dict[str, str]: ...

# --product / --vf-out. For base "foo.vf" with single=False writes foo.vf
# (master), foo.synth.vf, foo.verif.vf; the extension is split with
# os.path.splitext, so an extensionless base gives foo/foo.synth/foo.verif.
# single=True (--vf-out) writes only the master. The master gets a new
# mtime also when its content is unchanged, since it is the .depend target.
# The side lists are written only when changed. Per Perl
# Manager.pm:1393-1394 synth_and_verif files appear in BOTH side lists.
def write_product_lists(manager, written: dict, base: str, single: bool = False) -> dict[str, str]: ...

# Write <output_dir>/genesispy_clean.sh (mode 0o755, absolute path
# returned): rm -rf on each safe raw/synth/verif dir, rm -f on the named
# files of each unsafe one (never rm -rf), rm -f on the file lists and
# products, rm -f on itself, then `rmdir -- DIR 2>/dev/null || true` for an
# unsafe dir that is not the working directory or an ancestor of it.
# `written` (the flush_to_disk result) names the outputs. None reads the
# lists on disk, as --clean does. Every rm and rmdir puts `--` before its
# path, so a path that starts with `-` is no option.
def write_clean_script(manager, written: dict | None = None) -> str: ...

# --path: write manager's src_path/inc_path/cfg_path and touched_dirs as
# absolute directory paths, deduped, in append order.
def write_pathfile(manager, path: str) -> str: ...

# --stdout: concatenate the Verilog cache to `stream` (default sys.stdout),
# separated by a 'genesispy:' banner in manager.output_comment style, or in
# cache.OUTFILE_COMMENT[name] for a file listed there, instead of writing files.
# A name in cache.SIDE_FILES is printed as given.
def dump_to_stdout(manager, stream: TextIO | None = None) -> None: ...

# --clean: remove the run's outputs, raw_dir included, by the rule of _dir_plan.
def clean_outputs(manager) -> None: ...

# --stdout: remove raw_dir at the end of the run, by the rule of _dir_plan.
def remove_raw_dir(manager) -> None: ...
```

## genesispy.cache

Process-wide singletons backing elaboration dedup and outfile flushing.
Reset between runs by ``clear_all()`` (test-only). Every ``UniqueModule``
instance shares this state -- the module is intentionally global to mirror
Perl's ``shared-ref`` UniqueModule.pm globals.

```python
# Dedup-signature -> elaborated instance, plus instance-name -> instance.
# Keys live in two disjoint namespaces partitioned by the `::` separator:
#   "<base>::<sha256>[::sub::<sha256>]"        pre-elaboration param key (unique_inst)
#   "<base>::post::<sha256>[::sub::<sha256>]"  post-elaboration full-param key
#   "<base>::param::<sha256>[::sub::<sha256>]" parametric form (unique_inst_param)
# The optional `::sub::` tail (unique_module._subtree_tag) folds the
# scoped-subtree override signature into the key: instances whose
# descendants carry different scoped CLI overrides get separate entries.
# unique_inst_param additionally appends `_unqN` to the emitted module
# *name* when that tail is non-empty (Perl gen_override_path_ext parity,
# UniqueModule.pm:1431).
# Plain instance identifiers (`<base>_unqN`, user synonyms) MUST NOT
# contain `::`; cache.register asserts this so a future synonym name can
# never collide with a dedup signature.
MODULE_CACHE: _JournaledDict          # _JournaledDict <: dict

# Base-class-name -> next derivative counter (drives `Foo_unq1`, `Foo_unq2`
# for unique_inst, and for unique_inst_param names on override paths).
# Namespaced keys like `<base>::ununq_tmp` number ununique_inst's temp
# re-elaborations. Advanced via cache.next_derivation. Best-effort
# contiguous; post-elaboration dedup may leave gaps when a rollback fires.
MODULE_NAME_NUM_DERIVS: Dict[str, int]

# Filename -> emitted Verilog text. Flushed by output_writer.flush_to_disk.
OUTFILE_CONTENT_CACHE: _JournaledDict # _JournaledDict <: dict

# Base-name -> {"instance": UniqueModule, "params": dict[str, Any],
# "subtree_sig": tuple}. Tracks `ununique_inst` calls; a second call with
# the same base name aliases the previous instance (identical resolved
# params and subtree signature), raises (different params), or
# re-elaborates and compares generated bodies (different subtree
# signatures; divergence raises). Global scope, not per-parent, because
# the on-disk filename is global. Mirrors Perl UnUniquifiedModules +
# does_generate_same + compare_generated_files.
UNUNIQUE_REGISTRY: _JournaledDict       # journaled; see journaled()

# Filename -> 'synth' | 'verif' | 'synth_and_verif'. Built by Manager
# before flush from a path-based DFS over the elaborated instance tree.
# Empty when synth_top is None -> output_writer treats unmapped files as
# 'verif'. Mirrors Perl Manager.pm:1330-1395.
OUTFILE_TAGS: Dict[str, str]

# Output filenames in DFS first-seen walk order, populated by Manager
# _populate_outfile_tags alongside OUTFILE_TAGS. output_writer iterates
# this order when writing all product lists so every list (vlist, vf,
# synth-side, verif-side) uses a single consistent DFS ordering.
# Cache keys absent here (test-only raw entries) follow alphabetically
# after all ordered entries. Cleared by clear_all().
OUTFILE_ORDER: List[str]

# File name -> comment style (str prefix or (open, close) tuple) for output
# files whose style differs from Manager.output_comment (those generated from
# a template whose extension has a registry comment), synonym files included.
# Cleared at the start of Manager._populate_outfile_tags and by clear_all().
OUTFILE_COMMENT: Dict[str, Any]

# Raw names of output files (synonym files included) generated from a template whose
# extension is registered unlisted. Written to disk, left out of every file list.
# Cleared at the start of Manager._populate_outfile_tags and by clear_all().
OUTFILE_UNLISTED: Set[str]

# Side file name -> {"writer": instance path of the first writer, "listed": bool}; the text is
# in OUTFILE_CONTENT_CACHE under the same name. Set by UniqueModule.write_side_file, read by
# Manager._populate_outfile_tags (promotes and unlists) and output_writer. Journaled.
# A name in an instance's _side_files but not here (its writer was rolled back) is skipped
# by Manager._populate_outfile_tags and gvpy_cli._write_side_files.
# UniqueModule._flush_outfile and UniqueModule.synonym raise when a template output takes a
# name in it.
# Cleared by clear_all().
SIDE_FILES: _JournaledDict

# Resolved paths of include()'d template files, appended by
# user_config._include and UniqueModule.add_depend. Consumed together with Manager.parsed_source_files
# by output_writer.write_file_lists as the `.depend` prerequisite list.
# Append order; deduped at read time. Cleared by clear_all().
INCLUDED_FILES: List[str]

# Default form of lib.verilog.sext/pad_low when a call passes form=None:
# "concat" or "cast". Seeded by Manager.__init__ from
# --verilog-default-widen-form, overwritten by verilog.set_widen_form.
# Reset to "concat" by clear_all().
WIDEN_FORM: str

# True while Manager.gen_verilog elaborates the top (set after the config
# is read, cleared in a finally), and while gvpy_cli._process runs one file's
# execute(). verilog.set_widen_form warns when it is set. Reset to False by
# clear_all().
ELABORATING: bool

# True for the whole of a command run: cli.main sets it around Manager(args) and mgr.execute() after
# its own clear_all(), which it skips when RUN_ACTIVE is already set (a cli.main from template code
# keeps the running elaboration's caches), Manager.execute around its own body, gvpy_cli.main around
# its run after its own clear_all(). genesispy.expand refuses while it or ELABORATING is set,
# because its reset of these globals would discard the run's state. Only run_active writes it.
# clear_all() leaves it alone, so a nested command run does not clear the outer run's flag.
# tests/conftest.py resets it to False before and after every test.
RUN_ACTIVE: bool

# Resets every global above except RUN_ACTIVE. Also clears template.runtime's
# line maps, user_config's include and pyinclude state and the reporting log tee
# (set_log_file(None)). tests/conftest.py calls it before and after every test.
def clear_all() -> None: ...
def next_derivation(base_name: str) -> int: ...
def register(unique_name: str, instance: "UniqueModule") -> None: ...
    # Re-registering the same instance is a silent no-op. Re-registering
    # a *different* instance under an existing name emits a one-line
    # stderr warning and overwrites. `::` in unique_name raises ValueError.

@contextmanager
def journaled() -> Iterator[Tuple[Dict, ...]]: ...
    # Capture first-touch writes to every dict in cache._JOURNALED
    # (MODULE_CACHE, OUTFILE_CONTENT_CACHE, UNUNIQUE_REGISTRY, SIDE_FILES) inside the
    # block. Yields one journal per dict, in that order, for rollback_journal.
    # Nests; each scope tracks its own first-touch set. Used by
    # UniqueModule.unique_inst to discard a post-key dedup hit's writes.

def rollback_journal(*journals: Dict) -> None: ...

@contextmanager
def run_active() -> Iterator[None]: ...
    # Sets RUN_ACTIVE for the block and restores the previous value in a finally,
    # so it nests.
```

Only ``__setitem__`` / ``__delitem__`` on the journaled dicts are journaled;
``.clear()`` (test-only via ``clear_all``) bypasses journaling on purpose.
No call site uses ``.update()`` / ``.pop()`` / ``.popitem()`` while a journal
is active -- add overrides on ``_JournaledDict`` if that changes.

## genesispy.hashing

```python
def sha256_param_signature(module_name: str,
                           params: dict[str, object]) -> str:
    """Canonical-JSON SHA-256 hex digest, stable across Python runs."""
# The same digest, or None when a value (at any depth) is an object with no
# content form in _canonical. With None for the keywords, unique_inst takes
# no hit and stores the module under neither key. With None only for the
# resolved parameters (an object default in the body), it takes no post-key
# hit and stores the module under the pre-key alone.
def dedup_signature(module_name: str,
                    params: dict[str, object]) -> str | None: ...
# The canonical form behind both: JSON scalars as is, lists and tuples as
# lists, dicts by str() key, a UniqueModule as its instance path and unique
# module name, an IntEnum or StrEnum member as its value, any other Enum
# member as its class qualified name and member name, Fraction and Decimal
# as type name and str(), bytes as hex, frozenset as the sorted list of its
# members' forms, range as start, stop and step. These last forms are tagged,
# so none equals a plain value. Any other object as its
# type name and repr() (or _Opaque raised under strict). A list, tuple or dict
# met again inside itself is such an object: _Opaque under strict, else the
# fixed marker {"__cycle__": "list"} (list or tuple) or {"__cycle__": "dict"}.
# Recursion stops at the back-reference, so a cycle never overflows the stack.
# A parameter nested past the recursion limit raises _Opaque under strict and
# is {"__deep__": <type name>} otherwise.
def _canonical(v: object, strict: bool = False) -> object: ...
```

## genesispy.lib.verilog

Verilog text from generation-time values. No genesispy imports; computes no width or format.
Bound in templates as the bare name `verilog` (see `genesispy.template.aliases`); user-facing
reference in user-guide section 11.7.

```python
# Raised by every function below on a value it cannot write.
class VerilogError(ValueError): ...

# Sized decimal literal: "8'sd5", "-8'sd5", "8'd5". A negative value is the
# negation of its magnitude, so the most negative value of `width` is right only
# in a self-determined context of that width. fmt "bin" or "hex" writes the
# two's-complement digits instead, "8'sb11111011", "8'shfb", "8'hff", exact in
# any context; None and "dec" are decimal. value is any real number with an
# integral value (int, bool as 0 or 1, float, Fraction, Decimal, numbers.Integral)
# and is written as that integer. width is the same without bool. Raises for a
# fractional, non-finite or non-numeric value or width, if value does not fit,
# or for another fmt.
def lit(value: object, width: object, signed: bool = True,
        fmt: str | None = None) -> str: ...

# The min or max end of a width-bit format as lit(value, width, signed, fmt):
# signed -2^(width-1) (+1 with symm) and 2^(width-1)-1, unsigned 0 and
# 2^width-1. bound is "min" or "max"; fmt is "bin" (default), "hex" or "dec",
# and None raises. fields (default True) splits signed binary digits into sign
# bit, body and symm last bit with _, the last bit at width 2 and above;
# unsigned, hex and dec ignore it. Raises for another bound, symm when
# unsigned, or a width below 1 (through lit).
def limit(bound: str, width: int, signed: bool = True, symm: bool = False,
          fmt: str = "bin", fields: bool = True) -> str: ...

# form "concat": "W({ { n {term[msb]} }, term })", or "{ { n {1'b0} }, term }"
# when not signed. msb defaults to from_w - 1. form "cast":
# "to_w'(signed'(term))", or "to_w'(unsigned'(term))" when not signed. msb is
# ignored. form=None takes get_widen_form(). Raises unless to_w > from_w >= 1,
# or for an unknown form.
# W is the signed wrapper: "signed'" when the module under elaboration has
# _OUTPUT_SUFFIX ".sv" (case-insensitive), "$signed" otherwise. The module under
# elaboration is user_config._active_module, which user_config.context binds to
# the top in Manager.gen_verilog and gvpy, to each child in
# UniqueModule._execute_child, and restores on exit, also on an error. An
# include()'d snippet runs inside its caller's context, so the including module
# decides. Outside an elaboration (no module bound, or a .cfg run) W is "$signed".
# No state is added: cache.clear_all has nothing to reset for it.
def sext(term: str, from_w: int, to_w: int, msb: int | None = None,
         signed: bool = True, form: str | None = None) -> str: ...

# form "concat": "{ term, { n {1'b0} } }", wrapped as W(...) like sext when
# signed. from_w is ignored. form "cast": "(from_w+n'(term) << n)", needs
# from_w >= 1, right only for a destination of exactly from_w + n bits. signed is
# ignored. term unchanged for n == 0 in both. form=None takes get_widen_form().
# Raises for n < 0, or for an unknown form.
def pad_low(term: str, n: int, from_w: int | None = None,
            form: str | None = None, signed: bool = False) -> str: ...

# Set cache.WIDEN_FORM, the form sext and pad_low use when called with
# form=None. Warns, then sets, when called during elaboration
# (cache.ELABORATING). Raises for a form other than "concat" or "cast".
def set_widen_form(form: str) -> None: ...

def get_widen_form() -> str: ...

# Signedness keyword plus range. `what` is a width, or any object with
# int_bits/frac/signed (range [int_bits-1:-frac], signed from the object unless
# given). pad blanks the unsigned form to the width of "signed"; col lists the
# other members of a column, and both bounds right-justify to the widest.
# A numeric width (in `what` or `col`) follows lit's rule for width. A
# non-numeric `what` without int_bits goes through int().
# Raises for a width with signed=None, a fractional, non-finite or bool width,
# or a width below 1.
def decl(what: object, signed: bool | None = None, pad: bool = True,
         col: Iterable[object] = ()) -> str: ...

# ".port (net)" lines joined by ",\n", parentheses in one column, no trailing
# newline or ");". Raises on an empty list or a port listed twice.
def port_map(ports: Sequence[tuple[str, str]], indent: int = 8) -> str: ...

# base + i zero-padded to the digits of n - 1, at least min_width. Raises for
# n < 1, i outside 0 .. n-1, or min_width < 1.
def idx(base: str, i: int, n: int, min_width: int = 1) -> str: ...

# head + an " + "-joined sum, broken after a "+" so no line passes `width`
# where avoidable; continuation lines align under the first term.
def wrap_sum(head: str, expr: str, width: int = 100) -> list[str]: ...

# terms joined by op, bisected into a balanced parenthesised tree down to
# groups of `leaf`. Raises on no terms, leaf < 1, or an op whose strip() is not
# one of + * & | ^ ^~ ~^ && ||.
def parenthesize(terms: list[str], op: str = " + ", leaf: int = 2) -> str: ...
```

## genesispy.tools.jinja2j2

Stand-alone helper, not used by the elaboration core. Ports a stock-Jinja2
template to genesispy's ``--j2`` dialect (Jinja2-style delimiters with
full-Python embedded language). Requires the optional ``jinja2`` dependency
(``pip install 'genesispy[import-j2]'``); a missing import raises a clear
error at CLI start. Uses Jinja2's own parser to handle filter pipelines
and ``is``-tests. Block openers gain a trailing ``:``;
filters and tests are translated to Python via fixed mapping tables;
``{% set N = E %}`` becomes ``{% N = PY(E) %}``; ``{% include "f" %}``
becomes ``{% include("f") %}``. Macros, blocks, ``extends``, ``import``,
``raw``, custom filters, and complex ``include`` forms are unmappable;
``--strict`` (default) errors on the first such construct,
``--best-effort`` emits ``{# TODO(genesispy-jinja2j2): ... #}`` placeholders
and warns. Top-level ``{# ... #}`` comments pass through verbatim;
comments inside ``{% %}`` / ``{{ }}`` are not preserved (Jinja2's parser
strips them).

```python
@dataclass
class Issue:
    line: int
    col: int
    reason: str

def convert(source: str, *, strict: bool = True) -> tuple[str, list[Issue]]:
    """Port `source` (stock Jinja2) to genesispy-j2.

    On strict=True, raises tools.jinja2j2._Unmappable on the first
    construct with no clean equivalent. On strict=False, emits TODO
    comments and returns collected Issue records for the caller to
    display. The companion CLI is `genesispy-jinja2j2` (entry point:
    `tools.jinja2j2.main`)."""
```
