Installed 28 packages in 692ms
# python 3.13.18 Darwin arm64; cel-expr-python 0.1.4, common-expression-language 0.10.0, cel-python 0.5.0

## conformance

### Load gate (primary checker + profile)

| check | result |
|---|---|
| refuses what it must, with the right code | 50/50 |
| admits what it must | 147/147 |
| of the 50 refusals, the Rust binding alone would refuse (syntax only) | 3/50 |

### Paired execution of admitted cases

| group (cases) | cel-expr-python | common-expression-language |
|---|---|---|
| plan (10) | 10/10 | 10/10 |
| plan-rules (6) | 6/6 | 6/6 |
| macro (13) | 13/13 | 13/13 |
| has (6) | 6/6 | 6/6 |
| missing (3) | 3/3 | 3/3 |
| nulls (1) | 1/1 | 1/1 |
| numeric (16) | 16/16 | 16/16 |
| string (8) | 8/8 | 8/8 |
| string-ext (10) | 10/10 | 10/10 |
| list (9) | 9/9 | 9/9 |
| operator (7) | 7/7 | 7/7 |
| time (14) | 14/14 | 14/14 |
| real-decision (6) | 6/6 | 6/6 |
| real-part (4) | 4/4 | 4/4 |
| real-job (8) | 8/8 | 8/8 |
| presence (6) | 6/6 | 6/6 |
| rules-precedence (4) | 4/4 | 4/4 |
| rules-provider (4) | 4/4 | 4/4 |
| rules-fidelity (3) | 3/3 | 3/3 |
| rules-rigor (3) | 3/3 | 3/3 |
| approval (6) | 6/6 | 6/6 |
| **all (147)** | **147/147** | **147/147** |

Both runtimes agree and are right on 147/147 admitted cases.

### CEL semantics (no checker, no profile)

| group (cases) | cel-expr-python | common-expression-language | cel-python |
|---|---|---|---|
| has (2) | 2/2 | 2/2 | 2/2 |
| missing (2) | 1/2 | 2/2 | 2/2 |
| nulls (3) | 3/3 | 3/3 | 2/3 |
| numeric (6) | 6/6 | 6/6 | 2/6 |
| string (2) | 2/2 | 1/2 | 2/2 |
| list (1) | 1/1 | 1/1 | 1/1 |
| time (1) | 1/1 | 0/1 | 1/1 |
| **all (17)** | **16/17** | **15/17** | **12/17** |

### Not passing

| case | layer | result |
|---|---|---|
| `missing.absent_optional_read_is_error` | semantics | cel-expr fail: no error; got bool:True |
| `null.dyn_value_not_null` | semantics | cel-pyth fail: eval error where a value was expected: no_such_overload: ("found no matching overload for Token('RULE', 'relation_eq') applied to '(<clas |
| `num.int_equals_double` | semantics | cel-pyth fail: eval error where a value was expected: no_such_overload: ("found no matching overload for Token('RULE', 'relation_eq') applied to '(<clas |
| `num.int_less_than_double` | semantics | cel-pyth fail: eval error where a value was expected: no_such_overload: ("found no matching overload for Token('RULE', 'relation_lt') applied to '(<clas |
| `num.typed_int_greater_than_double` | semantics | cel-pyth fail: eval error where a value was expected: no_such_overload: ("found no matching overload for Token('RULE', 'relation_gt') applied to '(<clas |
| `num.int_in_double_list` | semantics | cel-pyth fail: eval error where a value was expected: no_such_overload: ('no such overload', <class 'TypeError'>, ("no such overload: DoubleType(2.0) <c |
| `str.size_counts_codepoints` | semantics | common-e fail: got int:10, want int:6 |
| `time.get_hours_in_zone` | semantics | common-e fail: eval error where a value was expected: no_such_key: Undefined variable or function: 'getHours'. Check that the variable is defined i |

## adapter checks

| check | result | detail |
|---|---|---|
| startup fails when the primary cannot be imported | pass | primary_unavailable |
| a root union without a named variant is refused | pass | scope job_root_union_unnamed refused with root_union |
| activation: a required field missing | pass | missing_required: part.PN |
| activation: a required field null | pass | null_required: part.PN |
| activation: a field the contract does not have | pass | unknown_field: part.nonsense |
| activation: a string where an integer is declared | pass | bad_type: part.PN must be a string |
| activation: an undeclared variable | pass | unknown_variable: 'x' is not a variable of scope part |
| a JSON null on an optional field reads as absent on both runtimes | pass | {'cel-expr-python': False, 'common-expression-language': False} |
| an omitted root variable after a populated activation errors, no stale value | pass | {'cel-expr-python': 'other', 'common-expression-language': 'no_such_key'} |
| 8 threads, 200 activations: no cross-talk on either runtime | pass | {'cel-expr-python': 200, 'common-expression-language': 200} |
| 2**53+1 is exact in a typed int64 field (the dyn-field result is reported, not asserted) | pass | primary: {'typed == 2**53+1': True, 'typed == 2**53': False, 'dyn == 2**53+1': True, 'dyn == 2**53': True} |

11/11 adapter checks pass.

## bench

| step | time | per eval |
|---|---|---|
| load gate: primary compile + profile, 50 rules | 21.5 ms |   |
| primary compile alone, 50 rules | 2.0 ms |   |
| cel-expr-python: load 50 admitted rules | 0.0 ms |   |
| cel-expr-python: 200 parts, first match (9522 evals, bind 7.7 ms) | 42.0 ms | 4.4 µs |
| common-expression-language: load 50 admitted rules | 2.3 ms |   |
| common-expression-language: 200 parts, first match (9522 evals, bind 2.7 ms) | 280.2 ms | 29.4 µs |

## types

| check | route B: JSON Schema to descriptors | route A: TypeSpec to protobuf to protoc |
|---|---|---|
| right field | compiles | compiles |
| `version.fast_check` (the plan's typo) | refused: 1:8: undefined field 'fast_check' not found in struct 'bh.ac | refused: 1:8: undefined field 'fast_check' not found in struct 'bh.ac |
| `c.statuz` inside a macro | refused: 1:29: undefined field 'statuz' not found in struct 'bh.act.C | refused: 1:29: undefined field 'statuz' not found in struct 'bh.act.C |
| `c.status == 1` (string vs int) | refused: 1:37: found no matching overload for '_==_' applied to '(str | refused: 1:37: found no matching overload for '_==_' applied to '(str |

| `has(answer.present)`, `present: false` | result |
|---|---|
| route A (protobuf from TypeSpec, implicit presence) | False |
| route B (JSON Schema, presence-tracked) | True |

### Contract inventory (all published contracts, every root variant)

| contract | root variants | fields | lossy fields |
|---|---|---|---|
| common/finding.schema.json | 1 | 7 | 0 |
| jobs/job.schema.json | 2 | 31 | 0 |
| provider/manifest.schema.json | 1 | 29 | 1 |
| provider/protocol.schema.json | 4 | 81 | 7 |
| record/assembly.schema.json | 1 | 187 | 12 |
| record/bom-row.schema.json | 1 | 17 | 1 |
| record/bundle-manifest.schema.json | 1 | 4 | 0 |
| record/common.schema.json | 1 | 143 | 14 |
| record/decision.schema.json | 2 | 25 | 0 |
| record/drawing.schema.json | 1 | 147 | 5 |
| record/evidence-assessment.schema.json | 1 | 49 | 3 |
| record/interfaces.schema.json | 1 | 191 | 22 |
| record/manufacturing-capabilities.schema.json | 1 | 162 | 17 |
| record/manufacturing-check-result.schema.json | 1 | 96 | 6 |
| record/manufacturing-evidence.schema.json | 1 | 64 | 3 |
| record/manufacturing-findings.schema.json | 1 | 11 | 1 |
| record/manufacturing-guideline.schema.json | 1 | 57 | 1 |
| record/manufacturing-materials.schema.json | 1 | 108 | 10 |
| record/manufacturing-selection.schema.json | 1 | 183 | 16 |
| record/part.schema.json | 1 | 373 | 41 |
| record/policy.schema.json | 1 | 6 | 0 |
| record/product.schema.json | 1 | 314 | 52 |
| record/requirements.schema.json | 1 | 73 | 3 |
| record/verification-row.schema.json | 1 | 5 | 0 |
| **24 contracts** | | **2363** | **215** |

### The scopes the suite uses

| scope | variables | messages | lossy fields |
|---|---|---|---|
| gate | version: Version, full_check: Check, prev_human_gate: HumanG | 5 | 0 |
| void | stages: list(StageInfo), void_stage: StageInfo | 1 | 0 |
| rule | stage: string, iteration: string, part: Part, parts: list(Pa | 5 | 0 |
| approval | stage: string, items: list(Item) | 1 | 0 |
| scratch | n: int, k: int, d: double, s: string, b: bool, ns: list(int) | 1 | 0 |
| decision_gate | decision: decision_gate_decision | 2 | 0 |
| decision_design | decision: decision_design_decision | 1 | 0 |
| decision_any | decision: decision_any_decision | 4 | 0 |
| part | part: part_part | 59 | 41 |
| job_record | job: job_JobRecord | 3 | 0 |
| job_handle | job: job_JobHandle | 2 | 0 |
| job_any | job: job_any_job | 5 | 0 |

