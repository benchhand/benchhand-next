# python 3.13.18 Darwin arm64; cel-expr-python 0.1.4, common-expression-language 0.10.0, cel-python 0.5.0

## conformance

| group (cases) | cel-expr-python | common-expression-language | cel-python |
|---|---|---|---|
| plan (10) | 10/10 | 10/10 | 10/10 |
| plan-rules (7) | 7/7 | 7/7 | 7/7 |
| compile (18) | 18/18 | 12/18 | 12/18 |
| macro (13) | 13/13 | 13/13 | 12/13 |
| has (8) | 8/8 | 8/8 | 8/8 |
| missing (5) | 4/5 | 5/5 | 5/5 |
| nulls (4) | 4/4 | 4/4 | 3/4 |
| numeric (25) | 21/25 | 22/25 | 18/25 |
| string (10) | 10/10 | 9/10 | 10/10 |
| string-ext (10) | 10/10 | 10/10 | 0/10 |
| list (10) | 10/10 | 10/10 | 10/10 |
| operator (7) | 7/7 | 7/7 | 7/7 |
| time (15) | 15/15 | 14/15 | 15/15 |
| **all (142)** | **137/142** | **131/142** | **117/142** |

## not passing, per case

| case | cel-expr-python | common-expression-language | cel-python |
|---|---|---|---|
| `compile.undeclared.function` | pass: undeclared: INVALID_ARGUMENT: ERROR: <input>:1:11: undeclared reference to 'frobnicate' (in container  | late-error: failed only at eval: no_such_key: Undefined variable or function: 'frobnicate'. Check that the variable is defined | late-error: failed only at eval: other: ("undeclared reference to 'frobnicate' (in activation 'Activation(annotations=No |
| `compile.type.string_vs_int` | pass: type: INVALID_ARGUMENT: ERROR: <input>:1:37: found no matching overload for '_==_' applied to '( | no-error: compiled and evaluated to bool:False | late-error: failed only at eval: no_such_overload: ('no such overload', <class 'TypeError'>, ('<class \'celpy.evaluation.CELEvalErr |
| `compile.type.string_plus_int` | pass: type: INVALID_ARGUMENT: ERROR: <input>:1:13: found no matching overload for '_+_' applied to '(s | late-error: failed only at eval: other: Unsupported operation: string + int. CEL does not coerce between types — both op | late-error: failed only at eval: no_such_overload: ("found no matching overload for Token('RULE', 'addition_add') applied to '(<cla |
| `compile.type.bool_and_int` | pass: type: INVALID_ARGUMENT: ERROR: <input>:1:16: found no matching overload for '_&&_' applied to '( | late-error: failed only at eval: no_such_overload: No such overload: the operation is not defined for the given operand types. CEL  | no-error: compiled and evaluated to int:1 |
| `compile.type.macro_on_non_list` | pass: type: INVALID_ARGUMENT: ERROR: <input>:1:1: expression of type 'int' cannot be the range of a co | late-error: failed only at eval: no_such_overload: No such overload: the operation is not defined for the given operand types. CEL  | fail-error: TypeError: 'IntType' object is not iterable |
| `compile.type.method_arg` | pass: type: INVALID_ARGUMENT: ERROR: <input>:1:13: found no matching overload for 'startsWith' applied | late-error: failed only at eval: no_such_key: Undefined variable or function: 'startsWith'. Check that the variable is defined | late-error: failed only at eval: no_such_overload: ('no such overload', <class 'TypeError'>, ('startswith first arg must be str or  |
| `macro.map_with_filter` | pass:  | pass:  | fail-error: ValueError: too many values to unpack (expected 2) |
| `missing.absent_optional_read_is_error` | no-error: no error; got bool:True | pass: other: 'note' | pass: other: ("no such member in mapping: 'note'", <class 'KeyError'>, None) |
| `null.dyn_value_not_null` | pass:  | pass:  | fail-error: eval error where a value was expected: no_such_overload: ("found no matching overload for Token('RULE', 'relation_eq') applied to '(<class 'celpy.c |
| `num.int_plus_double_literals` | pass: type: INVALID_ARGUMENT: ERROR: <input>:1:3: found no matching overload for '_+_' applied to '(in | late-error: failed only at eval: no_such_overload: No such overload: the operation is not defined for the given operand types. CEL  | late-error: failed only at eval: no_such_overload: ("found no matching overload for Token('RULE', 'addition_add') applied to '(<cla |
| `num.typed_int_plus_double` | pass: type: INVALID_ARGUMENT: ERROR: <input>:1:3: found no matching overload for '_+_' applied to '(in | late-error: failed only at eval: no_such_overload: No such overload: the operation is not defined for the given operand types. CEL  | late-error: failed only at eval: no_such_overload: ("found no matching overload for Token('RULE', 'addition_add') applied to '(<cla |
| `num.message_int_plus_double` | pass: type: INVALID_ARGUMENT: ERROR: <input>:1:12: found no matching overload for '_+_' applied to '(i | late-error: failed only at eval: no_such_overload: No such overload: the operation is not defined for the given operand types. CEL  | late-error: failed only at eval: no_such_overload: ("found no matching overload for Token('RULE', 'addition_add') applied to '(<cla |
| `num.int_equals_double` | fail-error: compile error where a value was expected: type: INVALID_ARGUMENT: ERROR: <input>:1:3: found no matching overload for '_==_' applied to '(i | pass:  | fail-error: eval error where a value was expected: no_such_overload: ("found no matching overload for Token('RULE', 'relation_eq') applied to '(<class 'celpy.c |
| `num.int_less_than_double` | fail-error: compile error where a value was expected: type: INVALID_ARGUMENT: ERROR: <input>:1:3: found no matching overload for '_<_' applied to '(in | pass:  | fail-error: eval error where a value was expected: no_such_overload: ("found no matching overload for Token('RULE', 'relation_lt') applied to '(<class 'celpy.c |
| `num.typed_int_greater_than_double` | fail-error: compile error where a value was expected: type: INVALID_ARGUMENT: ERROR: <input>:1:3: found no matching overload for '_>_' applied to '(in | pass:  | fail-error: eval error where a value was expected: no_such_overload: ("found no matching overload for Token('RULE', 'relation_gt') applied to '(<class 'celpy.c |
| `num.int_in_double_list` | fail-error: compile error where a value was expected: type: INVALID_ARGUMENT: ERROR: <input>:1:3: found no matching overload for '@in' applied to '(in | pass:  | fail-error: eval error where a value was expected: no_such_overload: ('no such overload', <class 'TypeError'>, ("no such overload: DoubleType(2.0) <class 'celp |
| `str.size_counts_codepoints` | pass:  | fail-value: got int:10, want int:6 | pass:  |
| `str.ext.lower_ascii` | pass:  | pass:  | fail-error: eval error where a value was expected: other: ("undeclared reference to 'lowerAscii' (in activation 'Activation(annotations=None, packag |
| `str.ext.upper_ascii` | pass:  | pass:  | fail-error: eval error where a value was expected: other: ("undeclared reference to 'upperAscii' (in activation 'Activation(annotations=None, packag |
| `str.ext.replace` | pass:  | pass:  | fail-error: eval error where a value was expected: other: ("undeclared reference to 'replace' (in activation 'Activation(annotations=None, package=N |
| `str.ext.split` | pass:  | pass:  | fail-error: eval error where a value was expected: other: ("undeclared reference to 'split' (in activation 'Activation(annotations=None, package=Non |
| `str.ext.substring` | pass:  | pass:  | fail-error: eval error where a value was expected: other: ("undeclared reference to 'substring' (in activation 'Activation(annotations=None, package |
| `str.ext.trim` | pass:  | pass:  | fail-error: eval error where a value was expected: other: ("undeclared reference to 'trim' (in activation 'Activation(annotations=None, package=None |
| `str.ext.index_of` | pass:  | pass:  | fail-error: eval error where a value was expected: other: ("undeclared reference to 'indexOf' (in activation 'Activation(annotations=None, package=N |
| `str.ext.char_at` | pass:  | pass:  | fail-error: eval error where a value was expected: other: ("undeclared reference to 'charAt' (in activation 'Activation(annotations=None, package=No |
| `str.ext.join` | pass:  | pass:  | fail-error: eval error where a value was expected: other: ("undeclared reference to 'join' (in activation 'Activation(annotations=None, package=None |
| `str.ext.math_greatest` | pass:  | pass:  | fail-error: eval error where a value was expected: other: ("undeclared reference to 'greatest' (in activation 'Activation(annotations=None, package= |
| `time.get_hours_in_zone` | pass:  | fail-error: eval error where a value was expected: no_such_key: Undefined variable or function: 'getHours'. Check that the variable is defined in the cont | pass:  |

## bench

| runtime | compile 50 rules | per rule | 200 parts, first match (evals) | per eval | of which bind (200) |
|---|---|---|---|---|---|
| cel-expr-python | 2.6 ms | 0.05 ms | 38.2 ms (9522) | 4.0 µs | 4.8 ms |
| common-expression-language | 26.8 ms | 0.54 ms | 234.0 ms (9522) | 24.6 µs | 0.2 ms |
| cel-python | 26.5 ms | 0.53 ms | 2715.6 ms (9522) | 285.2 µs | 7.9 ms |

## types

| check | route B: JSON Schema to descriptors | route A: TypeSpec to protobuf to protoc |
|---|---|---|
| right field | compiles | compiles |
| `version.fast_check` (the plan's typo) | error: INVALID_ARGUMENT: ERROR: <input>:1:8: undefined field 'fast_check' not found in  | error: INVALID_ARGUMENT: ERROR: <input>:1:8: undefined field 'fast_check' not found in  |
| `c.statuz` inside a macro | error: INVALID_ARGUMENT: ERROR: <input>:1:29: undefined field 'statuz' not found in str | error: INVALID_ARGUMENT: ERROR: <input>:1:29: undefined field 'statuz' not found in str |
| `c.status == 1` (string vs int) | error: INVALID_ARGUMENT: ERROR: <input>:1:37: found no matching overload for '_==_' app | error: INVALID_ARGUMENT: ERROR: <input>:1:37: found no matching overload for '_==_' app |

field names and repeated flags of Check, HumanGate, Answer, Policy equal in both routes: True

published schemas read and built into a descriptor pool: 24/24
- lossy conversions: 30 object unions merged into one message, 35 mixed unions read as dyn

| expression on the real policy schema | result |
|---|---|
| `gates["parts"].mode == "auto"` | compiles |
| `gates.parts.mode == "auto"` | compiles |
| `gates.parts.modee == "auto"` | field: INVALID_ARGUMENT: ERROR: <input>:1:12: undefined field 'modee' not found in stru |
| `has(gates.parts.decision)` | compiles |
| `default == "ask"` | compiles |
| `defualt == "ask"` | undeclared: INVALID_ARGUMENT: ERROR: <input>:1:1: undeclared reference to 'defualt' (in cont |

