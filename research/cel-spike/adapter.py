"""The adapter: the smallest interface that hides the CEL runtimes behind one contract.

    types = load_scope(schema_file)                      # contracts -> TypeSet (schema_types.py)
    program = runtime.compile(expr, types, returns="bool")   # raises CompileError at load
    value = runtime.eval(program, {"version": {...}})        # raises EvalError

Values cross the boundary as plain Python: None, bool, int, float, str, bytes, list, dict,
datetime, timedelta. An activation is a mapping of JSON-shaped values.
"""

# pyright: reportMissingImports=false
from __future__ import annotations

import datetime as dt
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any

from schema_types import DYN, ShapeError, Ty, TypeSet, check_shape, descriptor_pool


class CelError(Exception):
    """Base of every adapter error. `code` is a small closed set so callers never parse messages."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


class CompileError(CelError):
    """Raised by compile(): syntax, undeclared name, undefined field, wrong operand type, wrong result type.
    codes: syntax | undeclared | field | type | result_type"""


class EvalError(CelError):
    """Raised by eval(). codes: no_such_key | no_such_overload | div_zero | overflow | index | other"""


class Program:
    def __init__(self, source: str, native: Any, types: TypeSet) -> None:
        self.source, self.native, self.types = source, native, types


class Bound:
    """An activation already converted for one runtime. bind() once, then eval() many programs."""

    def __init__(self, native: Any) -> None:
        self.native = native


class Runtime(ABC):
    name: str
    version: str
    checks_types: str  # "full" | "fields" | "none": what compile() proves

    @abstractmethod
    def compile(self, expr: str, types: TypeSet, returns: str | None = None) -> Program: ...

    @abstractmethod
    def bind(self, types: TypeSet, activation: Mapping[str, Any]) -> Bound:
        """Convert a JSON-shaped activation once. Optional optimisation: eval() accepts a plain mapping too."""

    @abstractmethod
    def eval(self, program: Program, activation: Mapping[str, Any] | Bound) -> Any: ...


# --- error classification: one table, tested by the suite ---------------------------------------

_COMPILE_CODES = [
    (
        "syntax",
        r"syntax error|mismatched input|extraneous input|no viable alternative|token recognition|Failed to parse",
    ),
    ("undeclared", r"undeclared reference"),
    ("field", r"undefined field|not found in struct"),
    ("type", r"no matching overload|cannot be the operand|type mismatch|expected type"),
]
_EVAL_CODES = [
    (
        "no_such_key",
        r"no such key|key not found|No such key|not found in map|undefined field|Undefined variable|no such field|not found",
    ),
    ("div_zero", r"divide by zero|division by zero|Division by zero|modulus by zero"),
    ("overflow", r"overflow|out of range"),
    ("index", r"index out of bounds|out of bounds|Index out of|invalid_argument: index|list index"),
    ("no_such_overload", r"no such overload|No such overload|no matching overload|not defined for"),
]


def classify(table: list[tuple[str, str]], message: str, default: str) -> str:
    for code, pattern in table:
        if re.search(pattern, message, re.IGNORECASE):
            return code
    return default


def _returns_ok(returns: str | None, got: str) -> bool:
    if returns is None or got in ("dyn", "any"):
        return True
    return got == returns


# --- cel-expr-python (Google, C++ cel-cpp) --------------------------------------------------------


class CelExprRuntime(Runtime):
    name = "cel-expr-python"
    checks_types = "full"

    def __init__(self, extensions: tuple[str, ...] = ("strings", "math", "lists", "optional")) -> None:
        from importlib.metadata import version

        self.version = version("cel-expr-python")
        self.extensions = extensions
        self._envs: dict[int, tuple[Any, Any]] = {}

    def _env(self, types: TypeSet) -> tuple[Any, Any]:
        from cel_expr_python import cel
        from google.protobuf import message_factory

        key = id(types)
        if key not in self._envs:
            pool = descriptor_pool(types)
            variables = {name: self._cel_type(cel, ty) for name, ty in types.variables.items()}
            env = cel.NewEnv(
                descriptor_pool=pool, variables=variables, extensions=self._extensions(), container=""
            )
            classes = {
                n: message_factory.GetMessageClass(pool.FindMessageTypeByName(f"bh.act.{n}"))
                for n in types.messages
            }
            self._envs[key] = (env, classes)
        return self._envs[key]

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
            return cel.Type(f"bh.act.{ty.name}")
        inner = self._cel_type(cel, ty.elem or DYN)
        return cel.Type.List(inner) if ty.kind == "list" else cel.Type.Map(cel.Type.STRING, inner)

    def compile(self, expr: str, types: TypeSet, returns: str | None = None) -> Program:
        env, _ = self._env(types)
        try:
            native = env.compile(expr)
        except RuntimeError as exc:
            raise CompileError(classify(_COMPILE_CODES, str(exc), "type"), _first_line(exc)) from None
        got = _type_name(native.return_type())
        if not _returns_ok(returns, got):
            raise CompileError("result_type", f"expression returns {got}, expected {returns}")
        return Program(expr, native, types)

    def bind(self, types: TypeSet, activation: Mapping[str, Any]) -> Bound:
        _, classes = self._env(types)
        return Bound(
            {
                k: self._to_native(v, types.variables[k], classes)
                for k, v in activation.items()
                if k in types.variables
            }
        )

    def eval(self, program: Program, activation: Mapping[str, Any] | Bound) -> Any:
        from cel_expr_python import cel

        data = (activation if isinstance(activation, Bound) else self.bind(program.types, activation)).native

        try:
            result = program.native.eval(data=data)
        except RuntimeError as exc:
            raise EvalError(classify(_EVAL_CODES, str(exc), "other"), _first_line(exc)) from None
        if (
            result.type() == cel.Type.ERROR
        ):  # cel-cpp returns an evaluation error as a value, not an exception
            text = str(result.plain_value())
            raise EvalError(classify(_EVAL_CODES, text, "other"), text.splitlines()[0][:200])
        return result.plain_value()

    def _to_native(self, value: Any, ty: Ty, classes: dict[str, Any]) -> Any:
        from google.protobuf import json_format

        if ty.kind == "msg":
            return json_format.ParseDict(value, classes[ty.name](), ignore_unknown_fields=False)
        if ty.kind == "list" and ty.elem and ty.elem.kind == "msg":
            return [self._to_native(v, ty.elem, classes) for v in value]
        return value


def _first_line(exc: Exception) -> str:
    return str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__


def _type_name(t: Any) -> str:
    name = str(t.name()).lower()
    return "list" if name.startswith("list") else "map" if name.startswith("map") else name


# --- common-expression-language (Rust cel crate, PyO3) ------------------------------------------


class RustRuntime(Runtime):
    """Fallback. The cel crate has no checker, so compile() adds a field-path check."""

    name = "common-expression-language"
    checks_types = "fields"

    def __init__(self, shape_check: bool = True) -> None:
        from importlib.metadata import version

        self.version = version("common-expression-language")
        self.shape_check = shape_check
        self._ctx: Any = None

    def _context(self) -> Any:
        """One context with the opt-in stdlib (strings, math, lists), reused: update() overwrites variables."""
        import cel
        from cel.stdlib import add_stdlib_to_context

        if self._ctx is None:
            self._ctx = cel.Context()
            add_stdlib_to_context(self._ctx)
        return self._ctx

    def compile(self, expr: str, types: TypeSet, returns: str | None = None) -> Program:
        import cel

        try:
            native = cel.compile(expr)
        except ValueError as exc:
            raise CompileError("syntax", _first_line(exc)) from None
        if self.shape_check:
            _shape(expr, types, _parse_with_celpy, returns)
        return Program(expr, native, types)

    def bind(self, types: TypeSet, activation: Mapping[str, Any]) -> Bound:
        return Bound(dict(activation))  # the binding converts on every call; nothing to prepare

    def eval(self, program: Program, activation: Mapping[str, Any] | Bound) -> Any:
        data = activation.native if isinstance(activation, Bound) else dict(activation)
        try:
            ctx = self._context()
            ctx.update(data)
            return program.native.execute(ctx)
        except Exception as exc:  # the binding raises TypeError, RuntimeError, ValueError, OverflowError
            raise EvalError(classify(_EVAL_CODES, str(exc), "other"), _first_line(exc)) from None


def _shape(expr: str, types: TypeSet, parse: Any, returns: str | None) -> None:
    """Field-path check plus the result type where the walk could infer it."""
    try:
        got = check_shape(expr, types, parse)
    except ShapeError as exc:
        text = str(exc)
        raise CompileError("undeclared" if "undeclared" in text else "field", text) from None
    if returns and got.kind not in ("dyn", "msg") and got.kind != returns and str(got) != returns:
        raise CompileError("result_type", f"expression returns {got}, expected {returns}")


_celpy_env: Any = None


def _parse_with_celpy(expr: str) -> Any:
    """Only the parser of cel-python is used, to get a tree for the field-path check."""
    global _celpy_env
    import celpy

    if _celpy_env is None:
        _celpy_env = celpy.Environment()
    return _celpy_env.compile(expr)


# --- cel-python (cloud-custodian, pure Python) --------------------------------------------------


class PureRuntime(Runtime):
    name = "cel-python"
    checks_types = "fields"

    def __init__(self) -> None:
        from importlib.metadata import version

        import celpy

        self.version = version("cel-python")
        self.env = celpy.Environment()

    def compile(self, expr: str, types: TypeSet, returns: str | None = None) -> Program:
        import celpy

        try:
            ast = self.env.compile(expr)
        except celpy.CELParseError as exc:
            raise CompileError("syntax", _first_line(exc)) from None
        _shape(expr, types, lambda _e: ast, returns)
        return Program(expr, self.env.program(ast), types)

    def bind(self, types: TypeSet, activation: Mapping[str, Any]) -> Bound:
        import celpy

        return Bound({k: celpy.json_to_cel(v) for k, v in activation.items()})

    def eval(self, program: Program, activation: Mapping[str, Any] | Bound) -> Any:
        import celpy

        data = (activation if isinstance(activation, Bound) else self.bind(program.types, activation)).native
        try:
            return _plain(program.native.evaluate(data))
        except celpy.CELEvalError as exc:
            raise EvalError(classify(_EVAL_CODES, str(exc), "other"), _first_line(exc)) from None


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
            value.year,
            value.month,
            value.day,
            value.hour,
            value.minute,
            value.second,
            value.microsecond,
            tzinfo=value.tzinfo,
        )
    if isinstance(value, celtypes.DurationType):
        return dt.timedelta(seconds=value.days * 86400 + value.seconds, microseconds=value.microseconds)
    return value  # None, or a CEL error value, which then fails the comparison


def runtimes() -> list[Runtime]:
    return [CelExprRuntime(), RustRuntime(), PureRuntime()]
