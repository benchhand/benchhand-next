# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Read the user's and the project's ``benchhand.toml``, validate each on its own, merge them and locate the line
of each finding (spec 009, FR-061 and FR-063; research R6).

Each file is validated by itself as a partial config before the merge, so a valid project value can't hide a
broken user value (critique C9). A value that fails the contract is dropped from its file, so the layer below
gives the setting. A finding names the file, the line, the key and what the contract expects, and never copies
the value or the source text (security S3)."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any, overload

from benchhand_contracts import ContractViolation, Finding, violations
from benchhand_contracts.base import ContractModel
from benchhand_contracts.models.config.benchhand_schema import BenchhandConfig

from benchhand_core.record.finding import Severity

BENCHHAND_CONFIG_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/config/benchhand.schema.json"

SETTINGS_PARSE_ERROR = "settings.parse_error"
"""A file that isn't valid TOML."""
SETTINGS_UNREADABLE = "settings.unreadable"
"""A file that exists but can't be read, or isn't UTF-8 text."""
SETTINGS_UNKNOWN_KEY = "settings.unknown_key"
"""A table or key the closed contract doesn't have, such as a typo."""
SETTINGS_INVALID_VALUE = "settings.invalid_value"
"""A value that breaks its key's contract, such as a string where an integer belongs."""

_POSITION = re.compile(r"\(at line (\d+), column (\d+)\)")
_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
_TYPE_NAMES = {
    "integer": "an integer",
    "number": "a number",
    "string": "a string",
    "boolean": "true or false",
    "object": "a table",
    "array": "an array",
    "null": "nothing",
}


@dataclass(frozen=True)
class ConfigPaths:
    """Where the two ``benchhand.toml`` files are. The edge computes them; the loader never reads the
    environment."""

    user_file: Path | None
    """``benchhand.toml`` in the platform's user configuration directory."""
    project_file: Path | None
    """``<project>/benchhand.toml``; ``None`` outside a project."""
    home: Path | None = None
    """The home folder, which a finding about a file below it shows as ``~``."""


@dataclass(frozen=True)
class LoadedConfig[ModelT: ContractModel]:
    """The merged configuration, with every setting a file leaves out at its default, and a finding for each
    file or value that was refused."""

    config: ModelT
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class _Source:
    """One file being loaded, and how its findings name it."""

    file: Path
    in_project: bool
    display: str


@dataclass(frozen=True)
class _Problem:
    """One refused value or key, without the value: the key path and what the contract expects there."""

    code: str
    parts: tuple[str, ...]
    expected: str


@dataclass(frozen=True)
class _Place:
    """Where in a file a finding points: a 1-based line and column, and a JSON pointer into the document."""

    line: int | None = None
    column: int | None = None
    pointer: str | None = None


@overload
def load_config(paths: ConfigPaths) -> LoadedConfig[BenchhandConfig]: ...


@overload
def load_config[ModelT: ContractModel](
    paths: ConfigPaths, *, schema_id: str, model: type[ModelT]
) -> LoadedConfig[ModelT]: ...


def load_config(
    paths: ConfigPaths,
    *,
    schema_id: str = BENCHHAND_CONFIG_SCHEMA_ID,
    model: type[ContractModel] = BenchhandConfig,
) -> LoadedConfig[Any]:
    """Load the user's file, then the project's over it per key within a table (FR-061). A missing file adds
    nothing; settings no file sets take the defaults of the generated ``model``. Never raises on bad input: a
    file or value that is refused gives a finding and adds nothing."""
    merged: dict[str, Any] = {}
    findings: list[Finding] = []
    for source in _sources(paths):
        data, found = _load_source(source, schema_id)
        findings.extend(found)
        merged = _merge(merged, data)
    return LoadedConfig(config=model.model_validate(merged), findings=tuple(findings))


def _sources(paths: ConfigPaths) -> list[_Source]:
    sources = []
    if paths.user_file is not None:
        sources.append(_Source(paths.user_file, False, _host_path(paths.user_file, paths.home)))
    if paths.project_file is not None:
        sources.append(_Source(paths.project_file, True, paths.project_file.name))
    return sources


def _host_path(file: Path, home: Path | None) -> str:
    if home is not None and file.is_relative_to(home):
        return "~/" + file.relative_to(home).as_posix()
    return file.as_posix()


def _load_source(source: _Source, schema_id: str) -> tuple[dict[str, Any], list[Finding]]:
    """The valid part of one file, and a finding for each part that isn't."""
    try:
        raw = source.file.read_bytes()
    except FileNotFoundError:
        return {}, []
    except OSError as error:
        reason = error.strerror or type(error).__name__
        return {}, [_finding(source, SETTINGS_UNREADABLE, f"can't be read: {reason}")]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        line = raw.count(b"\n", 0, error.start) + 1
        return {}, [_finding(source, SETTINGS_UNREADABLE, "isn't UTF-8 text", _Place(line=line))]
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        line, column = _error_position(error)
        # tomllib's message can quote the source, so only its position is kept.
        return {}, [_finding(source, SETTINGS_PARSE_ERROR, "isn't valid TOML", _Place(line, column))]
    problems = _prune_to_valid(data, schema_id)
    lines = key_lines(text)
    found = [_problem_finding(source, problem, lines) for problem in problems]
    return data, sorted(found, key=lambda finding: finding.line or 0)


def _error_position(error: tomllib.TOMLDecodeError) -> tuple[int | None, int | None]:
    # Python 3.12's error has no lineno; its message ends in "(at line N, column M)".
    match = _POSITION.search(str(error))
    if match is None:
        return None, None
    return int(match.group(1)), int(match.group(2))


def _prune_to_valid(data: dict[str, Any], schema_id: str) -> list[_Problem]:
    """Remove from ``data`` each value the contract refuses, until what is left passes, and say what each
    removed value broke. Each pass removes at least one value, so the loop ends. A value refused only because a
    pass removed a part of it, such as a table missing a required key, is removed without a second problem."""
    problems: list[_Problem] = []
    while found := violations(schema_id, data):
        found_now = [problem for violation in found for problem in _problems(violation, data)]
        for problem in found_now:
            if not any(_is_within(earlier.parts, problem.parts) for earlier in problems):
                problems.append(problem)
        # The deepest values and the last array items go first, so a removal moves no index still to remove.
        paths = sorted({problem.parts for problem in found_now}, key=_removal_order, reverse=True)
        removed = [_remove(data, parts) for parts in paths]
        if not any(removed):
            data.clear()
            break
    return problems


def _removal_order(parts: tuple[str, ...]) -> tuple[tuple[int, int, str], ...]:
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in parts)


def _is_within(parts: tuple[str, ...], ancestor: tuple[str, ...]) -> bool:
    return parts[: len(ancestor)] == ancestor


def _problems(violation: ContractViolation, data: dict[str, Any]) -> list[_Problem]:
    parts = _pointer_parts(violation.pointer)
    location, _, keyword = violation.schema_path.rpartition("/")
    node = _schema_node(location) if location else None
    table = _value_at(data, parts)
    if keyword == "additionalProperties" and node is not None and isinstance(table, dict):
        known = set(node.get("properties", {}))
        unknown = [key for key in table if key not in known]
        if unknown:
            return [_Problem(SETTINGS_UNKNOWN_KEY, (*parts, key), "is not a setting") for key in unknown]
    return [_Problem(SETTINGS_INVALID_VALUE, parts, _expected(keyword, node, location))]


def _expected(keyword: str, node: dict[str, Any] | None, location: str) -> str:
    """What the rule at ``location`` asks for, in words built from the schema alone."""
    rule = node.get(keyword) if node is not None else None
    if keyword == "type":
        kinds = rule if isinstance(rule, list) else [rule]
        return "must be " + " or ".join(_TYPE_NAMES.get(str(kind), str(kind)) for kind in kinds)
    bounds = {
        "minimum": "at least",
        "exclusiveMinimum": "more than",
        "maximum": "at most",
        "exclusiveMaximum": "less than",
        "minLength": "at least this many characters long:",
        "maxLength": "at most this many characters long:",
        "minItems": "at least this many items long:",
        "maxItems": "at most this many items long:",
    }
    if keyword in bounds:
        return f"must be {bounds[keyword]} {rule}"
    if keyword == "pattern":
        subject = "each key must" if location.endswith("/propertyNames") else "must"
        return f"{subject} match {rule}"
    if keyword in ("enum", "const"):
        allowed = rule if keyword == "enum" and isinstance(rule, list) else [rule]
        return "must be one of " + ", ".join(json.dumps(choice) for choice in allowed)
    if keyword == "required":
        return "must set " + ", ".join(str(name) for name in rule or [])
    if keyword in ("oneOf", "anyOf"):
        return "must take one of the forms the contract allows"
    if not keyword:
        return "must be a finite number"
    return f"must meet the contract's {keyword} rule"


def _problem_finding(source: _Source, problem: _Problem, lines: dict[tuple[str, ...], int]) -> Finding:
    key = dotted_key(problem.parts) or "the file"
    return _finding(
        source,
        problem.code,
        f"{key} {problem.expected}",
        _Place(line=locate(lines, problem.parts), pointer=_pointer(problem.parts)),
    )


def _finding(source: _Source, code: str, what: str, place: _Place | None = None) -> Finding:
    place = place or _Place()
    where = source.display if place.line is None else f"{source.display} line {place.line}"
    fields: dict[str, Any] = {
        "code": code,
        "severity": Severity.error,
        "message": f"{where}: {what}",
        "subject": source.file.name,
    }
    if source.in_project:
        fields |= {"path": source.display, "line": place.line, "pointer": place.pointer}
        fields["column"] = place.column if place.line is not None else None
    else:
        # STUB(bhn-bpvi): common/finding takes line and column only with path, so the user's file has its line
        # in the message alone until the contract allows them beside host_path.
        fields["host_path"] = source.display
    return Finding.model_validate({name: value for name, value in fields.items() if value is not None})


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    """``over`` on ``base``: a table merges key by key, any other value replaces the one below."""
    merged = dict(base)
    for key, value in over.items():
        below = merged.get(key)
        if isinstance(below, dict) and isinstance(value, dict):
            merged[key] = _merge(below, value)
        else:
            merged[key] = value
    return merged


def _value_at(data: Any, parts: tuple[str, ...]) -> Any:
    for part in parts:
        if isinstance(data, dict) and part in data:
            data = data[part]
        elif isinstance(data, list) and part.isdigit() and int(part) < len(data):
            data = data[int(part)]
        else:
            return None
    return data


def _remove(data: dict[str, Any], parts: tuple[str, ...]) -> bool:
    """Remove the value at ``parts``, and say whether there was one. The whole document is cleared."""
    if not parts:
        removed = bool(data)
        data.clear()
        return removed
    parent = _value_at(data, parts[:-1])
    last = parts[-1]
    if isinstance(parent, dict) and last in parent:
        del parent[last]
        return True
    if isinstance(parent, list) and last.isdigit() and int(last) < len(parent):
        del parent[int(last)]
        return True
    return False


def _pointer_parts(pointer: str) -> tuple[str, ...]:
    if not pointer:
        return ()
    return tuple(part.replace("~1", "/").replace("~0", "~") for part in pointer[1:].split("/"))


def _pointer(parts: tuple[str, ...]) -> str:
    return "".join("/" + part.replace("~", "~0").replace("/", "~1") for part in parts)


def dotted_key(parts: tuple[str, ...]) -> str:
    """The TOML spelling of a key path, with an array index as ``[N]``: ``providers.manifests[0].path``."""
    text = ""
    for part in parts:
        if part.isdigit() and text:
            text += f"[{part}]"
            continue
        name = part if _BARE_KEY.fullmatch(part) else json.dumps(part)
        text = f"{text}.{name}" if text else name
    return text


@cache
def _packaged_schemas() -> dict[str, Any]:
    schemas: dict[str, Any] = {}
    for entry in _schema_files(files("benchhand_contracts") / "schemas"):
        contents = json.loads(entry.read_text(encoding="utf-8"))
        schemas[contents["$id"]] = contents
    return schemas


def _schema_files(directory: Traversable) -> list[Traversable]:
    found: list[Traversable] = []
    for entry in directory.iterdir():
        if entry.is_dir():
            found.extend(_schema_files(entry))
        elif entry.name.endswith(".schema.json"):
            found.append(entry)
    return found


def _schema_node(location: str) -> dict[str, Any] | None:
    """The subschema at ``<$id>#<pointer>`` in the packaged contracts, or ``None``."""
    schema_id, _, fragment = location.partition("#")
    node: Any = _packaged_schemas().get(schema_id)
    for part in _pointer_parts(fragment):
        if isinstance(node, dict):
            node = node.get(part)
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return None
    return node if isinstance(node, dict) else None


def locate(lines: dict[tuple[str, ...], int], parts: tuple[str, ...]) -> int | None:
    """The line of the deepest key on ``parts`` that the source names, or ``None`` for the whole file."""
    for end in range(len(parts), 0, -1):
        line = lines.get(parts[:end])
        if line is not None:
            return line
    return None


def key_lines(text: str) -> dict[tuple[str, ...], int]:
    """The 1-based line where the source first names each key path, by a table header or a key/value line.
    An array of tables adds its element index to the path, as a JSON pointer does. The text has already
    parsed as TOML, so only the lines that can name a key are read; a multi-line string's lines are skipped."""
    scanner = _KeyScanner()
    for number, line in enumerate(text.splitlines(), start=1):
        scanner.read(line, number)
    return scanner.lines


class _KeyScanner:
    def __init__(self) -> None:
        self.lines: dict[tuple[str, ...], int] = {}
        self._table: tuple[str, ...] = ()
        self._array_index: dict[tuple[str, ...], int] = {}
        self._open_string: str | None = None

    def read(self, line: str, number: int) -> None:
        if self._open_string is not None:
            if self._open_string in line:
                self._open_string = None
            return
        stripped = line.strip()
        if stripped.startswith("[["):
            self._array_header(stripped[2:], number)
        elif stripped.startswith("["):
            self._table_header(stripped[1:], number)
        elif stripped and not stripped.startswith("#"):
            self._key_value(stripped, number)

    def _array_header(self, rest: str, number: int) -> None:
        parsed = _parse_key(rest)
        if parsed is None:
            return
        array = self._indexed(parsed[0])
        key = tuple(parsed[0])
        self._array_index[key] = self._array_index.get(key, -1) + 1
        # A new element starts the arrays of tables below it afresh.
        for nested in [
            other for other in self._array_index if len(other) > len(key) and other[: len(key)] == key
        ]:
            del self._array_index[nested]
        self._table = (*array, str(self._array_index[key]))
        self._record(array, number)
        self._record(self._table, number)

    def _table_header(self, rest: str, number: int) -> None:
        parsed = _parse_key(rest)
        if parsed is None:
            return
        self._table = self._indexed(parsed[0])
        self._record(self._table, number)

    def _key_value(self, stripped: str, number: int) -> None:
        parsed = _parse_key(stripped)
        if parsed is None or not parsed[1].startswith("="):
            return
        self._record((*self._table, *parsed[0]), number)
        value = parsed[1][1:]
        for quote in ('"""', "'''"):
            if value.count(quote) % 2 == 1:
                self._open_string = quote

    def _indexed(self, keys: list[str]) -> tuple[str, ...]:
        """A header's key path with the current element index after each array of tables on it."""
        path: list[str] = []
        for end, key in enumerate(keys, start=1):
            path.append(key)
            index = self._array_index.get(tuple(keys[:end]))
            if index is not None and end < len(keys):
                path.append(str(index))
        return tuple(path)

    def _record(self, path: tuple[str, ...], number: int) -> None:
        for end in range(1, len(path) + 1):
            self.lines.setdefault(path[:end], number)


def _parse_key(text: str) -> tuple[list[str], str] | None:
    """A dotted key at the start of ``text`` and the text after it, or ``None`` if ``text`` starts with no key."""
    keys: list[str] = []
    rest = text
    while True:
        parsed = _parse_simple_key(rest.lstrip())
        if parsed is None:
            return None
        keys.append(parsed[0])
        rest = parsed[1].lstrip()
        if not rest.startswith("."):
            return keys, rest
        rest = rest[1:]


def _parse_simple_key(text: str) -> tuple[str, str] | None:
    if text.startswith("'"):
        end = text.find("'", 1)
        return None if end < 0 else (text[1:end], text[end + 1 :])
    if text.startswith('"'):
        return _parse_basic_string(text)
    match = _BARE_KEY.match(text)
    return None if match is None else (match.group(), text[match.end() :])


def _parse_basic_string(text: str) -> tuple[str, str] | None:
    index = 1
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == '"':
            # TOML's basic string escapes are JSON's, apart from \UXXXXXXXX and \e, which a key hardly uses.
            try:
                return json.loads(text[: index + 1]), text[index + 1 :]
            except json.JSONDecodeError:
                return text[1:index], text[index + 1 :]
        index += 1
    return None
