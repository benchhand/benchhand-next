# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Where each value of a YAML file is (spec 001, research R5).

The loader composes the file into PyYAML nodes and maps the JSON pointer of every value to its start mark, so
each issue it reports carries a line, a column and a caret. Inside a scalar, an offset into its value maps line by
line: a folded or literal block scalar (`>-`, `|`) or a plain scalar over several lines puts each source line's
text at its own place in the value, so a caret lands on the folded text where the expression has it.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass

import yaml

from benchhand_core.record.finding import pointer as json_pointer


@dataclass(frozen=True)
class Location:
    """A position in a file: its 1-based line and column."""

    line: int
    column: int


@dataclass(frozen=True)
class DuplicateKey:
    """A mapping key given a second time: the pointer the key would have, and where the repeat is."""

    pointer: str
    location: Location


@dataclass(frozen=True)
class _Segment:
    offset: int
    """Where this source line's text starts in the scalar's value."""
    location: Location


def compose(text: str) -> yaml.Node | None:
    """The YAML node tree of `text`, or None for an empty document. Raises `yaml.YAMLError` for text that can't be
    composed into nodes."""
    return yaml.compose(text, Loader=yaml.SafeLoader)


def _key(node: yaml.Node) -> tuple[str, str] | None:
    return (node.tag, node.value) if isinstance(node, yaml.ScalarNode) else None


def _start(node: yaml.Node) -> Location:
    return Location(node.start_mark.line + 1, node.start_mark.column + 1)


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
        # Iterative, and each node once: an alias names a node already walked, so it maps no new pointer.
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
        if not isinstance(node, yaml.ScalarNode):
            return self.at(at)
        segments = self._segments(node)
        index = bisect.bisect_right([segment.offset for segment in segments], offset) - 1
        segment = segments[max(index, 0)]
        shift = max(offset - segment.offset, 0)
        return Location(segment.location.line, segment.location.column + shift)

    def source_line(self, line: int) -> str:
        """The text of 1-based `line`, or "" past the end of the file."""
        return self._lines[line - 1] if 0 < line <= len(self._lines) else ""

    def _segments(self, node: yaml.ScalarNode) -> list[_Segment]:
        start = node.start_mark
        block = node.style in ("|", ">")
        first = start.line + 1 if block else start.line
        quote = 1 if node.style in ('"', "'") else 0
        segments = [_Segment(0, Location(first + 1, start.column + 1 + quote))]
        found_at = 0
        for number in range(first, min(node.end_mark.line, len(self._lines) - 1) + 1):
            line = self._lines[number]
            begin = start.column + quote if number == start.line else len(line) - len(line.lstrip())
            chunk = line[begin:].rstrip()
            if number == start.line and quote:
                chunk = chunk.rstrip(node.style)
            index = node.value.find(chunk, found_at) if chunk else -1
            if index < 0:
                continue
            segments.append(_Segment(index, Location(number + 1, begin + 1)))
            found_at = index + len(chunk)
        return segments
