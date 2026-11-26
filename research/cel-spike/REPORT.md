# CEL runtime spike (Phase 2 risk)

Status: research only. Worktree of benchhand-next at `4f07fad`. Everything here runs: see "Reproduce" at the end.

## Verdict

**The plan holds. `cel-expr-python` is the primary runtime and `common-expression-language` (the Rust `cel` crate, PyO3) is the fallback, both behind one adapter.** Three things in the plan need to change.

1. **Only the primary can type-check at load.** `cel-expr-python` rejected every wrong field and wrong type in the suite at compile time. The Rust fallback has no checker. The adapter gives it a field-path check (undeclared variable, undefined field, and a result type where it can be inferred). It does not check operand types: `c.status == 1` compiles and quietly evaluates to `false`. So the plan's line "the conformance suite runs the same expressions on both" needs a second rule: **the load-time gate always runs on the primary, even when the fallback is the runtime in use.** The fallback is for execution only.
2. **Types come from JSON Schema, not from protobuf.** The primary only checks fields against protobuf descriptors. The pipeline that works is the published JSON Schema, then descriptors built in Python, then the CEL environment (route B below). Generating `.proto` from TypeSpec with `@typespec/protobuf` 0.88.0 (route A) also works and gives the same checks. It costs a `@field(n)` number on every property, and it refuses the string unions (`"pass" | "fail"`) that the contracts use for every enum. ADR-0017 already rejected protobuf as a contract source, and route A would bring it back in as a second one.
3. **`protobuf` becomes a runtime dependency.** `cel-expr-python` 0.1.4 declares no dependencies, but typed environments need `google.protobuf`. Pin it.

Where the primary is weaker than the plan assumes, and the adapter or the authoring rules must cover it:

- It returns evaluation errors as values, not as exceptions. The adapter converts them.
- Its checker is strict: `1 == 1.0` and `n > d` (int against double) are compile errors. This is the CEL checker rule, and the Rust fallback accepts these.
- Reading an absent optional field returns the protobuf default instead of raising. `part.note == ""` is `true` when `note` is absent. Rules must guard with `has()`.

## 1. Candidates

`challenge_lib_facts` is not in this worker's toolset. `facts.py` collects the same facts from PyPI JSON, pypistats.org and the OSV API; its output is `facts.json`. OSV has zero advisories for every package, but it only indexes the PyPI package names, so it cannot show advisories against the C++ or Rust cores. Wheel coverage is from the PyPI file lists, then confirmed by running the suite on macOS arm64 (CPython 3.11, 3.13, 3.14) and in Linux containers (arm64 and amd64, CPython 3.13). Windows and macOS x86_64 wheels exist but were not run.

| Package | Version | Core | Licence | Releases | Downloads / month | Wheels: mac arm64, Linux x86_64, Linux aarch64, Windows, CPython 3.11 to 3.14 | Typed check | Verdict |
|---|---|---|---|---|---|---|---|---|
| `cel-expr-python` | 0.1.4 | Google cel-cpp | Apache-2.0 | 4, 2026-02 to 2026-11 | 1,476,800 | all four, all four versions; wheels only, no sdist; Linux needs glibc 2.28 | full (protobuf descriptors) | **primary** |
| `common-expression-language` | 0.10.0 | Rust `cel` crate | Apache-2.0 | 16, 2024-04 to 2026-09 | 464,573 | all four, all four versions (plus 3.14t, 3.15, armv7, s390x, ppc64le); sdist | none | **fallback** |
| `cel-python` (cloud-custodian) | 0.5.0 | pure Python (lark) | Apache-2.0 (GitHub; the PyPI metadata field is empty) | 10, 2021-05 to 2026-01 | 11,100,415 | one `py3-none-any` wheel | none | rejected: 117/142, about 12x slower than the Rust binding, old equality rules, a crash on `map(x, cond, f)` |
| `cel-bind` | 0.8.4 | cel-cpp (third-party) | MIT | 18, 2025-05 to 2025-12 | 2,239 | mac arm64 and Linux x86_64 only | full | rejected: no Linux aarch64 or Windows wheels; its GitHub repo (`getenter/cel-python`) returns 404 |
| `python-cel` | 0.1.1 | Rust `cel` crate | MIT | 2, 2025-03 | 65 | one `manylinux_2_34_x86_64` wheel; does not install on macOS | none | rejected |
| `mimicel` | 0.0.1 | pure Python (ANTLR) | Apache-2.0 | 2, 2025-06 | 98 | wheel installs; import fails (needs the undeclared `cel.expr` protos) | n/a | rejected |
| `gresb-cel-python` | 0.0.3 | pure Python (ANTLR) | GPL-3.0 | 2, 2024-09 to 2025-01 | 21 | one wheel | none | rejected: stale, not run |
| `celq` | 0.8.0 | Rust | not stated | 18 | 891 | all | n/a | CLI only, no Python API |
| `harnessweaver-cel` | 0.1.1 | wraps `cel-python` | Apache-2.0 | 1 | 142 | n/a | n/a | a plugin, not a runtime |

Not on PyPI or not a CEL API: `Kludex/cel` (Zig, experimental, no published wheels), `protovalidate` 2.1.0 (embeds CEL for protobuf validation, exposes no general CEL API).

Licences: Apache-2.0 and MIT are compatible with AGPL-3.0 distribution (Apache-2.0 into GPLv3/AGPLv3 is the one-way direction that works). GPL-3.0 would also combine under AGPL-3.0 §13. No candidate is blocked on licence.

Maintenance: `cel-expr-python` is at `github.com/cel-expr/cel-python` under the CEL organisation (cel.dev), with Google-authored commits on 2026-11-10 and 2026-11-11. It is young (0.1.x, four releases in nine months) but the busiest of the C++/Rust pair. The Rust binding has 16 releases, 43 GitHub stars, and one author with 64 of its 69 commits.

Sizes: the `cel-expr-python` cp313 wheels are 9.5 to 19.5 MB; the Rust binding's are 1.5 to 1.8 MB. Import time (cumulative, this machine): 108 ms and 234 ms.

## 2. Typed checking

| Runtime | Can it check at load? | How types are declared |
|---|---|---|
| `cel-expr-python` | **Yes, fully.** Undeclared names, undefined fields, operand types and the result type (`Expression.return_type()`). | Protobuf descriptors in a `DescriptorPool`; variables declared as `cel.Type("pkg.Message")`, `cel.Type.List(...)`, `cel.Type.Map(...)`. Plain scalars and `DYN` need no descriptors. A map or a `DYN` variable is not field-checked, so descriptors are required. |
| `common-expression-language` | **No.** `compile()` parses only. `Program.references()` lists root names, and it wrongly includes macro loop variables. | None. |
| `cel-python` | **No.** | None. |

The adapter gives the two runtimes with no checker a field-path check (`schema_types.ShapeChecker`). It reuses cel-python's lark parser to get a tree, then follows selects, indexes, list macros and ternaries against the schema-derived types. It catches the plan's `fast_checks` typo, a typo inside a macro body, a typo inside `has()`, and an undeclared variable. It infers a result type for select chains, comparisons, `&&`, `||` and `size()`. Everything else is `dyn`, so operand types are not checked. This costs about 0.5 ms per expression (cel-python's parser) and means the fallback depends on cel-python as well.

### The pipeline: contracts to CEL types

```
contracts/*.tsp ──tsp compile──▶ published *.schema.json     (ADR-0017, committed; each gate/rule scope is one schema
                                                              whose properties are the activation variables)
        └─ schema_types.load_scope ──▶ TypeSet                (messages + variable types; JSON Schema → CEL types)
              ├─ build_file_descriptor ──▶ DescriptorPool ──▶ cel.NewEnv(variables=…)     [cel-expr-python]
              └─ ShapeChecker over the cel-python parse tree                              [fallbacks]
```

Mapping rules, all tested against the 24 published schemas in `packages/benchhand-contracts` (all 24 build into a descriptor pool):

- `string`, `integer`, `number`, `boolean` map to `string`, `int` (int64), `double`, `bool`. `format: date-time` stays `string`; expressions call `timestamp(x)`.
- An `enum` or a `const` becomes `string`. Expressions compare with `== "pass"`, which is how the plan writes them. A protobuf enum would be an int and `c.status == "pass"` would fail to compile.
- An object becomes a message. Every scalar field is `optional`, so `has(x.f)` reports whether the JSON key was present, not whether it is non-zero.
- `additionalProperties` with a schema becomes `map<string, V>`; an open object, `unknown`, and a mixed union become `google.protobuf.Value` (CEL `dyn`).
- A `oneOf` or `anyOf` of objects is merged into one message with all variant fields. Protobuf has no tagged union (ADR-0017 records the same limit). Across the 24 published schemas this happens 30 times, and 35 mixed unions fall back to `dyn`. A field that exists on only one variant therefore compiles against the merged message, so tagged unions are checked more loosely than plain objects. If a flow rule needs an exact check on a variant, give the activation a plain model for it.
- A `$ref` resolves relative to the file that holds it; `allOf` merges properties.

The two routes compared on the same TypeSpec source (`typespec/main.tsp`, built by `typespec/build.sh`; outputs committed under `typespec/out/`):

| Check | Route B: JSON Schema to descriptors (Python) | Route A: TypeSpec to `.proto` to `protoc` |
|---|---|---|
| `version.fast_checks.all(c, c.status == "pass")` | compiles | compiles |
| `version.fast_check…` (the plan's typo) | `undefined field 'fast_check' not found in struct 'Version'` | same |
| `c.statuz` inside the macro | `undefined field 'statuz'` | same |
| `c.status == 1` | `no matching overload for '_==_' (string, int)` | same |
| field names and repeated flags of the leaf messages | equal | equal |

On the real `policy.schema.json` as a scope, `gates.parts.modee` fails as an undefined field and `defualt` fails as undeclared, both at compile time.

Route A needs three changes to the TypeSpec source: a `@field(n)` number on every property, the string unions rewritten as `string` (the emitter rejects an anonymous union field; `typespec/out/union-error.txt` has the three diagnostics), and `@package`. `@typespec/protobuf` 0.88.0 itself works with `@typespec/compiler` 1.18.0. Route B reads the schemas that CI already publishes and validates, so it has no second source. Choose route B.

One conversion detail to keep: ints inside a free-form object survive as ints. `anything.n + 1` works, and 9007199254740993 compares equal. A `google.protobuf.Value` holds only doubles, but the binding turns whole numbers back into CEL ints.

## 3. Conformance

The suite is data: `suite/cases.yaml` (142 cases), `suite/activations.yaml`, and the activation types in `typespec/`. Each case has an expression, an activation, and an expected value, runtime error or compile error. Expectations follow the CEL spec, with two marked `note:` where the case records a design choice.

Result on `cel-expr-python` 0.1.4, `common-expression-language` 0.10.0 and `cel-python` 0.5.0, the same totals on CPython 3.11, 3.13 and 3.14 (macOS arm64) and on 3.13 in Linux arm64 and amd64 containers:

| group (cases) | cel-expr-python | common-expression-language | cel-python |
|---|---|---|---|
| plan examples (10) | 10 | 10 | 10 |
| plan rule lists (7) | 7 | 7 | 7 |
| wrong field / wrong type / result type / syntax (18) | 18 | 12 | 12 |
| macros (13) | 13 | 13 | 12 |
| `has()` (8) | 8 | 8 | 8 |
| missing fields (5) | 4 | 5 | 5 |
| null (4) | 4 | 4 | 3 |
| int and double (25) | 21 | 22 | 18 |
| strings (10) | 10 | 9 | 10 |
| string, math extensions (10) | 10 | 10 | 0 |
| lists, maps, `in` (10) | 10 | 10 | 10 |
| operators (7) | 7 | 7 | 7 |
| timestamps, durations (15) | 15 | 14 | 15 |
| **total (142)** | **137** | **131** | **117** |

The plan's examples (PROVISIONAL, APPROVED, the void_scope, the two first-match lists with no-match as UNKNOWN, and a wrong field in a rule list) pass on all three. The fallback's results use the adapter's shape check; without it the compile row would be 3 of 18.

### Differences between the two finalists

The adapter has to hide, or the authoring rules have to rule out, each of these.

| # | Case | `cel-expr-python` (primary) | `common-expression-language` (fallback) | How handled |
|---|---|---|---|---|
| 1 | `c.status == 1`, `policy.mode + 1`, `answer.present && 1`, `n.all(...)`, `s.startsWith(5)` (5 cases) | compile error | `+`, `&&`, macro and method cases fail only at eval; `c.status == 1` evaluates to `false` with no error | load gate runs on the primary |
| 2 | `frobnicate(x)` | compile error | fails at eval | same |
| 3 | `1 == 1.0`, `1 < 1.5`, `n > d`, `1 in [1.0]` | **compile error** (CEL checker: no overload for int against double) | evaluates (`true`) | author for the strict checker; fallback accepts a superset |
| 4 | `1 + 1.0`, `n + d`, `part.count + part.mass_g` | compile error | eval error | same |
| 5 | `part.note == ""` with `note` absent | **`true`** (protobuf default) | eval error (`no such key`) | rules guard with `has()`; documented, not hidden |
| 6 | `size("héllo😀")` | 6 | **10** (UTF-8 bytes; a bug in the Rust crate) | fallback is wrong; report upstream or forbid `size()` on non-ASCII text |
| 7 | `timestamp(t).getHours("America/New_York")` | 7 | undefined function | rules do not use the timezone argument |
| 8 | evaluation errors | returned as a value of type `ERROR`, not raised | raised | adapter checks `Value.type()` and raises `EvalError` |
| 9 | string and math extensions (`lowerAscii`, `split`, `math.greatest`, ...) | load `ext_strings`, `ext_math`, `ext_lists`, `ext_optional` | call `cel.stdlib.add_stdlib_to_context`, which registers Python callbacks (uint and sub-microsecond durations are lossy) | adapter loads both; rules use only functions both provide |
| 10 | `type(x) == int`, `has()`, macros, `in`, timestamps, durations, null equality, `&&`/`||` error absorption | pass | pass | no difference |

`cel-python` fails 25 cases. Beyond the missing checker and the missing extensions, it uses older equality rules (`1 == 1.0` and `anything.n == null` raise instead of returning `true` and `false`), `answer.present && 1` returns `1`, and `ns.map(x, x > 2, x * 10)` crashes with `ValueError`.

The error classes the adapter exposes are a small closed set: `CompileError.code` is `syntax | undeclared | field | type | result_type`, `EvalError.code` is `no_such_key | no_such_overload | div_zero | overflow | index | other`. The classification is a regex table over native messages. The suite exercises the compile codes on all runtimes, so a native message change shows up as a failing case.

## 4. Performance

50 first-match rules, each reading six fields and a `tags.exists(...)` macro, evaluated against 200 parts in order, with the last rule always matching (9,522 evaluations in total). Best of five, CPython 3.13 on macOS arm64 (Apple silicon). Order of magnitude only.

| Runtime | Compile 50 rules | Per rule | 200 parts, first match (9,522 evals) | Per eval | Activation conversion (200 parts) |
|---|---|---|---|---|---|
| `cel-expr-python` | 2.3 ms | 0.05 ms | 38 ms | 4 µs | 4.9 ms |
| `common-expression-language` | 26.8 ms (2.4 ms without the shape check) | 0.54 ms | 224 ms | 24 µs | 0.1 ms |
| `cel-python` | 27 ms | 0.53 ms | about 2.6 s | about 275 µs | 7 ms |

Load takes milliseconds on either finalist. A flow check over 200 parts takes tens of milliseconds, which is small next to the CAD jobs the plan describes. The conversion of a JSON-shaped activation to protobuf messages is the only extra cost on the primary, and it stays under 5 ms for 200 parts when the adapter builds one activation per part with `bind()`; without `bind()` it would be paid on every rule.

## 5. The adapter

`adapter.py`, about 300 lines, three backends:

```python
types = load_scope(schema_file)  # contracts -> TypeSet; one scope = one activation schema
program = runtime.compile(expr, types, returns="bool")  # raises CompileError at load
value = runtime.eval(program, {"version": {...}})  # raises EvalError; values are plain Python
bound = runtime.bind(types, activation)  # optional: convert once, eval many programs
```

- Values cross as `None | bool | int | float | str | bytes | list | dict | datetime | timedelta`. The harness compares with type tags, so `1` and `1.0` differ.
- `Runtime.checks_types` reports what `compile()` proves: `"full"` (primary) or `"fields"` (fallbacks).
- `adapter_demo.py` runs one expression set on both finalists. Both accept the PROVISIONAL and APPROVED requirements and evaluate them to `True`. Both reject `version.fast_check` at load with `undefined field 'fast_check' not found in struct 'Version'` (`results/demo.txt`).
- The three backends are separate classes with no shared state. A fourth runtime means one more class and one more run of the suite.

## 6. Risks

1. **The primary is young.** 0.1.x, four releases. A Google-authored repo, but the public Python API (`cel.NewEnv`, `Expression`, `Value`) can still change. Mitigation: the adapter is the only importer, the version is pinned, and the suite runs in CI on every bump.
2. **The fallback cannot guarantee load-time safety.** Its shape check is partial (risk 1 in the difference table). If the primary is unavailable for a platform, the product starts with a weaker load gate. All four platforms have wheels as of this run, so this is a contingency, not a current state.
3. **The Rust fallback has a real bug** (`size` counts bytes) and lacks `getHours(tz)`. It has a single main author. Both are listed in the conformance table so they surface in CI.
4. **Semantics differ in the primary's favour in only one direction.** Strict checker rules (difference 3) mean an expression written on the fallback may not compile on the primary. Rule authors get the primary's errors at load; CI runs the load gate on the primary only.
5. **Absent-field reads differ (difference 5).** On the primary a protobuf default can hide a missing field. Either require `has()` in rules (a lint over the CEL parse tree is cheap) or make every optional field of an activation `required` where the flow guarantees it.
6. **Protobuf comes in as a dependency**: `protobuf` 7.36.2 pinned here; its wheels and the `cel-expr-python` native module must agree. They did on all runs.
7. **Tagged unions check loosely** (30 merges, 35 `dyn` fallbacks across the published schemas). The flow, policy and envelope contracts from the parallel lane should keep activation types free of tagged unions where an exact field check matters.
8. **Not verified:**
   - thread safety and memory behaviour of `cel-expr-python` (the README describes an `Arena` for memory);
   - Windows and macOS x86_64 runs (wheels exist);
   - behaviour on the real flow, policy and envelope contracts (this spike used its own activation types);
   - a `cel-expr-python` sdist build. There is none, so a platform without a wheel cannot install it.

## 7. Open questions for the owner

1. Accept that the load gate runs on the primary only, and the fallback executes? If not, the alternative is to build the fallback's checker into a full type checker, which is a project, not an adapter.
2. Absent optional fields: require `has()` in rules (and lint for it), or make the adapter reject activations that omit a declared field?
3. Heterogeneous numeric comparison (`n > d`): keep the strict CEL rule, or add `double()`/`int()` conversions as the authoring convention? The report assumes the strict rule.
4. ADR-0017 already says the CEL type declarations come from the published JSON Schema, which is route B. Confirm that, and record `protobuf` as a runtime dependency of the primary in the plan's section 5. ADR-0014 needs no change.
5. Report the byte-counting `size` and the missing timezone `getHours` to the Rust binding's maintainer, or forbid those functions in rules?

## Reproduce

All commands run from `research/cel-spike/`. Versions are pinned in the PEP 723 header of `harness.py` (and `adapter_demo.py`, `facts.py`), and in `typespec/package.json` plus its lockfile.

```
uv run harness.py all            # conformance, bench, types; also: conformance | bench | types
uv run adapter_demo.py           # the adapter on both finalists
uv run facts.py                  # candidate facts into facts.json
typespec/build.sh                # TypeSpec to JSON Schema and .proto (needs pnpm)
./platform-check.sh --context colima   # the suite in Linux arm64 and amd64 containers
```

Layout: `adapter.py` (interface and three backends), `schema_types.py` (contracts to CEL types, descriptor builder, shape checker), `types_check.py` (route A against route B, sweep of the published schemas), `suite/` (cases and activations), `typespec/` (activation types and their outputs), `results/` (`conformance.json` with every case and runtime, `bench.json`, `run.md`, `demo.txt`), `facts.json`.
