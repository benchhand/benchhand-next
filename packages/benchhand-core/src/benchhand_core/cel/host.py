# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The CEL host adapter on cel-expr-python (spec 002, FR-022 to FR-026; ADR-0020, "Engine roles"; research R9).

``CelHost`` loads a scope's environment from its packaged, verified profile (``profile.read_scope_profile``),
checks a standalone expression against it, and turns a compiled bundle payload into a program without checking
it again. cel-expr-python is the only engine it runs. It builds the environment from the manifest alone: a
descriptor pool from the verified descriptor-set bytes, and an env config written in memory, never the
generated env YAML.

``check`` takes a slot of the flow and looks up the scope that types it in the mapping the caller gives. It
returns every issue the checker reports, each at its 1-based line and column in code points, and the checked
output type in CEL's notation. An expression whose output type isn't its slot's gives ``cel.check.output_type``.
``check`` writes nothing and builds no bundle (FR-026).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from importlib.resources import files
from importlib.resources.abc import Traversable
from types import MappingProxyType

from benchhand_contracts.models.cel.profile_schema import PrimitiveType
from benchhand_contracts.models.cel.scope_schema import ScopeSlot
from cel_expr_python import cel
from google.protobuf import any_pb2, descriptor_pb2, descriptor_pool
from google.protobuf.message import DecodeError

from benchhand_core.cel.findings import (
    CHECK_FAILED,
    CHECK_OUTPUT_TYPE,
    NESTING_MESSAGE,
    PROFILE_INVALID,
    UNKNOWN_TYPE,
    UNRECOGNISED_MESSAGE,
    issue_message,
    packaged_file,
    profile_finding,
)
from benchhand_core.cel.profile import (
    MAX_ARTIFACT_BYTES,
    EnvironmentProfile,
    ScopeProfile,
    ScopeRefused,
    read_scope_profile,
)
from benchhand_core.record.finding import Finding

PACKAGED_PROFILES: Traversable = files("benchhand_contracts").joinpath("cel")
"""The folder of the generated profiles in the installed ``benchhand-contracts`` distribution."""

SLOT_OUTPUT_TYPES: Mapping[ScopeSlot, str] = MappingProxyType(
    {
        ScopeSlot.gate_requirement: "bool",
        ScopeSlot.edge_guard: "bool",
        ScopeSlot.void_scope: "bool",
        ScopeSlot.stage_check: "bool",
        ScopeSlot.approval_scope_selector: "bool",
        ScopeSlot.design_parameters: "bool",
        ScopeSlot.checks_by_iteration: "list(string)",
        ScopeSlot.rigor: "list(string)",
        ScopeSlot.dispatch: "string",
        ScopeSlot.fidelity: "string",
    }
)
"""Each slot's output type (``Cel.Scope.ScopeSlot``): ``bool`` for a standalone slot, and a rule-list kind's
``output_type`` of ``Cel.Bundle.CompiledRuleList``."""

CHECKED_EXPR_TYPE_URL = "type.googleapis.com/cel.expr.CheckedExpr"


@dataclass(frozen=True)
class CheckIssue:
    """One issue in a checked expression, at a 1-based line and column of its text, counted in code points.
    ``message`` names identifiers and types only (FR-049)."""

    code: str
    line: int
    column: int
    message: str


@dataclass(frozen=True)
class Program:
    """A checked expression of one scope, ready to evaluate without checking it again (FR-025)."""

    scope: str
    output_type: str
    """The checked output type in CEL's notation, such as ``bool`` or ``list(string)``."""
    expression: cel.Expression = field(repr=False, compare=False)


@dataclass(frozen=True)
class CheckResult:
    """What checking one standalone expression gives: every issue, the checked output type (None when the
    expression doesn't type), and the program when there is no issue."""

    issues: tuple[CheckIssue, ...]
    output_type: str | None
    program: Program | None


@dataclass(frozen=True, eq=False)
class LoadedScope:
    """A scope's environment, built from its verified profile: the descriptor pool, the cel-expr-python
    environment and the profile digest. The manifest is copied out on each read."""

    name: str
    profile_digest: str
    pool: descriptor_pool.DescriptorPool = field(repr=False)
    env: cel.Env = field(repr=False)
    _manifest: EnvironmentProfile = field(repr=False)

    @property
    def manifest(self) -> EnvironmentProfile:
        return self._manifest.model_copy(deep=True)


class ProgramRefused(ValueError):
    """A payload that isn't a ``google.protobuf.Any`` holding a ``cel.expr.CheckedExpr`` this scope's
    environment deserializes."""


class CelHost:
    """The host's CEL adapter: ``load``, ``check`` and ``program``.

    ``scopes`` names the scope that types each slot ``check`` serves. ``profiles`` is the folder of the
    packaged profiles, the installed distribution's unless a test passes another."""

    def __init__(
        self,
        scopes: Mapping[ScopeSlot, str],
        *,
        profiles: Traversable = PACKAGED_PROFILES,
        max_artifact_bytes: int = MAX_ARTIFACT_BYTES,
    ) -> None:
        self._scopes = dict(scopes)
        self._profiles = profiles
        self._max_artifact_bytes = max_artifact_bytes
        self._loaded: dict[str, LoadedScope] = {}

    def load(self, scope: str) -> LoadedScope:
        """The environment of ``scope``, built once. Raises ``ScopeRefused`` before any environment is built
        when the profile fails a check of ``read_scope_profile``, and when a variable's type isn't in the
        descriptor set."""
        loaded = self._loaded.get(scope)
        if loaded is None:
            profile = read_scope_profile(self._profiles, scope, max_artifact_bytes=self._max_artifact_bytes)
            loaded = _environment(scope, profile)
            self._loaded[scope] = loaded
        return loaded

    def check(self, scope: ScopeSlot, expression: str) -> CheckResult:
        """Check ``expression`` once against the scope that types the slot ``scope``. Raises ``LookupError``
        for a slot the host has no scope for, and ``ScopeRefused`` as ``load`` does."""
        name = self._scopes.get(scope)
        if name is None:
            raise LookupError(f"no scope types the {scope.value} slot")
        loaded = self.load(name)
        try:
            expression_checked = loaded.env.compile(expression)
        except RuntimeError as refused:
            return CheckResult(engine_issues(str(refused)), None, None)
        output_type = cel_type_name(expression_checked.return_type().name())
        expected = SLOT_OUTPUT_TYPES[scope]
        if output_type != expected:
            message = f"this {scope.value} expression gives {output_type}, not {expected}"
            return CheckResult((CheckIssue(CHECK_OUTPUT_TYPE, 1, 1, message),), output_type, None)
        return CheckResult((), output_type, Program(name, output_type, expression_checked))

    def program(self, scope: str, payload: bytes) -> Program:
        """The program of a compiled payload of ``scope``, deserialized without checking it again (FR-025).
        Raises ``ProgramRefused`` for a payload that isn't a checked expression, and ``ScopeRefused`` as
        ``load`` does."""
        loaded = self.load(scope)
        data = bytes(payload)
        try:
            wrapped = any_pb2.Any.FromString(data)
        except DecodeError:
            raise ProgramRefused("the payload isn't a google.protobuf.Any") from None
        if wrapped.type_url != CHECKED_EXPR_TYPE_URL:
            raise ProgramRefused("the payload doesn't hold a cel.expr.CheckedExpr")
        try:
            expression = loaded.env.deserialize(data)
        except RuntimeError:
            raise ProgramRefused("the payload doesn't deserialize in this scope's environment") from None
        return Program(scope, cel_type_name(expression.return_type().name()), expression)


# --- the environment ----------------------------------------------------------------------------------------


def _environment(scope: str, profile: ScopeProfile) -> LoadedScope:
    manifest = profile.manifest
    pool = descriptor_pool.DescriptorPool()
    try:
        for file in descriptor_pb2.FileDescriptorSet.FromString(profile.descriptor_set).file:
            pool.Add(file)
    except (DecodeError, TypeError, ValueError, KeyError):
        message = f"{packaged_file(manifest.descriptor_set.file)}: the descriptor set doesn't load"
        raise ScopeRefused([profile_finding(PROFILE_INVALID, scope, message)]) from None
    unknown = _unknown_types(scope, manifest, pool)
    if unknown:
        raise ScopeRefused(unknown)
    try:
        env = cel.NewEnv(descriptor_pool=pool, config=cel.NewEnvConfigFromYaml(env_config(manifest)))
    except RuntimeError:
        message = f"{packaged_file(scope + '.profile.json')}: cel-expr-python can't build the environment"
        raise ScopeRefused([profile_finding(PROFILE_INVALID, scope, message)]) from None
    return LoadedScope(scope, profile.profile_digest, pool, env, manifest.model_copy(deep=True))


def _unknown_types(
    scope: str, manifest: EnvironmentProfile, pool: descriptor_pool.DescriptorPool
) -> list[Finding]:
    found = []
    for variable in manifest.variables:
        if isinstance(variable.type, PrimitiveType):
            continue
        try:
            pool.FindMessageTypeByName(variable.type)
        except KeyError:
            message = (
                f"{packaged_file(manifest.descriptor_set.file)}: the descriptor set has no message "
                f"{variable.type}, the type of variable {variable.name}"
            )
            found.append(profile_finding(UNKNOWN_TYPE, scope, message))
    return found


def env_config(manifest: EnvironmentProfile) -> str:
    """The cel-expr-python env config of ``manifest``: its name, container, extensions at their versions and
    variables. Every value is a JSON string, which YAML reads as a double-quoted string. The options have no
    entry: ``profile.OPTION_INVENTORY`` admits only the values the engine has without one."""
    lines = [f"name: {_quoted(manifest.name)}"]
    if manifest.container:
        lines.append(f"container: {_quoted(manifest.container)}")
    if manifest.extensions:
        lines.append("extensions:")
        for extension in manifest.extensions:
            lines += [
                f"  - name: {_quoted(extension.name.value)}",
                f"    version: {_quoted(str(extension.version))}",
            ]
    if manifest.variables:
        lines.append("variables:")
        for variable in manifest.variables:
            type_name = variable.type.value if isinstance(variable.type, PrimitiveType) else variable.type
            lines += [f"  - name: {_quoted(variable.name)}", f"    type_name: {_quoted(type_name)}"]
    return "\n".join(lines) + "\n"


def _quoted(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


# --- the checker's issues -----------------------------------------------------------------------------------

_STATUS_PREFIX = re.compile(r"[A-Z_]+: ")
_STATUS_SUFFIX = re.compile(r" \[[A-Z_]+\]\Z")
_HEADER = re.compile(r"ERROR: <input>:(\d+):(\d+): (.*)")
_SNIPPET = re.compile(r" \| .*")
_CARET = re.compile(r" \| .*\^")
_NESTING = "Expression recursion limit exceeded."


def engine_issues(error: str) -> tuple[CheckIssue, ...]:
    """The issues of the checker's refusal ``error``, one per issue it reports, each ``cel.check.failed``.

    The checker writes each issue as three lines: ``ERROR: <input>:<line>:<column>: <message>``, the source
    line, and a caret line. The source lines are never read. When the text doesn't hold that shape
    throughout, as when a message spans lines, only the first issue is kept, since a later header could come
    from the expression's own text."""
    body = _STATUS_SUFFIX.sub("", _STATUS_PREFIX.sub("", error, count=1))
    if body.startswith(_NESTING):
        return (CheckIssue(CHECK_FAILED, 1, 1, NESTING_MESSAGE),)
    lines = body.split("\n")
    first = _HEADER.fullmatch(lines[0])
    if first is None:
        return (CheckIssue(CHECK_FAILED, 1, 1, UNRECOGNISED_MESSAGE),)
    blocks = _blocks(lines)
    headers = blocks if blocks is not None else [first]
    return tuple(
        CheckIssue(CHECK_FAILED, max(1, int(header[1])), max(1, int(header[2])), issue_message(header[3]))
        for header in headers
    )


def _blocks(lines: list[str]) -> list[re.Match[str]] | None:
    if len(lines) % 3:
        return None
    headers = []
    for start in range(0, len(lines), 3):
        header = _HEADER.fullmatch(lines[start])
        if (
            header is None
            or not _SNIPPET.fullmatch(lines[start + 1])
            or not _CARET.fullmatch(lines[start + 2])
        ):
            return None
        headers.append(header)
    return headers


# --- CEL notation of a checked type -------------------------------------------------------------------------

_ENGINE_PRIMITIVES = MappingProxyType(
    {
        "BOOL": "bool",
        "INT": "int",
        "UINT": "uint",
        "DOUBLE": "double",
        "STRING": "string",
        "BYTES": "bytes",
        "DURATION": "duration",
        "TIMESTAMP": "timestamp",
        "NULL": "null_type",
        "DYN": "dyn",
        "ERROR": "error",
    }
)
_PRIMITIVE = re.compile(r"(?<![\w.])(" + "|".join(_ENGINE_PRIMITIVES) + r")(?![\w.<])")
_PARAMETERIZED = re.compile(r"(?<![\w.])(LIST|MAP|TYPE)<")


def cel_type_name(engine_name: str) -> str:
    """The CEL notation of cel-expr-python's type name ``engine_name``: ``LIST<STRING>`` is ``list(string)``,
    and a message keeps its full name."""
    text = _PRIMITIVE.sub(lambda match: _ENGINE_PRIMITIVES[match[1]], engine_name)
    text = _PARAMETERIZED.sub(lambda match: match[1].lower() + "(", text)
    return text.replace("<", "(").replace(">", ")")


# --- one string literal -------------------------------------------------------------------------------------

_BLANK = re.compile(r"(?:[ \t\n\r\f]+|//[^\n]*)*")
_STRING_LITERAL = re.compile(
    r"""[rR](?:\"\"\"(?:(?!\"\"\").)*\"\"\"|'''(?:(?!''').)*'''|"[^"\n\r]*"|'[^'\n\r]*')"""
    r"""|\"\"\"(?:\\.|(?!\"\"\")[^\\])*\"\"\"|'''(?:\\.|(?!''')[^\\])*'''"""
    r"""|"(?:\\.|[^"\\\n\r])*"|'(?:\\.|[^'\\\n\r])*'""",
    re.DOTALL,
)
_PARSER = cel.NewEnv()


def string_literal(expression: str) -> str | None:
    """The value of ``expression`` when it is one CEL string literal, in any of its spellings (quotes, triple
    quotes, a raw prefix, escapes), optionally in parentheses and among blanks and comments; otherwise None.
    The text must scan as that one token, and cel-expr-python parses it and gives the value."""
    if not _one_string_token(expression):
        return None
    try:
        value = _PARSER.compile(expression, disable_check=True).eval().value()
    except RuntimeError:
        return None
    return value if isinstance(value, str) else None


def _one_string_token(text: str) -> bool:
    position = _skip_blank(text, 0)
    opened = 0
    while text.startswith("(", position):
        opened += 1
        position = _skip_blank(text, position + 1)
    literal = _STRING_LITERAL.match(text, position)
    if literal is None:
        return False
    position = _skip_blank(text, literal.end())
    for _ in range(opened):
        if not text.startswith(")", position):
            return False
        position = _skip_blank(text, position + 1)
    return position == len(text)


def _skip_blank(text: str, position: int) -> int:
    blank = _BLANK.match(text, position)
    return position if blank is None else blank.end()
