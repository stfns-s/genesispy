# genesispy -- incompatibilities with genesis2

Behaviour differences between genesispy and Perl Genesis2 that affect output
or runtime semantics. Cosmetic changes from the Perl-to-Python port (`//;`
body language, `.vp`/`.svp` -> `.vpy`/`.svpy`, `.cfg` under `exec()` instead
of `eval`, GNU-style CLI flags, new flags such as `--extension`,
`--out-type`, `--synth-dir`, `--verif-dir`) are covered in the user's guide
and omitted here.

## 1. Unique-module hash is not bit-equal to Genesis2

**Where:** `hashing.py`

genesispy canonicalises the parameter dict to JSON (sorted keys, fixed encoding) and hashes it with SHA-256.
Genesis2 used Perl `Data::Dumper` output hashed with `Digest::SHA`.

The SHA-256 is used as a cache key, not as a visible name component.
Generated unique-module names differ in format between the two implementations:

- `unique_inst` (numeric style): `Foo_unq1`, `Foo_unq2`, ...
- `unique_inst_param` (param style): `Foo_KEY_VAL[_KEY_VAL...]`; non-word values use a short-digest
  pair (`KEY_<8hexchars>`); on scoped-override paths a `_unqN` counter is appended.

These differ from the Perl `Foo_<sha>` format, which propagates to filenames, instance names, and the
module list. The parity test suite handles this with a name-normaliser that maps Perl uniques to Python
uniques by structural position before diffing the emitted Verilog.

## 2. XML configs are no longer accepted by the core CLI

**Where:** `tools/xml_json.py`, `bin/genesispy-xml2json`, `bin/genesispy-json2xml`

genesispy core is JSON-only. The `--xml`/`--xmlout` CLI flags are removed; `xml_io.py` is gone. Legacy
Genesis2 XML configs convert via the standalone helpers:

```sh
genesispy-xml2json in.xml out.json
genesispy-json2xml in.json out.xml   # Genesis2-readable; restores the item wrappers
```

The helper preserves the explicit `force_list` set (`Parameter`, `ParameterItem`, `SubInstanceItem`,
`ArrayItem`, `HashItem`, `List`, and siblings) for XML::Simple compatibility. An XML file using a *new* plural
key not in `force_list` will translate to a scalar dict even when it appears multiple times; adding such a key
requires editing `tools/xml_json.py:DEFAULT_FORCE_LIST`.

`genesispy-xml2json` drops a wrapper element that is a node's only child. `genesispy-json2xml` restores
it only for the `HierarchyTop` keys in `tools/xml_json.py:_PLURAL_WRAPPERS` (`Parameters`,
`ImmutableParameters`, `SubInstances`, `Range`); any other collapsed list comes back as repeated sibling
elements.

## 3. Post-elaboration dedup collapses byte-identical uniques

**Where:** `unique_module.py:unique_inst`

genesispy collapses two `unique_inst` calls when their *resolved* parameter dicts (after `execute()` runs)
match, even if their explicit overrides differ -- e.g. `unique_inst(Foo)` and `unique_inst(Foo, N=8)` when
`Foo`'s body itself sets `parameter('N', 8)`. Perl Genesis2 had no equivalent post-elaboration dedup and
would emit both as separate unique modules even though the bodies are byte-identical.

The mechanics (two-stage pre-key/post-key cache, scoped-subtree signature, journaled rollback of the
discarded child's cache writes) live in [code-structure.md](./code-structure.md) section 5.

The parity test suite compares emitted Verilog as a *set* of files rather than a multiset, so the extra Perl
duplicates do not register as a parity failure.

## 4. `--json-out` sibling-file names

**Where:** `config_handler.py:write_json`

Perl emits `FILE`, `small_<basename>`, `tiny_<basename>` (underscore prefix). genesispy emits
`FILE`, `<stem>-small<ext>`, `<stem>-tiny<ext>` (suffix on the stem). Content differences: genesispy
lists every parameter the template declares, where Perl leaves out those it never read, and Perl
also files a parameter whose value contains itself under `ImmutableParameters`, with the text
`Recursive Declaration` in place of the repeated part (`ConfigHandler.pm:683-724`, `765-769`).
genesispy rejects such a value, and any other value JSON cannot hold, and writes none of the
three files. On read, Perl resolves an `InstancePath`, as an item's value or inside an array or
hash, to the instance object (`ConfigHandler.pm:1083`, `1151`, `1185`). genesispy ignores such an
entry: the parameter keeps the value the template or a higher source gives it.

Each node also carries `TemplateName`, which Genesis2 ignores in an XML config, and a forced item
may carry `InputSource`. `genesispy-json2xml` drops the latter, since Genesis2 discards `Range` and
`Doc` and then rejects any item key besides `Name` and one value key (`ConfigHandler.pm:901-906`).

## 5. Command-line overrides: bare names, typed values, unused overrides warn

**Where:** `config_handler.py:_init_cmdln_from_manager`, `report_unused`,
`_scalars.py:coerce_scalar`

- A bare `-p NAME=VALUE`, accepted under `--params-global` and by gvpy, and an unused override,
  which warns where Genesis2 dies, follow [user guide](./user-guide.md) section 6.3.
- A `-p` value is typed: `true` or `false` in any case becomes a bool, an optional sign and
  digits an int, and text with `.`, `e` or `E` that Python's `float()` accepts a float. Blanks
  around such a value are stripped. Any other text stays a string. Genesis2 keeps every value as
  the string typed (`ConfigHandler.pm:355-374`), so a value used as text changes: `010` becomes
  `10`, `+5` becomes `5`, `1e3` becomes `1000.0` and `TRUE` becomes `True`. User guide section
  9.3 states the rule.

## 6. Parameter footer on by default

**Where:** `UniqueModule.emit_param_footer`, `cli.py`, `gvpy_cli.py`

genesispy appends a comment block after each generated module that has parameters, listing every
resolved parameter with its value and source. Genesis2 emits no such block, so the Verilog differs
from a Genesis2 run by these trailing comments. `--no-param-footer` removes the block
([user guide](./user-guide.md) section 9.4).

## 7. A deduplicated instance has the sub-instances of its source

**Where:** `unique_module.py:_new_as_clone`, `unique_module.py:unique_inst`

On a dedup hit genesispy returns a clone of the cached instance, which shares the source's
sub-instance dict. `get_subinst`, `exists_subinst`, `get_subinst_array`, `get_instance_obj` and
`search_subinst` therefore find the source's children through it, and those children report the
source's instance path. On a `ModuleCache` hit Genesis2 returns the instance from `new_as_son`
without running `execute` (`UniqueModule.pm:1224-1239`). That instance starts with an empty
`SubInstance_InstanceObj` (`UniqueModule.pm:242`), so `get_subinst('x')` on it fails. A
`clone_inst` clone shares the source's lists in both engines (`UniqueModule.pm:306-317`).
