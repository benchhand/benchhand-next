"""The adapter: one load gate on the primary, and executors that run what the gate admitted.

    gate = Gate()                                    # raises PrimaryUnavailable: no weaker gate exists
    scope = gate.scope(types)                        # a TypeSet from schema_types.build_scope
    admitted = gate.admit(expr, scope, returns="bool")   # raises CompileError at load
    program = executor.load(admitted)                # primary, or Rust: only admitted rules reach them
    bound = executor.bind(scope, activation)         # normalises, then converts once
    value = executor.eval(program, bound)            # raises EvalError

Values cross as plain Python: None, bool, int, float, str, bytes, list, dict, datetime, timedelta.
"""

# pyright: reportMissingImports=false
from __future__ import annotations

import datetime as dt
import re
from abc import ABC, abstractmethod
from importlib.metadata import version
from typing import Any

from errors import CompileError, EvalError, PrimaryUnavailable
from gate_profile import ProfileChecker
from schema_types import DYN, Ty, TypeSet, descriptor_pool, normalise

_COMPILE_CODES = [
    ("syntax", r"syntax error|mismatched input|extraneous input|no viable alternative|token recognition"),
    ("undeclared", r"undeclared reference"),
    ("field", r"undefined field|not found in struct"),
    ("type", r"no matching overload|cannot be the operand|cannot be the range|type mismatch|expected type"),
]
_EVAL_CODES = [
    ("no_such_key", r"no such key|key not found|not found in map|undefined field|undefined variable|no_such_field|not.?found"),
    ("div_zero", r"divide by zero|division by zero|modulus by zero"),
    ("overflow", r"overflow|out of range"),
    ("index", r"index out of bounds|out of bounds|index error|list index"),
    ("no_such_overload", r"no such overload|no matching overload|not defined for|unsupported operation"),
]  # fmt: skip


def classify(table: list[tuple[str, str]], message: str, default: str) -> str:
    for code, pattern in table:
        if re.search(pattern, message, re.IGNORECASE):
            return code
    return default


def _first_line(exc: Exception | str) -> str:
    text = str(exc)
    return text.splitlines()[0][:200] if text else type(exc).__name__


def _type_name(t: Any) -> str:
    """The primary's type name in one spelling: bool, int, list<string>, map<string,int>, dyn, bh.act.X."""
    return str(t.name()).replace(" ", "").lower().replace("bh.act.", "bh.act.")


# --- the gate (primary) --------------------------------------------------------------------------


class Scope:
    """A TypeSet bound to the primary's environment."""

    def __init__(self, types: TypeSet, env: Any, classes: dict[str, Any]) -> None:
        self.types, self.env, self.classes = types, env, classes

    @property
    def name(self) -> str:
        return self.types.name


class Admitted:
    """An expression the load gate accepted. Executors take only this."""

    def __init__(self, expr: str, scope: Scope, native: Any, checked: bool) -> None:
        self.expr, self.scope, self.native, self.checked = expr, scope, native, checked


class Gate:
    name = "cel-expr-python"

    def __init__(self, extensions: tuple[str, ...] = ("strings", "math", "lists", "optional")) -> None:
        try:
            import cel_expr_python  # noqa: F401
            import celpy  # noqa: F401  (the profile walks its parse tree)
            import google.protobuf  # noqa: F401
        except ImportError as exc:
            raise PrimaryUnavailable(f"{exc.name} cannot be imported; startup must stop") from None
        self.version = version("cel-expr-python")
        self.extensions = extensions
        self._parser: Any = None

    def scope(self, types: TypeSet) -> Scope:
        from cel_expr_python import cel
        from google.protobuf import message_factory

        pool = descriptor_pool(types)
        variables = {n: self._cel_type(cel, t) for n, t in types.variables.items()}
        env = cel.NewEnv(
            descriptor_pool=pool, variables=variables, extensions=self._extensions(), container=""
        )
        classes = {
            n: message_factory.GetMessageClass(pool.FindMessageTypeByName(f"bh.act.{n.replace('-', '_')}"))
            for n in (self._proto(m) for m in types.messages)
        }
        return Scope(types, env, classes)

    @staticmethod
    def _proto(name: str) -> str:
        return re.sub(r"[^A-Za-z0-9_]", "_", name)

    def _extensions(self) -> list[Any]:
        from cel_expr_python.ext import ext_lists, ext_math, ext_optional, ext_strings

        known = {
            "strings": ext_strings.ExtStrings,
            "math": ext_math.ExtMath,
            "lists": ext_lists.ExtLists,
            "optional": ext_optional.ExtOptional,
        }
        return [known[n]() for n in self.extensions]

    def _cel_type(self, cel: Any, ty: Ty) -> Any:
        simple = {
            "string": cel.Type.STRING,
            "int": cel.Type.INT,
            "double": cel.Type.DOUBLE,
            "bool": cel.Type.BOOL,
            "bytes": cel.Type.BYTES,
            "dyn": cel.Type.DYN,
        }
        if ty.kind in simple:
            return simple[ty.kind]
        if ty.kind == "msg":
            return cel.Type(f"bh.act.{self._proto(ty.name)}")
        inner = self._cel_type(cel, ty.elem or DYN)
        return cel.Type.List(inner) if ty.kind == "list" else cel.Type.Map(cel.Type.STRING, inner)

    def admit(self, expr: str, scope: Scope, returns: str | None = None) -> Admitted:
        """Primary compile, then the result type, then the profile. Any refusal is a CompileError."""
        try:
            native = scope.env.compile(expr)
        except RuntimeError as exc:
            raise CompileError(classify(_COMPILE_CODES, str(exc), "type"), _first_line(exc)) from None
        got = _type_name(native.return_type())
        if returns is not None and got != returns:
            raise CompileError("result_type", f"expression returns {got}, expected {returns}")
        try:
            tree = self._parse(expr)
        except Exception as exc:  # noqa: BLE001 - a parser disagreement is a refusal, not a crash
            raise CompileError(
                "syntax", f"the profile parser refused an expression the primary accepted: {exc}"
            ) from None
        ProfileChecker(scope.types).check(tree)
        return Admitted(expr, scope, native, checked=True)

    def unchecked(self, expr: str, scope: Scope) -> Admitted:
        """Compile without the checker or the profile. Only the CEL-semantics tests use this."""
        try:
            native = scope.env.compile(expr, disable_check=True)
        except RuntimeError as exc:
            raise CompileError("syntax", _first_line(exc)) from None
        return Admitted(expr, scope, native, checked=False)

    def _parse(self, expr: str) -> Any:
        import celpy

        if self._parser is None:
            self._parser = celpy.Environment()
        return self._parser.compile(expr)


# --- executors -----------------------------------------------------------------------------------


class Program:
    def __init__(self, admitted: Admitted, native: Any) -> None:
        self.admitted, self.native = admitted, native


class Bound:
    """An activation, normalised and converted for one executor. Build once, evaluate many programs."""

    def __init__(self, native: Any) -> None:
        self.native = native


class Executor(ABC):
    name: str
    version: str

    @abstractmethod
    def load(self, admitted: Admitted) -> Program: ...

    @abstractmethod
    def bind(self, scope: Scope, activation: dict[str, Any], raw: bool = False) -> Bound:
        """`raw=True` skips normalisation (semantics tests feed shapes the profile would refuse)."""

    @abstractmethod
    def eval(self, program: Program, bound: Bound) -> Any: ...

    def run(self, program: Program, activation: dict[str, Any]) -> Any:
        return self.eval(program, self.bind(program.admitted.scope, activation))


class PrimaryExecutor(Executor):
    name = "cel-expr-python"

    def __init__(self, gate: Gate) -> None:
        self.version = gate.version

    def load(self, admitted: Admitted) -> Program:
        return Program(admitted, admitted.native)

    def bind(self, scope: Scope, activation: dict[str, Any], raw: bool = False) -> Bound:
        from google.protobuf import json_format

        data = activation if raw else normalise(scope.types, activation)
        out = {}
        for var, value in data.items():
            out[var] = _to_message(json_format, scope, scope.types.variables[var], value)
        return Bound(out)

    def eval(self, program: Program, bound: Bound) -> Any:
        from cel_expr_python import cel

        try:
            result = program.native.eval(data=bound.native)
        except RuntimeError as exc:
            raise EvalError(classify(_EVAL_CODES, str(exc), "other"), _first_line(exc)) from None
        if result.type() == cel.Type.ERROR:  # cel-cpp returns an evaluation error as a value
            text = str(result.plain_value())
            raise EvalError(classify(_EVAL_CODES, text, "other"), _first_line(text))
        return result.plain_value()


def _to_message(json_format: Any, scope: Scope, ty: Ty, value: Any) -> Any:
    if ty.kind == "msg":
        cls = scope.classes[re.sub(r"[^A-Za-z0-9_]", "_", ty.name)]
        return json_format.ParseDict(value, cls(), ignore_unknown_fields=False)
    if ty.kind == "list" and ty.elem and ty.elem.kind == "msg":
        return [_to_message(json_format, scope, ty.elem, v) for v in value]
    return value


class RustExecutor(Executor):
    """Executes admitted programs. It checks nothing: compile() here is a parse for the binding."""

    name = "common-expression-language"

    def __init__(self) -> None:
        self.version = version("common-expression-language")

    def load(self, admitted: Admitted) -> Program:
        import cel

        if not admitted.checked:
            return Program(admitted, cel.compile(admitted.expr))  # semantics tests only
        return Program(admitted, cel.compile(admitted.expr))

    def bind(self, scope: Scope, activation: dict[str, Any], raw: bool = False) -> Bound:
        return Bound(dict(activation) if raw else normalise(scope.types, activation))

    def eval(self, program: Program, bound: Bound) -> Any:
        import cel
        from cel.stdlib import add_stdlib_to_context

        try:
            ctx = cel.Context()  # one per evaluation: nothing carries over from the previous activation
            add_stdlib_to_context(ctx)
            ctx.update(bound.native)
            return program.native.execute(ctx)
        except Exception as exc:  # the binding raises TypeError, RuntimeError, ValueError, OverflowError
            raise EvalError(classify(_EVAL_CODES, str(exc), "other"), _first_line(exc)) from None


class ReferenceExecutor(Executor):
    """cel-python (pure Python). Not a product candidate; the semantics table keeps it as a reference."""

    name = "cel-python"

    def __init__(self) -> None:
        import celpy

        self.version = version("cel-python")
        self.env = celpy.Environment()

    def load(self, admitted: Admitted) -> Program:
        import celpy

        try:
            return Program(admitted, self.env.program(self.env.compile(admitted.expr)))
        except celpy.CELParseError as exc:
            raise CompileError("syntax", _first_line(exc)) from None

    def bind(self, scope: Scope, activation: dict[str, Any], raw: bool = False) -> Bound:
        import celpy

        data = dict(activation) if raw else normalise(scope.types, activation)
        return Bound({k: celpy.json_to_cel(v) for k, v in data.items()})

    def eval(self, program: Program, bound: Bound) -> Any:
        import celpy

        try:
            return _plain(program.native.evaluate(bound.native))
        except celpy.CELEvalError as exc:
            raise EvalError(classify(_EVAL_CODES, str(exc), "other"), _first_line(exc)) from None
        except Exception as exc:  # noqa: BLE001 - the pure runtime also crashes on some inputs
            raise EvalError("other", f"{type(exc).__name__}: {_first_line(exc)}") from None


def _plain(value: Any) -> Any:
    """celtypes -> builtins. BoolType subclasses int, so the scalar table lists it first."""
    from celpy import celtypes

    if isinstance(value, celtypes.ListType):
        return [_plain(v) for v in value]
    if isinstance(value, celtypes.MapType):
        return {_plain(k): _plain(v) for k, v in value.items()}
    scalars = (
        (celtypes.BoolType, bool),
        (celtypes.IntType, int),
        (celtypes.UintType, int),
        (celtypes.DoubleType, float),
        (celtypes.StringType, str),
        (celtypes.BytesType, bytes),
    )
    for cel_type, builtin in scalars:
        if isinstance(value, cel_type):
            return builtin(value)
    if isinstance(value, celtypes.TimestampType):
        return dt.datetime(
            value.year, value.month, value.day, value.hour, value.minute, value.second,
            value.microsecond, tzinfo=value.tzinfo,
        )  # fmt: skip
    if isinstance(value, celtypes.DurationType):
        return dt.timedelta(seconds=value.days * 86400 + value.seconds, microseconds=value.microseconds)
    return value
