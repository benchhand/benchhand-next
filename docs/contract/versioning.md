# Contract versioning and generated code

Decision: [ADR-0017](../adr/0017-contracts.md). The TypeSpec files under `contracts/` are the only source of message and record shapes. They compile to the published JSON Schema 2020-12 contracts, everything else is generated from those, and all of it is checked in CI.

## Generated outputs

`just contracts` compiles `contracts/main.tsp` with `tsp compile --warn-as-error` into one JSON Schema bundle, an unpublished intermediate. `tools/gen/contracts_gen/normalise.py` splits it into one published schema per contract and writes the emitter's idioms in plain form, for example `unevaluatedProperties` as `additionalProperties`. Every other output below is generated from the published schemas. A new `.tsp` file imported by `main.tsp` is picked up without a change to the generator. Everything is generated into a scratch directory first, and each output directory is then replaced as a whole, so the outputs of a deleted schema disappear too and a failed run leaves the previous outputs in place. Each generated file except the published schemas names its source and says that it must not be edited. A published schema carries only its `$id`, which names its source: `<dir>/<name>.schema.json` comes from `contracts/<dir>/<name>.tsp`.

| Output | Location | Tool |
|---|---|---|
| pydantic v2 models, one module per schema | `packages/benchhand-contracts/src/benchhand_contracts/models/` | datamodel-code-generator, pinned in `pyproject.toml` |
| Published schemas, also read by the runtime validator | `benchhand_contracts/schemas/<path>.schema.json` | `@typespec/json-schema` with sealed objects, then `tools/gen/contracts_gen/normalise.py` |
| Conformance fixtures | `benchhand_contracts/examples/<path>.examples.json` | `tools/gen/contracts_gen/examples.py` |
| Tool registry: each tool's `x-tool` descriptor and `x-tool-payload` contract, lifted out of its input schema | `benchhand_contracts/tools/registry.json` | `tools/gen/contracts_gen/tools.py` |
| TypeScript types | `ui/shared/contracts/<path>.ts` | json-schema-to-typescript, pinned in `ui/shared/package.json` |
| Ajv standalone validators | `ui/shared/contracts/<path>.validate.js` and `.validate.d.ts` | Ajv, pinned in `ui/shared/package.json` |
| Reference pages | `docs/contract/generated/` | `tools/gen/contracts_gen/docs.py` |

The Python runtime validator is `benchhand_contracts.validate(schema_id, instance)`. The schema id is a contract's `$id`, or a `$id` with a JSON pointer fragment such as `#/$defs/InitializeParams`. A mismatch raises `ContractViolation`, which carries `pointer` (the JSON pointer to the bad value) and `schema_path` (where the failing keyword is, after every `$ref`: the `$id` of the contract that holds it and a JSON pointer, such as `…/record/common.schema.json#/$defs/revision/pattern`). `benchhand_contracts.violations(schema_id, instance)` returns every `ContractViolation` instead, the one `validate` raises first. An unknown id raises `UnknownSchemaError`. The Python and the TypeScript validators agree on every instance: `format` is an annotation on both sides, `pattern` is an ECMAScript regular expression on both sides (Python uses `regress`, so `$` never matches before a trailing newline), and NaN and Infinity are rejected wherever they appear. So is a string or an object key that holds a lone surrogate, in every contract, because I-JSON (RFC 7493) forbids one. That refusal alone doesn't promise a canonical form. RFC 8785 also refuses an integer outside the range a double holds exactly, and a contract with an open value, such as `ReRunCall.arguments`, can hold one. The canonical form is promised for `JobHandle` only, whose field bounds leave no such value ([the job contract](jobs.md#the-handles-budget)). No schema keyword states the rule: pydantic's Rust regex engine can't read a surrogate in a pattern, so the portable dialect can't refuse one. It is a rule of the validation boundary instead. `violations` reports it as the only violation, with an empty `schema_path` and the message `i-json`, and a wrapper's `ContractRefusal` names the rule `i-json`. Each generated Ajv validator checks it before Ajv runs, and reports the keyword `i-json` at the same `instancePath`, under the caller's `instancePath` when Ajv is given one. Both scans keep their own stack, so a valid instance of any depth can't exhaust the call stack. The rule changes no schema, so no contract's version moves. Before it, the Python validator raised `UnicodeEncodeError` on such a string in a patterned field, and Ajv accepted one.

The models of the published `<dir>/<name>.schema.json` (source `contracts/<dir>/<name>.tsp`) are in `benchhand_contracts.models.<dir>.<name>_schema`, with `-` in a path becoming `_`, for example `benchhand_contracts.models.provider.protocol_schema`. `benchhand_contracts.Finding` is the model of `common/finding.schema.json`. The schemas and fixtures are package data, so an installed `benchhand-contracts` wheel validates without a checkout of this repository.

Rules for contract authors (`contracts/main.tsp` lists the TypeSpec conventions):

- Each `.tsp` file is one published contract. Its root declaration has the contract's `@id`, for example `…/contracts/record/part.schema.json`, and an `x-version` (semver). The namespace's `@baseUri`, `…/contracts/record/part/`, holds its `$defs`. The normaliser refuses a contract without a root, so each published document schema validates its document at the root. `record/common` and `record/drawing` are libraries of `$defs`, with a root that accepts anything.
- A published `$ref` to another file is relative to the referring file, for example `protocol.schema.json#/$defs/HookKind`. A `$ref` written by hand in an `@extension` value takes that form too, and generation fails if it doesn't resolve. The generator refuses absolute `$ref` URIs, because the tools would fetch them over the network.
- Every `examples` entry must validate against its schema, wherever the `examples` block is: at the root, in a `$defs` entry or in a nested subschema. The generator fails on one that doesn't.
- Every object shape in `provider/protocol.schema.json` has `examples`, so each message shape has conformance fixtures. A test enforces it.
- A `pattern` (and a `patternProperties` key) is written in the portable dialect, which means the same in ECMAScript with the `u` flag (Ajv, and `regress` in the Python validator) and in the Rust regex engine that pydantic uses for the generated models. The dialect is literal characters, `^`, `$`, `|`, groups `( )` and `(?: )`, the quantifiers `*`, `+`, `?` and `{n}`, `{n,}`, `{n,m}`, bracket classes with ranges, and the escapes `\n`, `\r`, `\t`, `\f`, `\v`, `\uXXXX` and a backslash before one of `^$\.*+?()[]{}|/` (or `-` inside a class). Anything else is refused, because the engines read it differently: `\d`, `\w`, `\s` and `\b` and their negations differ on non-ASCII text, `.` stops at different line breaks, and a lookaround makes pydantic check that model's patterns with Python's `re`, whose `$` also matches before a trailing newline. Write a class out instead, such as ECMAScript's whitespace set for `\s`, and state a rule that needs a lookahead as a sibling `not: {"pattern": ...}`. The generated models leave `not` out, so they never refuse a value the schema accepts. `tests/test_contracts.py` enforces the dialect.

## Conformance fixtures

Each `examples` block at a schema root or in a `$defs` entry becomes one case in the fixture file. The case's `schema_id` is the contract `$id`, with `#/$defs/<name>` for a definition. `valid` holds the examples as written. `invalid` holds variants of them, each with one mutation applied:

- `remove-property`: the first top-level property whose removal the schema rejects.
- `add-unknown-property`: an extra `x-conformance-unknown` property, when the schema rejects it.
- `wrong-type`: the first top-level value, or else the whole instance, replaced by a value of another JSON type.

A variant is kept only if the schema rejects it, so every `invalid` entry is known to be invalid. Each entry records the index of its source example, the mutation and the JSON pointer of the changed location. A case whose schema has a validation keyword must get at least one `invalid` entry; the generator fails when none of the mutations is rejected, and the fix is an example that a mutation can break. Nested `examples` blocks are validated but don't become cases, because only the root and the `$defs` entries have a TypeScript validator of their own.

## Drift check

`just contracts-check` runs these checks. CI runs it as a step of the `check` job, with full history so that the release tags are there.

1. **Format.** `tsp format --check` on every `.tsp` file.
2. **Schemas.** The Sourcemeta `jsonschema metaschema` on the bundle and the published schemas, and `jsonschema lint` on the published schemas. The `contracts-lint` recipe in the `justfile` lists each rule it leaves out, and why. The `required_properties_in_properties` findings that stay are listed by location in `tools/gen/contracts_gen/lint.py`, and any other finding fails.
3. **Drift.** The generator writes every output into a temporary directory, and the check fails if any file there is missing from the tree, differs from it, or is absent while the tree has it. Fix it with `just contracts` and commit the result.
4. **Breaking changes.** Each published schema is compared with its version at the release tag, which is the nearest `v*` tag reachable from `HEAD`. With no such tag, the check prints that it is skipping and passes. `python -m contracts_gen breaking --base <rev>` compares with another revision.

CI also runs `just contracts-drift`: it regenerates in place and fails if `git status --porcelain` lists a generated file.

The tools are pinned: TypeSpec (`@typespec/compiler` and `@typespec/json-schema` 1.18.0) and the Sourcemeta JSON Schema CLI (`@sourcemeta/jsonschema` 17.3.3) in `contracts/package.json`, and the Python and UI generators as listed above.

## What counts as breaking

A change is breaking when the new schema can reject an instance that the old schema accepted, or when a published name disappears. The check is conservative: it accepts a change only when it can show that the change widens the schema, and reports every other change to a validation keyword. Annotations (`title`, `description`, `$comment`, `examples`, `default`, `deprecated`, `readOnly`, `writeOnly`, `format` and `x-*`) never count.

The check walks the old and new schema in parallel through `properties`, `$defs`, `allOf`, `anyOf`, `items`, `additionalProperties`, `unevaluatedProperties`, `unevaluatedItems`, `propertyNames` and `then`/`else`. An absent subschema there counts as `true`, so adding `else: {"required": ["reason"]}` to a conditional is a `schema-constrained` change. It reports these rules at each location:

| Rule | Breaking when |
|---|---|
| `schema-removed` | A schema file is deleted. |
| `definition-removed` | A `$defs` entry is removed. |
| `property-removed` | A property is removed from `properties`. |
| `required-added` | A name is added to `required` or to a `dependentRequired` list. |
| `type-narrowed` | `type` drops a type that it allowed before. `integer` to `number` is a widening. |
| `enum-added`, `enum-value-removed` | An `enum` is added, or loses a value. |
| `ref-changed`, `const-changed`, `pattern-changed`, `multipleOf-changed`, `contentMediaType-changed`, `contentEncoding-changed` | The keyword is added or its value changes. A `$ref` to a different target counts, even if the targets look alike. |
| `bound-tightened` | A `minimum`, `minLength`, `minItems` or other lower bound is added or raised (an absent `minContains` is 1); an upper bound is added or lowered; `uniqueItems` becomes `true`. |
| `schema-constrained` | A subschema that accepted everything, or was absent, gets constraints, for example a new `allOf` branch, `then`, `else` or `additionalProperties` schema. |
| `schema-closed` | A schema becomes `false`, for example `additionalProperties: false` is added. |
| `branches-reduced` | `anyOf` loses a branch, or is added where there was none. |
| `constraint-added` | `oneOf`, `not`, `if`, `contains` or `dependentSchemas` is added. |
| `unproven-change` | Anything else changes, as described below. |

`oneOf`, `not`, `if`, `contains` and `dependentSchemas` are strict keywords. Removing one widens the schema. Any other change to it is `unproven-change`, even a wider subschema:

- a wider `oneOf` branch can overlap another, so an instance that matched one branch now matches two;
- `not` and `if` invert their subschema;
- `contains` is bounded by `maxContains`.

A `$defs` entry referenced from under a strict keyword, and every entry it references in turn, must stay the same apart from annotations. The exception is a `oneOf` whose branches are provably disjoint: their types don't overlap, or one branch is an object that requires a property the other can't have, because the other forbids it with `additionalProperties: false` or gives it a different `const` or `enum`. Such a `oneOf` is compared like `anyOf`. The protocol envelopes are disjoint this way, so a new `Method` value is a minor change. A keyword without a rule, such as `prefixItems` or `patternProperties`, is `unproven-change` on any change.

Additive changes are minor: a new schema file, a new `$defs` entry, a new optional property, a new `enum` value, a wider type or a looser bound. A new optional property counts as additive even when the object accepted unknown properties before, unless `additionalProperties` gave those a schema. This matches the compatibility rule of the [provider protocol](provider-protocol.md#9-compatibility): a new hook, feature, optional field or error code is a minor change.

The check doesn't follow `$ref`s into other definitions outside strict keywords, so a change inside a definition is reported where the definition is, not where it is used. A change it reports may be harmless in context; announce it with a major bump anyway, or argue it in review.

One rule follows a `$ref`: the alias rule (spec 005, lead decision 005-Q2). A schema replaced by a bare `$ref`, a schema whose only validation keyword is the `$ref`, is unchanged when the schema it ends at equals the old one apart from annotations. The rule holds for a `$defs` entry and for an inline schema such as a property. The `$ref` resolves as a full JSON Pointer, with `~1` and `~0` unescaped, so it may name a property inside a definition. The `$ref`s inside both are compared by the schema they end at. A target that differs in any keyword is reported as usual, and a `$ref` that names no schema is `ref-unresolved`. This is how `record/common` moved `quantity` and `units` to `common/quantity` and kept both names.

Values compare by JSON type, here and in every other rule: `true` is not `1`, and `1` is not `1.0`. A `const` or `enum` value that changes type is reported.

## Version bumps

Before the first release nothing is published, so a narrowing keeps its version. `jobs/job.schema.json` 1.0.0 narrowed `Timestamp` this way when the contracts moved to TypeSpec: a `pattern` now refuses a lowercase `t` or `z` and a space for the `T` (ADR-0017), where `format: date-time` alone was an annotation that accepted any string. `just contracts-equivalence` shows that this is the only change in what the contracts accept. With the pattern taken out, the published schemas give the hand-written verdict on each of the 186,516 instances, 522 replayed and 185,994 mutants: the same list of violations in Python, and the same validity and first error in Ajv. The results are in `tools/equiv/results/`. The recipe is migration evidence against the hand-written contracts at `41598c2`, so it runs on demand and is not a CI gate: a later contract change rightly differs from them.

`record/policy.schema.json` 1.1.0 added the optional `rigor`, `standard` or `regulated`, where an absent value means `standard`. The change is additive, so it raised the minor version.

`record/policy.schema.json` 2.0.0 refuses `auto` on the four commitment gates, `brief`, `layout_freeze`, `design_freeze` and `release` (spec 001, FR-027 as amended on 2026-11-30, FR-068 and FR-074). Each is an explicit act of the owner, so a `gates` entry for one of them sets `ask` or `chat`. A `dependentSchemas` rule on `gates` holds the refusal and leaves `gates` a map of `gate`, so the generated Python model keeps `gates` as a `dict` of `Gate`. That model and the TypeScript types leave the rule out. The record store validates `hw/policy.yaml` against the published schema before it builds the model. `default: auto` with its decision stays valid, and the policy service reads it as `ask` on the four commitment gates. Any other gate may still be `auto` when it cites its decision. The schema has no field that sets a mode for tests (FR-028). A test passes a test-only override to the engine instead.

The change refuses instances that 1.1.0 accepted. Before the first release a narrowing may keep its version, but spec 001's plan announces this one with a major version. The breaking-change check against `main` reports `/dependentSchemas` as `constraint-added`, and accepts it with the major bump. Migration note: migrate leaves a project without `hw/policy.yaml`, so only a hand-written file can set a commitment gate to `auto`. Such a file fails its contract, and the violation's pointer names the gate, such as `/gates/design_freeze/mode`. Set that gate's mode to `ask` or `chat` in the file. Once spec 001 ships `benchhand policy set`, that command sets the mode and records its decision. `benchhand_contracts.models.record.policy_schema` is unchanged.

`record/product.schema.json` 1.1.0 added two optional fields to `storage` (spec 003). `sealed_binaries` is `ignored`, `lfs` or `git`, and an absent value means `ignored` (FR-028). `main_line` names the git branch that a seal must run on, and the storage setup writes it (FR-023). Its pattern follows `git check-ref-format --branch`. The setup refuses the two names that a pattern without look-ahead can't: a part ending in `.lock`, and `HEAD`. `results_in_git` stays until spec 005 retires it. The change is additive, so it raised the minor version. A product record without the new fields keeps its bytes and validates.

`record/part.schema.json` 1.1.0 added the optional `render`, `shown`, `ghost` or `hidden`, where an absent value means `shown` (prototype PR #332). The change is additive, so it raised the minor version.

`record/part.schema.json` 1.2.0 lets a purchase name a commodity designation (prototype PR #331). `purchase` gains the optional `designation` and `reference_catalogue`, and `identity` leaves `required`. An `anyOf` asks for `identity` or `designation` instead. The breaking-change check reports a new `anyOf` as `branches-reduced`. The change still widens the schema: every purchase that 1.1.0 accepted names an `identity`, so it meets the first branch. With no release tag reachable the check skips, so the widening is argued here and raises the minor version. The new `designation` definition is a `oneOf` whose two branches differ in their `kind` constant, so they are disjoint.

`record/common.schema.json` 1.1.0 widened the `obligation_id` pattern: a part anchor can now carry an `@occurrence` after its PN and a `:region` after its `#feature`, so two checks of one part at different occurrences or regions get different ids. Every id the pattern accepted before, it still accepts. The breaking-change check reports any changed `pattern` as `pattern-changed`. With no release tag reachable it skips, so the widening is argued here and raises the minor version.

`common/quantity.schema.json` 1.0.0 is new. It holds the one quantity type, the closed unit list and the 22 dimensions. Its `x-units` table gives each unit its dimension and factor, `deg_C` its offset, and each dimension its canonical unit.

`record/common.schema.json` 1.2.0 moved `quantity` and `units` to `common/quantity`. Both stay in `$defs` as bare `$ref`s, so every `$ref` to them still resolves, and the alias rule reads the move as unchanged. The descriptions moved with them, so the version goes up by a minor step. The Python API changes, though the wire format doesn't. In `benchhand_contracts.models.record.common_schema`, `Units` was an `Enum` and is now a `RootModel` over `common.quantity_schema.Units`, and `Quantity1` and `Quantity2` give way to `quantity_schema.Quantity` and `Quantity4`. A bare `$ref` definition generates a `RootModel`, and the alias must stay a bare `$ref`. Use `quantity_schema.Units` for the enum. No code in this repository used the old names.

`provider/protocol.schema.json` 1.1.0 added the `cad-app/unfold` method, with `CadAppUnfoldParams` and `CadAppUnfoldResult` (CAD-libraries decision D-44). A new hook is a minor change (provider protocol, section 9), so the protocol version stays 1.

`common/finding.schema.json` 1.1.0 lets a finding name a tool argument, or only its subject, instead of a project file (spec 008, FR-007, FR-043, FR-044, FR-047). The path rule moves into the `ProjectPath` definition, and `path` refers to it and leaves `required`. New optional properties are:

- `argument`, a `FindingArgument` with the argument's `pointer` and the failing rule's `schema_path`;
- `line` and `column`, each 1-based;
- `host_path`, for a file outside the project;
- `synthetic` and `after_cut`, each only ever `true`.

A `not` refuses a finding with both `path` and `argument`, or with both `path` and `host_path`. An `if` and `then` ask a finding with neither `path` nor `argument` for its `subject`. `dependentRequired` ties `pointer` and `line` to `path`, and `column` to `line`.

The breaking-change check against `main` reports `ref-changed` on `path`, `constraint-added` for `not` and `if`, `schema-constrained` for `then`, and `required-added` for each `dependentRequired` entry. The change still widens the schema. Every 1.0.0 finding has a `path` that meets the same rule as before, so the `if` doesn't apply to it. It can't hold `argument` or `host_path`, because 1.0.0 objects are closed, so the `not` never matches it. Its `pointer` always comes with `path`. With no release tag reachable the check skips, so the widening is argued here and raises the minor version. Producers need no change. Consumers must accept a finding without `path`.

`common/finding.schema.json` 1.1.1 refuses a `ProjectPath` that starts with a drive letter, such as `C:/hw/x.yaml` or `c:x.yaml`. Nothing else changed: the `not` that refused a `..` segment now also refuses `^[A-Za-z]:`. `Finding.path` and the provenance stamp's `inputs[].path` both refer to the scalar, so both refuse a drive path. A colon later in the path, as in `hw/C:/x.yaml`, stays valid. The change refuses instances that 1.1.0 and its Ajv validator accepted. Before the first release a narrowing keeps its major version (see [Version bumps](#version-bumps)), and no release tag is reachable, so the breaking-change check skips. Spec 008 asks for a bump on every change, so the patch version goes up. Migration note: none. FR-044 never allowed a drive path, because such a path isn't relative to the project root. The containment walk already refuses one at run time, so no conforming producer wrote one. A refusal finding emitted under 1.1.0 could still carry the refused drive path in `Finding.path`, so it fails revalidation under 1.1.1: a retained finding omits `path` and uses `subject` instead.

`common/finding.schema.json` 1.1.2 moves the rule of `Finding.code` into the named scalar `FindingCode`, which `tool/audit` reuses for `reason_code` and `finding_codes` (spec 011). The pattern is unchanged, so the schema accepts the same findings, and the patch version goes up. Migration note: none.

`common/finding.schema.json` 1.2.0 adds two optional properties, `measured` and `limit`, for a finding about a measured quantity (spec 008, FR-012). Each refers to spec 005's `Common.Quantity.quantity`: a value or a closed interval in a unit of the fixed list. A finding that carries them still names the value and the limit in its `message`. The breaking-change check against `main` reports no breaking change, and the minor version goes up. Migration note: none for producers; consumers accept the two optional fields.

The 1.1.2 schema closes the finding object, so no finding valid under 1.1.2 holds either property. Every finding valid under 1.1.2 stays valid. The published 1.1.0 examples also still validate. That doesn't hold for every finding 1.1.0 accepted: 1.1.1 refuses a `path` such as `C:/hw/x.yaml`, and 1.2.0 still does.

`jobs/job.schema.json` 1.1.0 is the first of three steps that replace the per-job run record with the `jobs` table of the state database (ADR-0023 §7, spec 004). It adds the following, and removes nothing:

- the `interrupted` status, which a consumer that switches on `status` must handle
- `IdempotencyKey`, `OwnToolJobKind`, `JobSettings` with its defaults, and `ReRunCall`
- `JobJournalEntry`, one row's entry, outside the root union
- the handle's optional `idempotencyKey` and `inputsDigest`

`JobRecord` stays, because the job service still writes it. 2.0.0 bounds every field of the handle (spec 004 FR-058). 3.0.0 removes `JobRecord`, makes the root union `JobJournalEntry` or `JobHandle`, and requires the handle's two new fields. The per-job files under `.benchhand/runs/` aren't migrated, because jobs end with the session.

`provider/protocol.schema.json` 1.1.1 adds a `not` to `Sha256` that refuses a control character. Python's `re.search`, which the stock `jsonschema` library uses for `pattern`, lets the pattern's `$` match before a final newline, so a stock validator accepted a digest with a trailing newline. Ajv, the generated models and `benchhand_contracts.validate` refused it already. The change refuses no instance that they accepted, so it raises the patch version. Migration note: none.

`record/bundle-manifest.schema.json` 1.0.0 completes the sealed bundle manifest (spec 003, FR-006, FR-007, FR-015, FR-054 and FR-055). The contract is complete, so its version is `1.0.0`. The breaking-change check against `main` reports no unannounced breaking change. It does flag two changes: `/if` as `constraint-added` and `/then` as `schema-constrained`, the rule that a manifest naming its `kind` uses a `.benchhand/sealed/` path. The major bump to `1.0.0` announces them. That report proves no compatibility for the new fields: the 0.1.0 object accepted any other key, and the check doesn't compare a new optional property of such an object. Two tests stand in for the proof: a prototype version manifest from `reference/`, and a bundle manifest built the way the prototype's publisher writes one, each validate. It gains these optional fields:

- `path`, the bundle's own path. A manifest that names its `kind` is a new bundle, and its path must be under `.benchhand/sealed/`. A manifest without `kind` is a prototype manifest, and its path may also be the `hw/` path the prototype's publisher wrote, such as `hw/renders/v1/assembly`. The schema states this as a union of the two path forms and an `if` on `kind`.
- `kind`, the union `BundleKind` of FR-006's nine kinds
- `version`, `build_digest`, `inputs` and `binaries`
- Each part's `rev` and `outputs`. An output is a path relative to `build/`. An output that no part lists belongs to the whole assembly.

The descriptions keep two digests apart (FR-059). The version digest is the sha256 of the raw bytes of a version's `manifest.json`, which `version_manifest_sha256` holds. The build digest is the sha256 of the staged build's `build.json` in RFC 8785 canonical JSON, which `build_digest` holds. That each `binaries` entry and each part's output names a file of the bundle is a tool rule, not a schema rule.

A `not` refuses an output that starts with `build/` or holds `..` anywhere, as a segment or inside a name such as `parts/gear..rev.step`. The published schema and the Ajv validator carry it, and the generated Python model carries only the pattern, so a reader checks a manifest with `benchhand_contracts.violations`. The root Python model's name follows the new title: `BenchhandSealedBundleManifestManifestJson`, where it was `BenchhandSealedDirectoryManifestManifestJsonProvisional`. No code in this repository used the old name. Every consumer validates the raw document with `benchhand_contracts.violations` at each read and write boundary (ADR-0017), and the staged build manifest follows the same rule. Migration note: none. A prototype manifest under `hw/` validates unchanged.

`record/bundle-manifest.schema.json` 1.1.0 adds the optional boolean `expected_when_run` (spec 001, FR-017 as amended on 2026-11-30 (H-4), and FR-072). The field is optional, so the change is additive and raises the minor version. Migration note: none.

- `true` means that the pinned check list expected the bundle's check for the version, under the profile in force when the check ran. The engine writes the field at run time, never at read time, so a later profile change can't clear the failure.
- `false` marks a diagnostic that no check expected when it ran, so its failure doesn't make the version ineligible for good. If the profile in force later expects a check that the bundle matches, the bundle's result still counts toward that check.
- An absent value means expected. A bundle sealed before 1.1.0 has no record, and reading it as a diagnostic would let a missing field clear a failure. Read as expected, its failed applicable result keeps the version ineligible, which fails closed.

`record/bundle-manifest.schema.json` 1.2.0 adds the optional `check`, the check id that the bundle's run ran as (spec 001, FR-017 and FR-072). It refers to `common/check`'s `check_id`. The engine writes it when the check runs. It decides between checks whose pinned identities the bundle matches, such as `fea.all_cases` and `fea.stale_cases`. A bundle without it that matches several checks is attributed to none, so its failure fails closed. The field is optional, so the change is additive and raises the minor version. The breaking-change check against `main` reports no breaking change. Migration note: none.

`provider/protocol.schema.json` 1.2.0 makes these changes for spec 010 (FR-029, FR-051, FR-052):

- `InitializeResult.provider` gains the optional `codeDigest`, a `Sha256`. It is the provider's code digest, computed once per provider process. The provider reports it, and the host doesn't verify it. Spec 010's research, R14, says what it hashes.
- The new scalar `CliCommandName`, `^[a-z][a-z0-9-]*$`, is a `cli` entry's name. The manifest's `cli[].name` has the same pattern.
- `CliRunParams` changes from a union over `HookParamsBase` to a model. It keeps `projectRoot` and `outDir`. Its `input` is a closed `CliRunInput`: `command` is a `CliCommandName`, and `args` is a list of strings that may be empty. `CliRunResult` stays `HookResultBase`.

The `CliRunParams` change is a narrowing. The breaking-change check against `main` reports `required-added`, `type-narrowed` and `schema-closed` on it. Before the first release a narrowing keeps its version (the first rule of this section), so the schema raises only its minor version. With no release tag reachable the check skips. The params that 1.1.1 accepted for `cli/run`, such as `HookParamsBase`'s example `input: {"parts": ["LMP-0003"]}`, are refused now.

The wire protocol version stays 1. No implemented `cli/run` peer exists to migrate, and a receiver of protocol 1 ignores the unknown `codeDigest` ([provider protocol, section 9](provider-protocol.md#9-compatibility)).

Migration note:

- A host sends `cli/run` params whose `input` holds exactly `command` and `args`. Both are required, and `args` may be empty.
- A provider may add `codeDigest`. A provider that implements `cli/run` reads `input.command` and `input.args`.
- In `benchhand_contracts.models.provider.protocol_schema`, `CliRunParams` was a `RootModel` over `HookParamsBase`, read through `.root`. It is now a model with `project_root`, `out_dir` and `input`, a `CliRunInput`. No code in this repository used the old model.
- The generated model admits `codeDigest: null`, which the schema refuses. A reader validates the raw message with `benchhand_contracts.violations` at the boundary.

`record/verification-row.schema.json` 2.0.0 adds the `not_applicable` result and two optional columns, `reason` and `decision` (spec 007, FR-005, FR-009 and FR-031). `reason` is non-empty text, and `decision` is a decision record id such as `DR-004`. Either may be null, because a blank cell in `hw/verification.csv` reads back as null, and a null column counts as absent. An `allOf` of two `if` and `then` rules asks a `not_applicable` row for a `reason` or a `decision`, and a `waived` row for both. The generated Python model leaves the rules out, so `benchhand_contracts.VerificationRow` checks each row it builds against the published schema, as `Envelope` and `Finding` do.

The `waived` rule narrows the contract: a 1.0.0 row that is `waived` with no reason is now refused. Before the first release a narrowing may keep its version, but lead decision 007-Q3 announces it with a major version. The breaking-change check against `main` reports `/allOf/0` and `/allOf/1` as `schema-constrained`, and accepts them with the major bump. Migration note: a `waived` row needs a reason and a decision id. A prototype matrix with a `waived` row fails its contract until both columns are filled. The migrated reference records hold no `waived` row, so `migrate` needs no new rule.

`provider/manifest.schema.json` 1.1.0 lets a FreeCAD provider pin its addons and the Python lock they need (spec 005, FR-031 to FR-033, FR-082; CAD-libraries decision D-45). The `freecad` branch of `environment` gains two optional fields:

- `addons`, at least one and each listed once. A `FreecadAddon` holds a `url`, an `HttpsUrl`, and a `commit`, a `GitCommitId`. That is a full 40-hex commit id, never a branch, a tag or an abbreviated id.
- `lock`, the named `EnvironmentLock`, so that spec 010's `uv` branch can refer to the same definition. It holds a `path` and a `sha256`, and needs both. The `path` is a `Common.Finding.ProjectPath`, with no leading `/`, no `..` segment and no drive letter. Here it is relative to the provider package, not the project root. The `sha256` is a `Provider.Protocol.Sha256` of exactly the file's bytes.

The new scalar `HttpsUrl` is https with a nonempty host and an optional port. It refuses userinfo, so an addon url can't carry credentials. It also refuses a backslash anywhere, since a URL parser reads `https:\/token@host` as `https://token@host`. `Records.Common.public_url` (spec 005, FR-082) must use the same pattern. A `not` on `GitCommitId` refuses a control character, as on `Sha256`, so a stock Python validator refuses a final newline too. The `not` on `HttpsUrl` also covers the C1 controls, up to U+009F. The `environment` branches differ by their `kind` constant, so they stay disjoint, and a new optional property in one branch adds to the schema. The change is additive, so it raises the minor version.

The schema checks only the shape. The environment builder (spec 010, and the FreeCAD runtime, spec 28) checks the lock's bytes against its `sha256` and each addon's commit after checkout.

Migration note: none. A manifest without `addons` or `lock` validates unchanged. The generated model drops the `not` rules and the `uniqueItems` of `addons`, and admits a `null` for both new fields. `benchhand_contracts.ProviderManifest` runs the published schema on the wire-form manifest before it builds one, and raises `benchhand_contracts.ContractRefusal` on a break. A reader of raw TOML validates it with `benchhand_contracts.violations`.

`record/part.schema.json` 1.3.0 records pre-existing equipment and a bought part's class (spec 006, FR-004 and FR-037, prototype PR #333). The changes are:

- `make_buy` gains `existing`, for equipment the product mounts onto that isn't part of the device.
- The optional `existing` holds `dimensions` in #333's form. It is a `Common.quantity_fact` whose `status` is `known` and whose value has `lower` and `upper`, so a single value or an open fact is refused. Its `basis` is `measured`, `standard`, `user_declared` or `assumed`, and a `not` refuses the other four values of `Common.basis`. Its `sources` hold at least one source, as every known fact's do.
- The optional `purchased_class` is `fasteners`, `inserts`, `bearings_and_shafts`, `retaining`, `springs`, `electrical` or `other`. An absent class reads as `other`.
- A root `allOf` holds two conditionals. The first makes an existing part require `existing` and refuses its `supplier`, `procurement`, `manufacture` and `intent`, and its `else` refuses `existing` on any other part. The second allows `purchased_class` only with `make_buy: buy`.

The breaking-change check against `main` reports `/allOf/0` and `/allOf/1` as `schema-constrained`. The change still widens the schema (spec 006, research R2):

- the new `make_buy` value is an enum widening;
- the first `if` matches only `make_buy: existing`, which 1.2.0 refused, so its `then` never applies to a 1.2.0 part;
- its `else` refuses `existing`, and the second `if` needs `purchased_class`. A 1.2.0 part is a closed object that holds neither property.

With no release tag reachable the check skips, so the widening is argued here and raises the minor version. Spec 005's `bought_geometry` and `parameters` (beads `bhn-2mse` and `bhn-e3i7`) take the next minor. Spec 005's `x-dimension` sweep (bead `bhn-o2v1`) lands after this change, so it declares `x-dimension` on `existing.dimensions` (ledger 006-M4). The generated Python model carries the `quantity_fact` shape only: the range's bounds, the basis refusal and both conditionals are in the published schema and the Ajv validator. The record store checks each document against its schema before it builds the model. A consumer that switches on `make_buy` must handle `existing`. Migration note: none.

`record/assembly.schema.json` 1.1.0 adds roles, context groups and subassembly nesting (spec 006, FR-001, FR-011 to FR-013 and FR-042). The new union `role` is `product`, `context`, `tooling` or `kit`. The new union `context_group` is `mounting`, `existing`, `neighbours` or `reference`. An occurrence gains an optional `role` and `context_group`. A subassembly gains the same two, and also these optional fields:

- `parent`, the id of the subassembly it nests in;
- `placement`, applied to every member before the member's own placement;
- `final_assembly`, only ever `true`.

A subassembly's `id` and `parent` refer to the new scalar `subassembly_id`, which holds the pattern `id` had inline. The alias rule reads the `id` change as unchanged. The breaking-change check against `main` reports nothing, because every new property is optional. Validate refuses an unknown parent, a cycle, a second final assembly and a context group on an occurrence that isn't `context`. Those rules need the whole record, so they aren't schema rules. The change is additive, so it raises the minor version. Spec 007's change to `record/assembly` and spec 006's step kinds each take the next minor when they land. Migration note: none.

`provider/manifest.schema.json` 1.2.0 makes these changes for spec 010 (FR-051, FR-053, FR-062 and FR-071; lead decision 010-Q2):

- The new scalar `ProviderName` holds the pattern that `name` had inline, `^[a-z][a-z0-9-]{1,63}$`.
- `cli[].name` refers to `Provider.Protocol.CliCommandName`, which holds the pattern that the field had inline.
- `cli[].access` is optional, `read` or `admin`, and an absent `access` means `read` (A-15). A `read` entry runs diagnostics. An `admin` entry administers the provider's own environment. Neither writes the design record.
- The `uv` and `freecad` branches of `environment` gain the optional `files`, with at least one `PinnedFile`. A `PinnedFile` holds a `name`, a `url` and a `sha256`. The `name` is a `PinnedFileName`: one path segment of up to 128 letters, digits, `.`, `_` and `-`, starting with a letter or a digit. A `not` refuses a control character in it, as on `GitCommitId`. The `url` is an `HttpsUrl`, and the `sha256` is a `Provider.Protocol.Sha256` of exactly the file's bytes.
- The `uv` branch gains the optional `lock`, a `$ref` to the `EnvironmentLock` of 1.1.0, not a copy of it.

The schema can't say that two pinned files have different names, so the manifest check refuses a repeated name (spec 010, FR-001). The new fields are optional, and the `environment` branches stay disjoint by their `kind` constant, so the change is additive and raises the minor version. The breaking-change check against `main` reports no breaking change.

With `lock` and `files` in more than one `environment` branch, a bad lock or file fails each of those branches at the same depth, and the `best_match` of jsonschema stops at the `oneOf`. `benchhand_contracts.violations` now descends into the branch that the instance's tags pick. A tag is a property that every branch pins with a `const`, such as `kind`, in the branch itself or behind the branch's `$ref`, as in `record/common`'s `fact_open`. Tags compare by JSON Schema equality, so `1` equals `1.0`. When the tags the instance gives leave exactly one branch, the report names the failing keyword in that branch. A `oneOf` without tags, or one whose tags leave no branch or more than one, is still reported at the `oneOf`.

`benchhand_contracts.violations` and `validate` now use ECMAScript patterns past a `$ref` to a contract's root, as Ajv does. Before this change, the root's `$schema` made jsonschema switch to its stock validator, so a whole-document check used Python's `re`, whose `$` matches before a final newline. The manifest then accepted the name `"solver-calculix\n"` and the `cli` name `"probe\n"`, which Ajv and the checks of their definitions refuse. A whole-document check of any contract may now refuse a final newline that it accepted before. A `not` on a scalar still refuses a control character for a stock validator, and its `pattern` is now reported first.

Migration note: none. Every 1.1.0 manifest validates unchanged, and a `cli` entry without `access` is `read`. In `benchhand_contracts.models.provider.manifest_schema`, `CliItem` gains `access`, an `Access` enum that defaults to `Access.read`, and the new `PinnedFile` is a model. The generated model drops the `not` of `PinnedFileName` and `HttpsUrl`, and admits a `null` for `files` and `lock`. `benchhand_contracts.ProviderManifest` refuses each of them.

`jobs/job.schema.json` 2.0.0 is the second of spec 004's three steps. It bounds every string, timestamp and number of `JobHandle`, so a serialised handle has a largest size (spec 004 FR-058; spec 011 FR-063 and A8). The changes are:

- The new `UtcTimestamp`, and `OptionalUtcTimestamp`, is UTC: the offset is `Z`, and a second takes at most three fractional digits. A numeric offset is refused, `+00:00` included. `JobRecord`, `JobHandle` and `JobJournalEntry` take their `createdAt`, `startedAt` and `finishedAt` from it. `Timestamp` stays as it was, because `tool/audit`'s `time` and `record/staged-build`'s `completed_at` refer to it, and FR-058 bounds only the job's times. `UtcTimestamp` has no `format: date-time`, an annotation, so the generated models hold it as the string given. A model built from `.412Z` writes `.412Z` back, inside an `Envelope` too, where an `AwareDatetime` would write `.412000Z`, which the pattern refuses.
- The new `JobFilePath` is a `/` and at most 511 more characters, none of them a control character (U+0000 to U+001F and U+007F to U+009F). The handle's and the journal entry's `logPath` and `resultPath` use it.
- The new `JobText` holds at most 500 characters. The handle's and the entry's `error` use it, and so does `progress.message`, which keeps its 500.
- `exitCode` is an integer from -255 to 255, or null. A `JobWork` that isn't a POSIX process reports 0 for success and 1 for failure. `JobRecord`, `JobHandle` and `JobJournalEntry` share the property through a spread of `ExitCodeField`, and the `ExitCode` definition is gone. A named integer under a union with null generates a pydantic `RootModel`, so `exit_code == 3` would be false.
- `JobId` and `JobKind` state `maxLength` 64, and `IdempotencyKey` states 128, the lengths their patterns already allowed.
- `ProcessIdentity` takes a `pid` of at most 2^31 - 1, the largest `pid_t`. Its `identity` keeps no upper bound, because the handle doesn't carry it.

The largest handle the schema accepts, and the budget `JOB_HANDLE_MAX_BYTES` that it fits, are in [the job contract](jobs.md#the-handles-budget). `JobRecord` keeps its own unbounded strings, because 3.0.0 removes it. The envelope's `job` refers to `JobHandle`, and the envelope stays provisional at `0.2.0`.

The change refuses instances that 1.1.0 accepted. Before the first release a narrowing may keep its version, but spec 004's plan announces this one with a major version. The breaking-change check against `main` reports these changes, and accepts each with the major bump:

- `ref-changed` on each `createdAt`, `startedAt` and `finishedAt`, and `definition-removed` for `ExitCode`;
- `bound-tightened` and `type-narrowed` on each `exitCode`, and `ref-changed` on each `logPath`;
- `constraint-added` for the `oneOf` of each `resultPath`, `error` and `progress.message`;
- `bound-tightened` for each new `maxLength` and the `pid` maximum.

It finds no unannounced breaking change. With no release tag reachable, `just contracts-check` skips it.

Migration note: the job service writes its times as whole-second UTC strings ending in `Z`. Its paths are absolute, and it refuses a start whose log or result path `JobFilePath` refuses, before it records or spawns anything. The refusal is a `benchhand_contracts.ContractRefusal` that names the field and the rule, never the path. In `benchhand_contracts.models.jobs.job_schema`, `created_at`, `started_at` and `finished_at` change from `AwareDatetime` to `str` with the pattern. No code in this repository read them as a `datetime`. The generated models carry the path, text, time and exit-code bounds.

`record/common.schema.json` 1.3.0 adds `nonblank_text`, text with at least one character that isn't whitespace. It has the pattern and description of `flow/flow`'s `NonblankText`, which is now a bare `$ref` to it, and `record/assembly`'s `instructions` refer to it (spec 006, FR-027). A new definition is additive, so the minor version goes up. Migration note: none.

`record/assembly.schema.json` 1.2.0 adds the step kinds `place`, `bench` and `hold` (spec 006, FR-015 to FR-017, FR-019, FR-024, FR-025, FR-027, FR-028, FR-053 and FR-054; ADR-0021). The changes are:

- `kind` gains `place`, `bench` and `hold`, for 13 kinds.
- `part` takes a sub-build id, a `subassembly_id`, beside a `part_ref`.
- A step gains these optional fields:
  - `sub_build`, the `subassembly_id` of the sub-build unit the step belongs to;
  - `retained_by`, a `retaining_steps` list of at least one unique step id, or a `Common.fact_open`;
  - `instructions`, at least one `Common.nonblank_text`;
  - the hold fields in prototype #334's form: `duration`, a `quantity_fact`; `fixture`, a `Common.text`; `orientation`, a `Common.vector`; and `cure`, with a required `time` and an optional `temperature`, each a `quantity_fact`.
- A `tool_access` entry gains the optional `envelope_part`, a PN.
- `id` and each `predecessors` entry refer to `Common.assembly_operation_id`, which has the pattern they had inline, and so do the `retaining_steps` entries. The alias rule reads `id` and `predecessors` as unchanged.
- The descriptions of `direction` and `approach` put them in the receiving part's model frame. Those of `envelope` and `envelope_part` put the envelope in the operated part's model frame at the engaged pose.
- Six conditionals join the `allOf`. Three gate on a new kind:
  - a `place` requires `into`, `direction` and `acceptance`, and refuses `edge_distance`, `engagement`, `torque`, `retention` and `closes`;
  - a `bench` requires `sub_build`, and allows only `id`, `kind`, `part`, `sub_build`, `fixture`, `orientation` and `instructions`;
  - a `hold` requires `duration`, `fixture` and `orientation`, and refuses `into`, `direction`, `path` and `edge_distance`.

  Three gate on a new property: `retained_by` needs a `place`, `duration` or `cure` needs a `hold`, and `fixture` or `orientation` needs a `hold` or a `bench`. The conditional on `path` adds `place` to the kinds it allows.

The breaking-change check against `main` reports `/allOf/7` to `/allOf/12` and `/properties/part/anyOf/0` as `schema-constrained`. The change still widens the schema (spec 006, research R2):

- the new `kind` values are an enum widening, and so is `place` in the `then` of the `path` conditional;
- each new `if` matches only a new kind or a new property. A 1.1.0 step is a closed object whose `kind` is one of the ten older kinds and which holds none of the new properties, so no new `then` applies to it;
- `part` becomes an `anyOf` of `part_ref` and `subassembly_id`. Every part that 1.1.0 accepted meets the first branch. The branches are disjoint: a sub-build id starts with a lowercase letter, a PN with an uppercase one, and an occurrence reference with `@`.

With no release tag reachable the check skips, so the widening is argued here and raises the minor version. `retained_by` stays optional in the schema (FR-019), so sealed snapshots still read. Validate states the rules that need the whole record:

- a sub-build id as the part of a kind other than `place` or a joining kind;
- a retaining step that is unknown or isn't a later joining step;
- an envelope part that names no part, and an entry with both `envelope` and `envelope_part`;
- the order of each sub-build.

Spec 005's `x-dimension` sweep (bead `bhn-o2v1`) lands after this change, so it declares `x-dimension` on `duration`, `cure.time` and `cure.temperature` (ledger 006-M4). Spec 007's change to `record/assembly` takes the next minor. The generated Python model leaves out the per-kind conditionals and the `uniqueItems` of `retaining_steps`. The record store checks each document against its schema before it builds the model. A consumer that switches on `kind` must handle the three new kinds, and a consumer of `part` must handle a sub-build id. Migration note: none.

`record/manufacturing-findings.schema.json` 1.1.0 adds the `accepted_not_verified` disposition (spec 001, FR-070 and FR-071), as [flow-hybrid-delta](flow-hybrid-delta.md) proposes. The hybrid flow extends this file rather than adding a second disposition record. The changes are:

- `status` gains `accepted_not_verified`.
- A disposition gains three optional fields:
  - `version`, a `Common.version`;
  - `requirement`, a `Common.requirement_id`;
  - `obligation`, a `Common.obligation_id`.
- A fourth conditional joins the `allOf`. An `accepted_not_verified` disposition requires the three new fields and `decision`. The result bundle and its current result are the `producer` bundle and its `manifest_sha256`, which every disposition already names. That scope identifies the row, so the disposition needs no `finding`: a check packet can hold an `unknown` outcome with no findings. The conditional's `else` requires `finding` for every other status, so `finding` leaves the disposition's `required` list.
- `producer.bundle` accepts a sealed bundle path under `.benchhand/sealed/` (spec 003), the `BundleManifest.sealed_bundle_path` scalar, as well as the legacy `hw/` path.
- The descriptions say that the file is append-only. The profile's route table derives the activity that owns a finding from its code, so the record doesn't store it.

The breaking-change check against `main` reports `/$defs/disposition/allOf/3` as `schema-constrained`. The change still widens the schema. The new `if` matches only the new status, which 1.0.0 refused, so its `then` never applies to a 1.0.0 disposition. Its `else` requires `finding`, which every 1.0.0 disposition names. The sealed path only adds accepted bundle paths. With no release tag reachable the check skips, so this note argues the widening, and the minor version goes up.

The schema can't say that the named row reads `unknown`, or that the decision's scope covers the row. Both need the producer bundle and the decision record, so the evidence assessment checks them (spec 001, bead `bhn-5yn`). Until it does, an `accepted_not_verified` disposition settles nothing. A consumer that switches on `status` must handle `accepted_not_verified`, and a consumer of `finding` must handle a disposition without one. Migration note: none.

`record/manufacturing-findings.schema.json` 1.2.0 names two definitions, so `flow/activation`'s finding facts can refer to them (spec 001, FR-070 and FR-071). The changes are:

- `producer_bundle` is the producer bundle a disposition names, its `bundle` and its `manifest_sha256`. `disposition.producer` is now a `$ref` to it, with the same shape.
- `finding_status` holds the statuses of a producer finding: every value of `disposition.status` but `accepted_not_verified`, which names a result row and never a finding. `disposition.status` stays one flat enum of five values, so a CEL scope over a disposition still types it as a `string` (ADR-0020). A test keeps the two lists apart by exactly that one value.

The file accepts the same instances as 1.1.0, and the breaking-change check against `main` reports no breaking change. New definitions are additive, so the minor version goes up. A CEL scope that reaches `disposition.producer` now names its message `ProducerBundle`, after the definition, where it was `DispositionProducer`. No shipped scope reaches it. The generated Python model's `Producer` is now `ProducerBundle`, and `FindingStatus` is new. No code in this repository used the old name. Migration note: import `ProducerBundle`.

`record/product.schema.json` 1.2.0 adds the record side of spec 001's hybrid profile (FR-066, FR-068, FR-069, FR-073 and FR-075; [the flow contract delta](flow-hybrid-delta.md)). Every new field is optional:

- `flow.definition`, the flow profile the record runs under: an `id`, such as `hybrid`, and a `revision`, an integer of at least 1. An absent `definition` means the pinned legacy profile.
- `flow.commitments`, the owner's commitments, at least one when present. A `commitment` holds:
  - `kind`, a `commitment_kind` of `record/decision`: `brief`, `approach`, `freeze` or `issue`;
  - `version`, the version it was made on, and `decision`, the decision that records it;
  - `basis`, at least one `{item, sha256}`. An item is a named item of a brief or approach, such as `requirement:REQ-001`, `verification:REQ-001`, `variant:chosen`, `scores:<candidate id>` or `interface:IF-002`, or a sealed file of a freeze or issue, by its `.benchhand/sealed/` or `hw/` path;
  - the optional `migrated_from`, the legacy approval a migration took it from;
  - the optional `invalidations`, append-only, each with `observed_on`, a version, and `changed`, the items that changed.
- `flow.make_and_test`, the opt-in for the fifth phase. Absent means off.
- `flow.release_purpose`, with `revision`, a `Common.revision`, and `claims_trial_evidence`, a boolean. Both are required.
- `owner`, the project owner, a `Common.nonblank_text`.

The record holds no stale flag. The engine derives the stale state on every read from the basis and the invalidations. Two rules need the whole record, so the schema leaves them to validation. Each basis item appears once, and the latest freeze commitment and `flow.frozen` name the same version and decision. The breaking-change check against `main` reports nothing, because every new property is optional. The change is additive, so it raises the minor version. Migration note: none. A product record without the new fields keeps its bytes and validates.

`record/decision.schema.json` 1.1.0 adds the decision side of the hybrid profile (spec 001, FR-069 and FR-071; ADR-0019, amendment 2026-11-28). It adds these optional fields and definitions:

- A gate decision gains `commits`, a `commitment_scope` of `kind`, `version` and `basis`, the sha256 of the commitment's basis. The new union `commitment_kind` is `brief`, `approach`, `freeze` or `issue`.
- A design decision gains `accepts`, an `acceptance_scope` of `requirement`, `obligation`, `version`, `bundle` and `result`. `bundle` is a `sealed_bundle_path` of `record/bundle-manifest`, under `.benchhand/sealed/`, and `result` is the sha256 of that bundle's manifest. It covers one row of one bundle. A design decision without it accepts no result.
- A design decision also gains `confirms`, the migrated decisions it confirms.

The gate decision's approval rules now hold one rule for each status, and one for `commits`:

- An approved decision keeps its 1.0.0 rules.
- A provisional decision may carry an `approval` only with channel `auto`, and it may carry none, as before. The engine records the provisional `layout_freeze` step itself with channel `auto` (FR-014 and FR-034), which 1.0.0 refused. This widens the contract.
- A void decision carries no approval, as before.
- A decision with `commits` must be approved, and it requires `approval` with channel `chat` and with `by` and `quote` that each match `Common.nonblank_text`. That pattern is the transition request's rule, so a blank or whitespace-only quote commits nothing. The rule refuses channel `auto`, so a provisional decision can't commit. Validation checks that `by` names the record's `owner`.

The breaking-change check against `main` reports `/$defs/gate_decision/if` as `unproven-change`, and its `then`, `allOf/0` and `allOf/1` as `schema-constrained`. The change still widens the schema. The root `if` and `then` used to refuse an approval on every status but `approved`. They now refuse it on `void` only, and `allOf/1` limits a provisional approval to channel `auto`. A 1.0.0 provisional or void decision carries no approval, so it meets both rules. The `if` of `allOf/0` matches only a decision with `commits`, which 1.0.0 refused, because a gate decision is a closed object. So every 1.0.0 decision skips its `then`. With no release tag reachable the check skips, so the widening is argued here and raises the minor version. Spec 005's `approval.manifest_sha256` (bead `bhn-x5la`) named 1.1.0 for its change, and takes 1.2.0 instead. Migration note: none. In `benchhand_contracts.models.record.decision_schema`, the new enum `CommitmentKind` and the models `CommitmentScope` and `AcceptanceScope` are added, and `product_schema` refers to the same `CommitmentKind`. The generated model leaves the conditional out. A reader checks a decision's front matter with `benchhand_contracts.violations`.

`record/requirements.schema.json` 1.1.0 adds `verification.trial` to a requirement (spec 001, FR-073; [the flow contract delta](flow-hybrid-delta.md)). It is optional, and it names the commitment that a passing trial of the requirement must come before. The new union `trial_due` is `freeze` or `issue`. An absent `trial` means that no trial is due, and method `T` alone doesn't make one due. The engine reads which trials are due from a version's sealed requirements, never from the live file. The breaking-change check against `main` reports nothing, because the new property is optional. The change is additive, so it raises the minor version. Migration note: none. A requirements record without the field keeps its bytes and validates.

`common/url.schema.json` 1.0.0 is new. It holds `https_url`, the one https URL shape: a nonempty host, an optional port, no userinfo, and no backslash, whitespace or control character anywhere. A query and a fragment are allowed. The pattern and the `not` are the ones `Provider.Manifest.HttpsUrl` held in 1.2.0. The shape refuses userinfo only. It does not stop a credential in a query or a path from passing (spec 005, FR-082). `record/common`'s `public_url` and `provider/manifest`'s `HttpsUrl` are bare `$ref`s to it, so a record validates without the provider manifest. A violation now names `common/url.schema.json#/$defs/https_url` as its schema path, where a manifest violation named `HttpsUrl`.

`provider/manifest.schema.json` 1.2.1 makes `HttpsUrl` a bare `$ref` to `common/url`'s `https_url`. The published name stays, and the pattern and the `not` are unchanged, so the manifest accepts the same instances. The alias rule reads the move as unchanged, and the breaking-change check against `main` reports nothing. The patch version goes up. Migration note: none. In `benchhand_contracts.models.provider.manifest_schema`, a url field keeps the same pattern.

`common/check.schema.json` 1.0.0 is new. It holds `check_id`, the one check id shape of a `checks_by_iteration` list, with the pattern that `flow/activation`'s `CheckId` held in 0.5.0. `flow/activation`'s `CheckId` is a bare `$ref` to it, and `record/bundle-manifest`'s `check` refers to it. A violation now names `common/check.schema.json#/$defs/check_id` as its schema path.

`record/common.schema.json` 1.4.0 adds `public_url`, a bare `$ref` to `common/url`'s `https_url`, an https URL that refuses userinfo (spec 005, FR-082, security review S5). It allows a query, because a datasheet link may carry one. `url` is unchanged, so an existing URL field keeps what it accepts. A new definition is additive, so the minor version goes up. Migration note: none. In `benchhand_contracts.models.record.common_schema`, `PublicUrl` is a `RootModel` that carries the pattern.

`record/part.schema.json` 1.4.0 adds the optional `bought_geometry`, the facts of a bought part's geometry (spec 005, FR-011, FR-014, FR-015 and FR-082). The core derives a bought part's fidelity basis from these facts, so the record holds the facts and not a level (FR-016). The changes are:

- `dimension_source` holds a `kind`, a `dimension_source_kind` of `datasheet`, `measurement` or `customer`, and a `reference`. It may hold a `url`, which needs `accessed`, and an `artifact`, which needs `sha256`. A datasheet needs a `url` or an `artifact`, and a measurement or a customer statement needs `by` and `date`.
- `step`, a `bought_step`, holds an `origin`, a `step_origin` of `supplier` or `generated`, and the STEP file's `sha256`. It needs a `url`, which needs `accessed`, or an `artifact`. A generated STEP needs `verified`, a `Common.source`. A second conditional of `bought_step` holds the `url` of `verified`, when it names one, to `Common.public_url`. A `Common.source` url anywhere else keeps its rule. The conditional sits in a `then`, so the CEL scope still types `verified` as a `Common.source`. A STEP named by its sha256 and its url, with no artifact, validates, and its bytes are never checked (FR-015).
- Each `url` the change adds is a `Common.public_url`, which refuses userinfo, and each `artifact` is a `Common.artifact_path`, so it is relative to `hw/` and holds no `..` segment.
- A third conditional joins the root `allOf`. It allows `bought_geometry` only with `make_buy: buy`.

The breaking-change check against `main` reports `/allOf/2` as `schema-constrained`. The change still widens the schema. The new `if` needs `bought_geometry`, and a 1.3.0 part is a closed object that doesn't hold it, so the `then` never applies to a 1.3.0 part. With no release tag reachable the check skips, so the widening is argued here and raises the minor version. Spec 005's `parameters` (bead `bhn-e3i7`) shares this bump. `bought_geometry` holds no quantity, so spec 005's `x-dimension` sweep (bead `bhn-o2v1`) has nothing to declare on it. The generated Python model keeps the `anyOf` of `url` or `artifact` as two models, `BoughtStep1` and `BoughtStep2`. It leaves out the `if` conditionals, the `dependentRequired` rules and the `not` of `public_url`. The record store checks each document against its schema before it builds the model. Migration note: none. A part record without `bought_geometry` keeps its bytes and validates.

- A breaking change needs a higher major `x-version` than the schema had at the release tag, for example `1.4.0` to `2.0.0`. The check passes a schema whose major version went up, whatever else changed.
- An additive change raises the minor version. A fix that changes no accepted instance, for example a description, raises the patch version. The check doesn't enforce minor and patch bumps.

## Provisional contracts

`record/staged-build.schema.json` (version `0.1.0`) is provisional. It is `build.json`, the complete mark of a staged build under `.benchhand/staging/<job-id>/`, and its copy in the version that seals the build (spec 003, FR-054). It requires all six fields: `job_id`, `completed_at`, `inputs`, `outputs`, `binaries` and `parts`. `binaries` and `parts` may be empty, and the contract refuses any other key. Its sha256 in RFC 8785 canonical JSON is the build digest, a different value from the version digest. Spec 003 owns it. Migration note: none, because no file of this shape existed before.

`record/label-claim.schema.json` (version `0.1.0`) is provisional. It is a label claim, `.benchhand/sealed/versions/<V>.<sha12>.claim.json`, which a seal writes beside its version folder (spec 003, FR-016, FR-024 and FR-059, owner answer 003-Q1). `<sha12>` is the first 12 hex digits of `manifest_sha256`. The claim requires three fields and refuses any other key:

- `version`, the label
- `manifest_sha256`, the version digest
- `build_digest`, the build digest

Two seals of one label leave two claims with different file names. A git merge keeps both, and validation can name each seal. Spec 003 owns it. Migration note: none, because no file of this shape existed before.

`record/seal-intent.schema.json` (version `0.1.0`) is provisional. It is a seal intent, `.benchhand/staging/<job-id>/seal.json`, which a seal writes before its commit point (spec 003, FR-057, FR-059 and FR-060, analyze check C1). Recovery reads it to complete an interrupted seal without the database. The intent requires `version`, `manifest_sha256`, `build_digest` and `carried`, and refuses any other key. `carried` may be empty. Each carried check requires three fields:

- `kind`, which refers to the whole `BundleKind` of `record/bundle-manifest`. A `not` refuses `versions`, because a version is never a carried check.
- `subject`, one path segment with no NUL, never `.` or `..`.
- `staged_manifest_sha256`, the sha256 of the staged result's `manifest.json`.

The generated Python model drops the `not` rules and `uniqueItems`, so `benchhand_contracts.SealIntent` checks each intent it builds against the published schema. The seal writes `carried` in order of `kind`, then `subject`, with each pair once: a tool rule, not a schema rule. Spec 003 owns it. Migration note: none, because no file of this shape existed before.

`record/service-scope.schema.json` (version `0.1.0`) is provisional. It is the service-class table, which ships once as package data, `benchhand_core/record/evidence/data/service-scope.yaml` (spec 007, FR-032, research R2). It requires `always_in_scope`, a list of obligation family prefixes, and `classes`, which maps each service class to a `ServiceClassPolicy`. A policy requires five fields and refuses any other key:

- `families`, a list of family prefixes, or `all`
- `levels` and `claims`, each a non-empty set of `record/common`'s `evidence_level`
- `trial` and `waivers`, each a boolean

A class key must be a `record/common` `service_class`, and a `not` refuses `unknown`. That the keys are every other class is a loader rule, not a schema rule. The generated Python model drops the `not` and `uniqueItems`, so a reader checks the file with `benchhand_contracts.violations`. It is provisional because the prototype's PR #347 changes the service-class scope, and a port of that PR is expected to change the table. Spec 007 owns it. Migration note: none, because no record holds the table.

`record/trial.schema.json` (version `0.1.0`) is provisional. It is `hw/trials.yaml`, the trials of a project (spec 001, FR-073; [the flow contract delta](flow-hybrid-delta.md)). It holds `trials`, at least one. A trial requires these fields and refuses any other key:

- `id`, such as `TRL-001`, and `requirement`, the requirement it verifies;
- `version`, the candidate version it ran on;
- `revision`, with `id`, a `Common.revision`, and `manifest_sha256`, the version digest of the trial's version;
- `specimen`, with `id`, a `Common.nonblank_text`, and `made_from`, the sealed bundle the specimen was made from: a `bundle` path, under `.benchhand/sealed/` or a legacy `hw/` path, and the sha256 of its `manifest.json`;
- `conditions` and `observed`, each a `Common.nonblank_text`;
- `result`, the new union `trial_result`: `pass`, `fail` or `inconclusive`.

It may also name a `decision`. The two sha256 values bind the revision and the specimen to seals, so validation can check that each is known. A name alone doesn't identify what was tested. Validation refuses a trial in these cases:

- the revision's digest isn't the verified digest of its version;
- the specimen's bundle doesn't verify, has another sha256 or is bound to another version.

The schema only checks that `revision.id` is a well-formed revision. Trials are due before freeze as well as before issue. A trial due before issue must name the revision being issued, `flow.release_purpose.revision`, and the release step checks that (bead `bhn-9fbb`). No sealed manifest records a specimen id, so the specimen is bound by its bundle only. Validation also refuses a trial whose seals it can't read, a cited decision with no readable record, and a trial id that the file repeats. The schema sets no maximum. Validation refuses more than 1,000 trials, and a `conditions` or `observed` longer than 4,000 characters. Spec 009's limit registry will hold both limits (bead `bhn-ektj`). Until a seal reader serves those checks (bead `bhn-sqtk`), validation refuses every trial as unverified. The release step decides which trials count (bead `bhn-9fbb`). Spec 001 owns the contract. Migration note: none, because no file of this shape existed before.

`envelope/envelope.schema.json` (version `0.3.0`) is provisional. It is the result of every MCP tool call ([result envelope](envelope.md)). Phase 2 fills its `next_actions` from the flow engine, and Phase 3 gives each tool's `payload` its own schema. Version `1.0.0` comes with the MCP tools. Version `0.2.0` is a breaking change, made while the schema is provisional (spec 008, FR-002 to FR-004). It adds the required `warm` and the optional `warm_reason`, which is required when `warm` is false and has at most 200 characters. It also adds `not_assessed` to `verdict`. Migration note: every producer sets `warm`, with `warm_reason` set to `no provider ran` when no provider ran. Every consumer accepts `not_assessed`. No instance of `0.1.0` was published, and no release tag reachable from `HEAD` holds the schema, so the breaking-change check skips it. Version `0.3.0` is additive (spec 008, FR-045 and FR-046). It adds the optional `provenance`, a `$ref` to `tool/provenance`'s `ProvenanceStamp`, which spec 011's provenance step fills. `EnvelopeNextAction.tool` refers to `tool/descriptor`'s `ToolName` in place of a pattern of its own. The pattern is the same, so that change alone is a patch, and the two share one minor bump. Migration note: none, because the stamp is optional and the tool names the envelope accepts didn't change. Two changes reach consumers. A next action with an invalid tool name is still refused at `/next_actions/0/tool`, but the failing keyword is now `tool/descriptor.schema.json#/$defs/ToolName/pattern`, and Ajv's `schemaPath` is `../tool/descriptor.schema.json#/$defs/ToolName/pattern`. A consumer pinned to the closed `0.2.0` schema refuses an envelope that carries `provenance`.

`flow/flow.schema.json` (version `0.3.1`) is provisional. It is the shape of `flow.yaml` ([flow definition](flow.md)), and Phase 2 writes the file and its interpreter. Its `ApprovalScope`, `ApprovedItem`, `ApprovedItemState` and `reapproval_scope` carry `x-status: provisional` as well, because Phase 2's scoped approvals (ADR-0019) own them. `GateDecisionRequest.channel` refers to the decision record's channel, written in place in `record/decision.schema.json`, so the decision schema didn't change. Its `by` and `quote` are `NonblankText`, so `record/common`'s `text` didn't change either. `flow/rules.schema.json` (version `0.1.1`) is provisional too. It is the shape of a `*.celpolicy` rule-list file in the restricted cel-policy profile of ADR-0020. `flow.yaml` and a policy contribution refer to these files by kind. On 2026-11-27 it gained a choice's optional `explanation`, on every choice of a list or on none. No release tag reachable from `HEAD` holds the schema, so the breaking-change check skips it. Version `0.1.0` was never published, and the schema stayed at `0.1.0`. Version `0.1.1` changed its description: each list compiles into its own bundle, beside the list, or under `.benchhand/rules/` for a project's list (spec 002). It also adds a `not` to `RuleListFile` that refuses a control character, as `provider/protocol` 1.1.1 does for `Sha256`. Migration note: none. `flow/flow.schema.json` 0.2.0 added the optional `stage_checks` and a stage's optional `outputs` (spec 001). The change is additive, so it raised the minor version. No flow file exists outside this repository, and the prototype fixture stays valid, so nothing migrates. `flow/flow.schema.json` 0.2.1 moves `NonblankText` to `record/common` as `nonblank_text` and keeps the name as a bare `$ref`. The alias rule reads it as unchanged, and the generated Python model and TypeScript type don't change. The description moved, so the patch version goes up. Migration note: none. `flow/flow.schema.json` 0.3.0 adds the hybrid profile of [the flow delta](flow-hybrid-delta.md) in one bump (spec 001, FR-066, FR-068, FR-070, FR-072 and FR-074). It adds the optional `phases`, `commitments`, `check_evidence` and `finding_routes`, and an optional `asks_user` on both gate kinds, whose absence means true. `commitments` needs all four of `brief`, `approach`, `freeze` and `issue`. A brief lists exactly `requirement` and `verification`, and an approach exactly `variant`, `scores` and `interface`, in any order. A freeze or issue lists none. The keys of `commitments` refer to `record/decision`'s `commitment_kind`, and the keys of `check_evidence` to `flow/activation`'s `CheckId`. Every new field is optional, so a 0.2.1 flow and the prototype fixture stay valid, and the breaking-change check finds no breaking change. The rules that refer across the file belong to the flow loader, in bead `bhn-mol-g7o.4`. Each stage sits in exactly one phase, and each commitment on its gate. A flow with `phases` sets `asks_user` on every human step, and never false on a commitment gate. Each route names a declared stage and role, and no smoke sweep matches a full sweep's entry. Migration note: none. `flow/flow.schema.json` 0.3.1 changes only its example, with no shape change (bead `bhn-eosu`). The example now type-checks against spec 002's real scopes. Its release stage check reads `gates.items`, as `flow/activation` 0.5.0 requires. Its `layout_freeze` human requirement drops the `approvals` clause, because no scope declares `approvals` or `answer.confirms` until spec 16 adds them. Migration note: none.

`flow/activation.schema.json` (version `0.5.1`) is provisional. Its models are the activations of the flow's CEL expressions, one for each standalone slot of `flow.yaml` and each rule-list kind ([activations](flow.md#activations); spec 001, FR-001, FR-004, FR-045, FR-057, FR-059, FR-060, FR-070, FR-071 and FR-072). The root accepts any value, and the models are its `$defs`. Spec 002's flow and rule-list scopes point at them. `GateActivation` and `StageCheckActivation` hold the commitment state of `record/product` 1.2.0's commitments. Version `0.2.0` adds `CommitmentFacts.changed`, an optional list of the basis items that changed since the commitment, each a `$ref` to `record/product`'s `basis_item_name` (spec 001, FR-069). It's a minor change because the new property is optional. The breaking-change check against `main` reports no breaking change. A rule types each item as a string, because `cel_scopes` now maps a union of string branches to `string` ([ADR-0020, amended 2026-12-01](../adr/0020-cel-rule-pipeline.md#structural-scopes)). The trial facts join later, as a minor bump, once `record/trial` is on `main` (`bhn-8vwk`). Version `0.3.0` adds `VersionFacts.findings`, an optional `VersionFindings` message that wraps the version's findings (spec 001, FR-070 and FR-071). Each `FindingFacts` takes its identity, severity and outcome from `record/common`'s finding. It takes its `producer` and `status` from `record/manufacturing-findings` 1.2.0's `producer_bundle` and `finding_status`, and its `decision` from `record/common`'s `decision`, as the disposition does. Its `activity` comes from `flow/flow`'s `FlowActivity`, the type of `FindingRoute.activity`. `finding_status` leaves out `accepted_not_verified`, so a finding can't carry it. `attempts` is an optional integer of at least 0, with no maximum in the contract, and stays unfilled until `bhn-7vgp` computes it. The change is minor, because every new property is optional, and the breaking-change check against `main` reports no breaking change. Version `0.4.0` adds `VersionFacts.provisional_checks`, an optional `ProvisionalChecks` message whose `items` are the fast checks a staged gate's provisional step requires, each a `CheckId`, from the pinned `checks_by_iteration` list at the `provisional` iteration (spec 001, FR-014). It sits beside `expected_checks`, which holds the full, design-freeze and release iterations. The list is wrapped in a message, so `has(version.provisional_checks)` tells a set not yet derived from an empty one, and the shipped profiles refuse the provisional step while it is absent. `bhn-bmzl` fills it. The change is minor, because the new property is optional, and the breaking-change check against `main` reports no breaking change. Version `0.5.0` is a breaking change, made while the schema is provisional (spec 002, FR-001 and FR-002, bead `bhn-eosu`). Each top-level field of an activation becomes one variable of its CEL scope, and a scope variable must be a CEL primitive or a message, never a list or a map ([spec 002's data model](../../specs/002-cel-rules-pipeline/data-model.md#finding-codes), `cel.profile.unknown_type`). So each top-level list or map is now wrapped in a message of its own, under the same field name, as `ProvisionalChecks` already was. A list moves to `items` and a map to `entries`:

- `GateActivation` and `StageCheckActivation`: `gates` is a `GateStates`, `unconfirmed_decisions` an `UnconfirmedDecisions` and `commitments` a `CommitmentStates`; `GateActivation.decisions` is a `DecisionRecords`;
- `ChecksByIterationActivation`: `stage_order` is a `StageOrderEntries`, `gates` a `GateApprovalEntries` and `stale` a `StaleFamilies`;
- `FidelityActivation`: `stage_order` is a `StageOrderEntries`.

Each wrapper refers to the item type it held before, so no item changed. The breaking-change check against `main` reports these eleven fields. No activation is stored, so no file migrates. An expression reads a list through `items`, as in `decisions.items.exists(...)`, and the shipped `flow.yaml` and `hybrid.yaml` now read it so. Migration note: a project flow profile or rule list that reads one of these fields reads it through `items` or `entries` from version `0.5.0`.

`flow/activation.schema.json` 0.5.1 makes `CheckId` a bare `$ref` to `common/check`'s `check_id` (bead `bhn-gr0m`). The published name stays and the pattern is unchanged, so every activation accepts the same instances. The alias rule reads the move as unchanged, and the breaking-change check against `main` reports no breaking change. The description moved, so the patch version goes up. Migration note: none.

`flow/view.schema.json` (version `0.2.0`) is provisional. `PhaseView` is the read-only data of one phase's view (spec 001, FR-066 and FR-067; [the flow delta](flow-hybrid-delta.md)). It is a `oneOf` of five variants, one per value of `flow/flow`'s `FlowPhaseView`, and `view` tells them apart. Each variant holds `phase`, a `$ref` to `flow/flow`'s `FlowPhase`. An `if`/`then` on the variant requires the phase's `view` to equal the variant's `view`, because FR-067 names one view for each phase. Each variant holds three more fields:

- `decisions_on_version`, each item a `gate_decision` or `design_decision` of `record/decision`;
- `accepted_not_verified`, each item a `flow/activation` `ResultFacts`;
- `findings_by_route`, each group naming an optional `flow/flow` `FlowActivity`, with at least one `flow/activation` `FindingFacts`. The builder groups the findings by `FindingFacts.activity`, which already holds the route table's result, and doesn't route them again. A group without an activity holds the findings that no route matches.

The obligations variant adds `record/requirements` and the rows of `record/verification-row`. The risks and options variant adds `record/requirements` and `record/manufacturing-selection`. The trials variant adds the trials of `record/trial` 0.1.0, each a `$ref` to its `trial`. Each field is a `$ref` to its owner, and every object is closed. The generated Python model drops the `if`/`then`, so a reader checks that the two tags agree with `benchhand_contracts.violations`. The Ajv validator checks it as well. The view holds record fields and the profile's labels, and no prose of its own. Several fields wait on contracts that aren't on `main` yet:

- `blockers` and `commitments` wait on `flow/transition` (`bhn-p7y1`).

Each joins in a later version. Which tool returns the view is still open. Migration note: none, because no file of this shape existed before.

`flow/view.schema.json` 0.2.0 adds the data of the iterations and coverage and packets variants, as FR-067 now names it (spec 001, FR-067 as amended 2026-12-03, and FR-072; bead `bhn-1w2n`). Each field is a `$ref` to its owner:

- The iterations and coverage variant adds `iterations`, each a `flow/activation` `ExpectedCheckFacts`, and `coverage`, each a `flow/activation` `ResultFacts`.
- The packets variant adds `packets`, each a `record/manufacturing-check-result`, at most 3,200. That is the ceiling of the registry entry `flow.max_view_packets`, whose default is 200. It also adds the entry criteria, the facts FR-072 reads for an issue: `release_checks` (`ExpectedCheckFacts`), `release_results` (`ResultFacts`), `failed` (`CheckId`, each once) and `outputs` (`OutputFacts`).

The packets variant's `then` narrows each `release_checks` item to the `release` iteration, because a `$ref` takes no sibling constraint. The generated Python model drops that `then` as well. Every new field is required and may be empty. The change is breaking, made while the schema is provisional: the breaking-change check against `main` reports the newly required fields of the two variants. No builder gives the view yet, so no instance of `0.1.0` exists. Migration note: none.

`flow/migration.schema.json` (version `0.1.0`) is provisional. Its root, `MigrationInput`, holds the arguments of `flow.migrate`, a write tool (spec 001, FR-075). The root carries the `flowMigrateTool` descriptor, behind the `flow-migration` flag, and the payload is `MigrationResult`: whether the call made the move, and the `MigrationPreview` it judged. The preview holds the status, a section for each part that FR-075 names, the gate decisions the move leaves as they are, the unscoped acceptances, the findings and `preview_sha256`. Each section holds `available` and, only when it is true, its `value`. An `if`, `then` and `else` on the section require the value when it is available and refuse it when it isn't, so a section the engine can't show is never an empty list. The phase is `flow/flow`'s `FlowPhase`, a commitment is `record/product`'s `commitment`, a state is `flow/activation`'s `CommitmentFacts`, and a finding is `common/finding`'s `Finding`, each by `$ref`. `preview_sha256` binds the whole preview, the project it read included. An `if` and `then` make the input's `preview_sha256` required with `apply: true`. The generated Python model leaves out every `if`, `then` and `else`, so a caller checks the raw value with `benchhand_contracts.violations`. Migration note: none, because the contract is new.

`common/cel.schema.json` (version `0.1.1`) is provisional. It is the one CEL expression type (ADR-0014). Every CEL field refers to it by `$ref`, which is how the flow interpreter finds the expressions, and the generator refuses a string or a list of strings whose description says CEL. The type has no `format`: `jsonschema lint` refuses a format outside the specification, prefixed or not. Version `0.1.1` changed only its description: a rule list compiles into its own bundle, and the host compiles a project's own list when its bundle is missing or stale (spec 002). Migration note: none.

`cel/scope.schema.json`, `cel/profile.schema.json`, `cel/bundle.schema.json` and `cel/settings.schema.json` (each version `0.1.0`) are provisional. They are the rule-scope file, each scope's environment profile manifest, each rule list's bundle with the `RuleListCompile` record of one compile, and the `cel` table of `benchhand.toml` ([CEL rules pipeline](cel.md); spec 002, FR-011). They move to `1.0.0` in Phase 3, when spec 009's `rules.compile` payload refers to the bundle contract and a provider can ship bundles. Migration note: none, because no file of these shapes existed before.

`policy/contribution.schema.json` (version `0.1.1`) is provisional. It is what a policy provider adds to the flow ([policy](policy.md#provider-contributions)). Phase 2 builds the merge in the flow interpreter, in the composition the owner decided on 2026-11-27 (ADR-0020, "Open items"), and the provider protocol's `policy/evaluate` result doesn't refer to it yet. Version `0.1.1` changes only its example, with no shape change (bead `bhn-eosu`). Its `design_freeze` requirement now reads `record.bom.reconciled`, a field the gate scope declares. It replaces `record.verification`, which `Flow.Activation.RecordFacts` doesn't hold. Migration note: none.

`tool/descriptor.schema.json` (version `0.1.0`) is provisional. It is what each benchhand tool declares about itself: name, access, stage-gate class, execution mode and MCP annotations. The spec that owns a tool writes its descriptor as a TypeSpec `const` on the tool's input model, as the `x-tool` extension, beside `x-tool-payload`, which names the payload contract (spec 011, research R2). `NoArguments` and `NoPayload` are the closed empty objects for a tool without arguments or without a payload of its own.

`tool/registry.schema.json` (version `0.1.0`) is provisional too. It is the list of built tools that the generator lifts from those extensions, and nothing else writes it. Both move to `1.0.0` when spec 24 registers the first MCP tools in Phase 3.

`tool/provenance.schema.json` (version `0.1.0`) is provisional too, and is a result's provenance stamp (spec 011, FR-048 to FR-052). It names the tool, or the sha256 of an unknown tool name, with the benchhand version and the tool's input and payload contracts. It holds the arguments digest, each input file's digest by project-relative path or by named root, each provider's name, version and code digest, and the cache flag. It holds no time and no call id, and `inputs[].path` refers to `common/finding`'s `ProjectPath`, the rule of `Finding.path`. Spec 008 places the stamp in the envelope as `provenance` (`envelope/envelope` 0.3.0), and the stamp moves to `1.0.0` with the descriptor and the registry. No stamp existed before this contract, so the migration note is none.

`tool/audit.schema.json` (version `0.1.0`) is provisional too. `AuditEntry` is one line of the tool-call audit (spec 011, FR-043 to FR-047). It names the tool, or the sha256 of an unknown tool name, with the tool's access and stage-gate class. It also holds the time, the call id, the arguments digest, the status, a refusal's reason code, the finding codes, the duration, the job id and the provenance stamp. Each field refers to the shared scalar of its owner: `Timestamp` and `JobId` of `jobs/job`, `ToolName`, `Access` and `StageGateClass` of `tool/descriptor`, `Sha256` of `provider/protocol`, `EnvelopeStatus` of `envelope/envelope` and `FindingCode` of `common/finding`. The object is closed, so it refuses an argument value or a free-text reason. An unknown tool name's entry has status `error`, and its provenance stamp, when present, also names the tool only by its sha256 and holds no arguments digest. A refused entry with findings has a `reason_code`, and only such an entry has one. That the code is the first finding code is a producer rule, which `benchhand_contracts.AuditEntry` checks. `AuditSettings` is the `audit` table of `benchhand.toml`, which spec 009 composes into `config/benchhand.schema.json`: `retention_days`, `budget_bytes`, `rotate_bytes` and `lock_wait_ms`, each at least 1. The ceilings, and the rule that `rotate_bytes` is at most `budget_bytes`, are in spec 009's limit registry, not in the schema. It moves to `1.0.0` with the descriptor and the registry. Migration note: none, because no audit existed before this contract.

`config/benchhand.schema.json` (version `0.2.0`) is provisional. It is the shape of `benchhand.toml`, the user's file and the project's (spec 009, FR-061 to FR-063). The object is closed: the contract refuses an unknown table or key. Version `0.1.0` holds no table yet. Each table is another spec's settings model, every table is optional, and each lands as an additive minor version: spec 011's `audit`, spec 004's `jobs` and spec 010's `providers`. Migration note: none, because no `benchhand.toml` existed before this contract. Version `0.2.0` adds the optional `providers` table, a `$ref` to `provider/settings`'s `ProviderSettings` with no field copied (spec 009, FR-062; spec 010, FR-044). Its `manifests` items are a relative path or a `PinnedManifest`. The project authority rule is the loader's, not the schema's (FR-061). A location that only a project's file names, a pin included, is refused with `settings.provider_unauthorized` and never handed to discovery. A location in the user's file is handed over only once it resolves under its root. The change is minor, because the new table is optional. Migration note: none, because a `0.1.0` file holds no table.

`provider/settings.schema.json` (version `0.1.0`) is provisional. It is the `providers` table of `benchhand.toml`, which spec 009 composes into `config/benchhand.schema.json` (spec 010, FR-044). It holds the manifests a file adds, each a relative path or a path pinned to its `sha256`, which may be absolute. It also holds the deadline overrides, by hook method or by provider and hook method, and the two class defaults of a hook's deadline (FR-019, FR-042). The ceilings of the deadlines are in spec 009's limit registry, not in the schema. It moves to `1.0.0` with the provider host in Phase 4. Migration note: none, because no `providers` table existed before this contract.

`env/doctor.schema.json` (version `0.1.0`) is provisional. Its root, `DoctorInput`, holds the arguments of `env.doctor`, which `benchhand doctor` and the MCP tool share (spec 009, FR-019 to FR-031). The root carries the `envDoctorTool` descriptor, and the payload is `DoctorReport`. The report's `status` is `pass`, `fail` or `unknown`, and it covers the required checks only (FR-022):

- `fail` when a required check fails;
- otherwise `unknown` when a required check is unknown, or when every required check is skipped;
- otherwise `pass`. A required check that warns or is skipped counts toward `pass`.

An optional check never changes the status, and FreeCAD's check is optional (FR-028). An aggregate that couldn't be assessed is `unknown`, the envelope's shared verdict, and never `not_assessed`. Each `DoctorCheck` has a status from `CheckStatus`. An `if` and `then` ask a `skip` or an `unknown` for its `reason`, and a second pair asks a `warn`, a `fail` or an `unknown` for its `fix`. A check's `id` follows the finding code's segments, so `doctor.<id>.<status>` is a finding code. The doctor service maps a provider name's hyphens to underscores. The check doesn't hold the warm-up state yet, because spec 010's state model hasn't merged. A minor version adds `warm` as a `$ref` to it (bead `bhn-84ii`). The generated Python model leaves out the conditionals. Migration note: none, because the contract is new.

`env/setup.schema.json` (version `0.1.1`) is provisional. Its root, `SetupInput`, holds the arguments of `env.setup`, the admin tool that `benchhand setup` runs (spec 009, FR-032 to FR-039). The root carries the `envSetupTool` descriptor, and the payload is `SetupResult`. The result's `plan_sha256` binds what the user reviewed (FR-067). It covers the `project_root`, each step's `destination` and `branch`, and each download's `url` and `sha256`. An `if` and `then` make the input's `plan_sha256` required with `apply: true`. Both digests are `Provider.Protocol.Sha256`, and a download's `url` is `Common.Url.https_url`. `apply` without `consent`, and `download_freecad` without `consent`, pass the contract, and the body refuses them with `setup.consent_missing`. An `allOf` of conditionals asks a `skipped` step for its `skip_reason` and a `failed` step for its `fix`. It holds a `manual` step at `planned` and refuses a `destination` on it. It requires `branch` on the main-line step, `record.main_line`, and refuses it on any other step. The generated Python model leaves out every `if` and `then`, so a caller checks the raw arguments with `benchhand_contracts.violations`, as the chain's validation step does. Migration note: none, because the contract is new.

`env/setup.schema.json` 0.1.1 changes only an example. Its skipped step that needs FreeCAD is now `provider.environment.freecad`, the FreeCAD provider's environment, in place of a FreeCAD addon step. Spec 015's environment build installs a FreeCAD provider's addons, so setup has no step for them (spec 015 Q1, owner sign-off 2026-12-03). The schema accepts the same instances as before.

`rules/compile.schema.json` (version `0.1.0`) is provisional. Its root, `RulesCompileInput`, holds the arguments of `rules.compile`, the admin tool that `benchhand rules compile` runs (spec 009, FR-043). The root carries the `rulesCompileTool` descriptor, and the payload is `RulesCompilePayload`. Each `bundles` entry is a `$ref` to spec 002's `Cel.Bundle.RuleListCompile`, and no field of it is copied here (ledger 002-M7). A `then`, under an `if` that every payload meets, narrows each entry's `reason` to `requested`. A `$ref` takes no sibling constraint, which is why the narrowing sits in a `then`. The `env/*` and `rules/*` contracts move to `1.0.0` when spec 24 registers `env.doctor`. Migration note: none, because the contract is new.

## The acceptance digest

The v3 acceptance digest (`evidence_sha256` of `record/evidence-assessment`) covers every source artifact the record names. It also covers the files the prototype's digest covers: the ledgers, `verification.csv`, cited artifacts and bundle manifests, the sealed packet manifests, and every file under `hw/manufacturing/sources/`. The prototype's digest covers only the artifacts that its source readers collect, so a bought part's procurement specification falls outside it. A v3 digest is therefore not byte-compatible with a prototype digest. That is safe: migrate refuses a frozen record whose digest inputs change, and a v3 freeze records a new digest.
