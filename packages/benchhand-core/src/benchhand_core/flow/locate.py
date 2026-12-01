# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Where each value of a YAML file is (spec 001, research R5).

The loader composes the file into PyYAML nodes and maps the JSON pointer of every value to its start mark, so
each issue it reports carries a line, a column and a caret. An alias is its own occurrence, marked where the alias
is written. Inside a scalar, an offset into its value maps line by line: each source line's text that the value
holds is a run of the value at its own place in the file, so a caret lands on the folded text of a block scalar
(`>-`, `|`) or a plain scalar over several lines where the expression has it.

A file whose text gives a mapping key twice still composes. Its data then keeps each key's first value, so the
loader can check every part of the file that the repeated keys don't make ambiguous.
"""

from __future__ import annotations

import bisect
import copy
from collections.abc import Set
from dataclasses import dataclass
from typing import Any

import yaml

from benchhand_core.flow.literals import MASK
from benchhand_core.record.finding import pointer as json_pointer
from benchhand_core.record.formats import FormatError

_TIMESTAMP = "tag:yaml.org,2002:timestamp"


@dataclass(frozen=True)
class Location:
    """A position in a file: its 1-based line and column."""

    line: int
    column: int


@dataclass(frozen=True)
class DuplicateKey:
    """A mapping key given a second time: the pointer the key has, and where the repeat is."""

    pointer: str
    location: Location


@dataclass(frozen=True)
class _Run:
    offset: int
    """Where this run of source text starts in the scalar's value."""
    location: Location
    size: int


class _Composer(yaml.SafeLoader):
    """Safe YAML that keeps dates as text, as the strict record loader does (record/formats.py), and gives each
    alias a node of its own, marked where the alias is written."""

    def compose_node(self, parent: Any, index: Any) -> Any:
        alias: Any = self.peek_event() if self.check_event(yaml.AliasEvent) else None
        node = super().compose_node(parent, index)
        if alias is None:
            return node
        occurrence: Any = copy.copy(node)
        occurrence.start_mark, occurrence.end_mark = alias.start_mark, alias.end_mark
        return occurrence


_Composer.yaml_implicit_resolvers = {
    first: [(tag, regexp) for tag, regexp in resolvers if tag != _TIMESTAMP]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def _first_keys(loader: yaml.SafeLoader, node: yaml.MappingNode) -> dict[str, Any]:
    loader.flatten_mapping(node)
    mapping: dict[str, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if not isinstance(key, str):
            raise FormatError(f"line {key_node.start_mark.line + 1}: a mapping key is not text")
        if key not in mapping:
            mapping[key] = loader.construct_object(value_node, deep=True)
    return mapping


class _FirstKeys(yaml.SafeLoader):
    """Builds the data of composed nodes, keeping each mapping key's first value."""


_FirstKeys.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _first_keys)


def compose(text: str) -> yaml.Node | None:
    """The YAML node tree of `text`, or None for an empty document. Raises `yaml.YAMLError` for text that can't be
    composed into nodes."""
    loader = _Composer(text)
    try:
        return loader.get_single_node()
    finally:
        loader.dispose()


def first_keys_data(root: yaml.Node | None) -> Any:
    """The data of the node tree `root`, with each mapping key's first value. Raises `FormatError` for a key that
    is not text, and `yaml.YAMLError` for a node no safe constructor builds."""
    if root is None:
        return None
    loader = _FirstKeys("")
    try:
        return loader.construct_document(root)
    finally:
        loader.dispose()


def _key(node: yaml.Node) -> tuple[str, str] | None:
    return (node.tag, node.value) if isinstance(node, yaml.ScalarNode) else None


def _start(node: yaml.Node) -> Location:
    return Location(node.start_mark.line + 1, node.start_mark.column + 1)


def _common_prefix(one: str, other: str) -> int:
    size = 0
    while size < min(len(one), len(other)) and one[size] == other[size]:
        size += 1
    return size


class YamlLocator:
    """The JSON pointer of every value of one YAML document, mapped to its node."""

    def __init__(self, text: str, root: yaml.Node | None) -> None:
        self._lines = text.splitlines()
        self._nodes: dict[str, yaml.Node] = {}
        self._duplicates: list[DuplicateKey] = []
        if root is not None:
            self._walk(root)

    @property
    def duplicates(self) -> tuple[DuplicateKey, ...]:
        """Every mapping key given more than once, each repeat in file order."""
        return tuple(sorted(self._duplicates, key=lambda found: (found.location.line, found.location.column)))

    def _walk(self, root: yaml.Node) -> None:
        # Iterative, and each node once: the values inside an aliased collection are written only at its anchor,
        # so a pointer into the alias falls back to the alias itself.
        walked: set[int] = set()
        pending: list[tuple[str, yaml.Node]] = [("", root)]
        while pending:
            at, node = pending.pop()
            if id(node) in walked:
                continue
            walked.add(id(node))
            self._nodes[at] = node
            if isinstance(node, yaml.MappingNode):
                pending.extend(self._mapping_children(at, node))
            elif isinstance(node, yaml.SequenceNode):
                pending.extend((at + json_pointer(index), item) for index, item in enumerate(node.value))

    def _mapping_children(self, at: str, node: yaml.MappingNode) -> list[tuple[str, yaml.Node]]:
        children: list[tuple[str, yaml.Node]] = []
        seen: set[tuple[str, str]] = set()
        for key_node, value_node in node.value:
            key = _key(key_node)
            if key is None:
                continue
            child = at + json_pointer(key[1])
            if key in seen:
                self._duplicates.append(DuplicateKey(child, _start(key_node)))
                continue
            seen.add(key)
            children.append((child, value_node))
        return children

    def _node(self, at: str) -> yaml.Node | None:
        # The value at the pointer, else the nearest ancestor that the file has.
        while at not in self._nodes and at:
            at = at.rsplit("/", 1)[0]
        return self._nodes.get(at)

    def at(self, at: str) -> Location:
        """Where the value at JSON pointer `at` starts, or its nearest ancestor's start when the file lacks it."""
        node = self._node(at)
        return Location(1, 1) if node is None else _start(node)

    def at_offset(self, at: str, offset: int) -> Location:
        """Where the character at `offset` in the scalar value at `at` is in the file."""
        node = self._node(at)
        runs = self._runs(node) if isinstance(node, yaml.ScalarNode) else []
        if not runs:
            return self.at(at)
        run = runs[max(bisect.bisect_right([run.offset for run in runs], offset) - 1, 0)]
        return Location(run.location.line, run.location.column + max(offset - run.offset, 0))

    def excerpt(self, at: str, line: int, masked: Set[int]) -> str | None:
        """Source line `line` as far as it is the scalar value at `at`: every other character is a space, and each
        character at an offset of the value in `masked` is elided. None when the line holds none of the value."""
        node = self._node(at)
        source = self._lines[line - 1] if 0 < line <= len(self._lines) else ""
        runs = (
            [run for run in self._runs(node) if run.location.line == line]
            if isinstance(node, yaml.ScalarNode)
            else []
        )
        if not runs:
            return None
        shown = [" "] * len(source)
        for run in runs:
            for step in range(run.size):
                column = run.location.column - 1 + step
                shown[column] = MASK if run.offset + step in masked else source[column]
        return "".join(shown).rstrip()

    def _runs(self, node: yaml.ScalarNode) -> list[_Run]:
        start, value = node.start_mark, node.value
        block = node.style in ("|", ">")
        quote = 1 if node.style in ('"', "'") else 0
        runs: list[_Run] = []
        offset = 0
        for number in range(
            start.line + 1 if block else start.line, min(node.end_mark.line, len(self._lines) - 1) + 1
        ):
            line = self._lines[number]
            first = number == start.line
            begin = start.column + quote if first else len(line) - len(line.lstrip())
            if not first or block:
                # A line break folds into whitespace, and a continuation line's indentation isn't in the value.
                while offset < len(value) and value[offset].isspace():
                    offset += 1
            size = _common_prefix(line[begin:], value[offset:])
            if size:
                runs.append(_Run(offset, Location(number + 1, begin + 1), size))
                offset += size
        return runs
