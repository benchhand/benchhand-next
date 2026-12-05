# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The fingerprint of a reported change, over its resolved form (docs/contract/versioning.md, Allowed changes).

An allowance names the change it allows by :func:`fingerprint`: a digest of the content at the pointer
before and after. A ``$ref`` string alone doesn't say what it names, so each side is hashed in its
*resolved form*, built over the raw published documents of the revision that side came from (the base for
the before side, the working tree for the after side), never over the check's own projection of them:

- An object member ``"$ref": "<string>"`` becomes ``"$ref": {"$ref": "<string>", "$resolved": <target>}``,
  where the target is what the reference names in the raw document, local (``#...``) or in another
  published contract, itself in resolved form, with its own ``$ref``\\ s resolved against the contract it
  lives in. A reference to a whole document (an empty fragment) names all of it, ``$defs`` included. A
  value at a pointer that ends in ``/$ref`` is resolved the same way.
- A ``$ref`` that leads back to a target still being resolved further up becomes
  ``{"$ref": "<string>", "$cycle": "<contract path>#<pointer>"}``, naming the target it loops back to.
- A ``$ref`` whose value isn't a string becomes ``{"$raw": <value in resolved form>}``, so it can't
  pass for a resolved one.
- Every ``$ref`` is resolved wherever it is, inside ``const`` and annotations too.

Pointers are strict RFC 6901: ``~0`` and ``~1`` are the only escapes, and an array index is canonical
decimal (``0``, or digits without a leading zero) below the array's length, compared as text, so a long
index never becomes an integer. A ``$ref`` fragment is percent-decoded strictly, as UTF-8.

Fail closed. No fingerprint exists, so no allowance can apply, when:

- a ``$ref`` names nothing: a contract that isn't published at that revision, a fragment that isn't a
  JSON pointer or isn't valid percent-encoded UTF-8, a bad escape, a non-canonical or out-of-range index,
  a missing member, or a step into a value that is neither an object nor an array;
- the change's own pointer is malformed in the same ways, or names nothing on either side (only its last
  step may name nothing, on one side, which leaves that side out as absent);
- a side's resolved form is over a bound: ``MAX_RESOLVED_NODES`` nodes (each object, array and scalar,
  and each resolved ``$ref``, counts one), ``MAX_RESOLVED_DEPTH`` levels, or ``MAX_RESOLVED_BYTES`` bytes
  of canonical JSON. Each bound is checked on a work counter while the form is built, so an exponential
  fan-out of shared definitions stops before its payload exists;
- the before and after sides reference different sets of contract documents (the contract the change is
  in and every contract a resolved ``$ref`` reaches). Such a change needs a major ``x-version`` bump.

Every reason is a fixed text, one of the module constants below: it names the class of fault and never
the content of a pointer or a value.
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

MAX_RESOLVED_NODES = 100_000
"""The most nodes a side's resolved form may have."""
MAX_RESOLVED_DEPTH = 128
"""The deepest a side's resolved form may nest; well below Python's recursion limit."""
MAX_RESOLVED_BYTES = 4 * 1024 * 1024
"""The most bytes of canonical JSON a side's resolved form may have; over three times the largest
published contract's whole-document form."""
REF = "$ref"
RESOLVED = "$resolved"
CYCLE = "$cycle"
RAW = "$raw"

CANNOT = "its fingerprint can't be computed: "
TOO_LARGE = CANNOT + "the resolved change is over the node bound"
TOO_DEEP = CANNOT + "the resolved change is over the depth bound"
TOO_MANY_BYTES = CANNOT + "the resolved change is over the byte bound"
NO_JSON = CANNOT + "a value in the change has no canonical JSON form"
OTHER_DOCUMENTS = (
    "before and after reference different sets of contract documents, which needs a major x-version bump"
)
IN_POINTER = CANNOT + "the pointer of the change "
"""Followed by one of the faults below."""
IN_REF = CANNOT + "a $ref in the change "
"""Followed by one of the faults below."""

NOT_A_POINTER = "isn't a JSON pointer"
BAD_ESCAPE = "has an escape other than ~0 or ~1"
BAD_ENCODING = "has a fragment that isn't valid percent-encoded UTF-8"
BAD_INDEX = "has an array index that isn't canonical decimal"
PAST_THE_END = "has an array index past the end of its array"
NO_MEMBER = "names a member that doesn't exist"
NOT_A_CONTAINER = "steps into a value that is neither an object nor an array"
NOT_PUBLISHED = "names a contract that isn't published at that revision"

ESCAPE = re.compile(r"~(?![01])")
"""A ``~`` that doesn't start ``~0`` or ``~1``."""
PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")
"""A ``%`` that doesn't start a two-hex-digit escape."""
INDEX = re.compile(r"0|[1-9][0-9]*")
"""A canonical decimal array index; ``[0-9]`` is ASCII only."""


class Unfingerprintable(Exception):
    """The change has no fingerprint; its message is one of the fixed texts above."""


class _Fault(Exception):
    """A pointer names nothing; its message is one of the fixed faults above."""


class _Missing(_Fault):
    """A pointer's step names no member of its object, or an index past the end of its array."""


@dataclass
class Work:
    """What one side's resolved form has cost so far, checked against the bounds as it grows."""

    nodes: int = 0
    bytes: int = 0
    """The length of its canonical JSON so far; that text is ASCII, so bytes and characters agree."""


def fingerprint(
    old: Mapping[str, Any],
    new: Mapping[str, Any],
    contract: str,
    pointer: str,
    work: list[Work] | None = None,
) -> str:
    """The sha256 hex digest of what a change at ``pointer`` in ``contract`` changed.

    It hashes ``{"before": <resolved value at the pointer in the old contract>, "after": <in the new>}``
    as canonical JSON: ``json.dumps(obj, sort_keys=True, separators=(",", ":"))``, with the default
    ``ensure_ascii``, encoded as UTF-8. A side whose contract is absent, or where the pointer's last step
    names nothing, is left out of the object rather than written as ``null``, so absence and a JSON
    ``null`` differ. ``""`` names the whole document. ``old`` and ``new`` are the raw published documents
    by contract path. ``work``, when given, receives each side's work counter. Raises
    :class:`Unfingerprintable` as the module says.
    """
    sides: dict[str, Any] = {}
    documents = []
    for name, contracts in (("before", old), ("after", new)):
        side = _Side(contracts)
        if work is not None:
            work.append(side.work)
        if contract in contracts:
            found, value = side.resolve(contract, pointer)
            if found:
                sides[name] = value
        documents.append(side.documents)
    if not sides:
        raise Unfingerprintable(IN_POINTER + NO_MEMBER)
    _require_same_documents(*documents)
    try:
        text = json.dumps(sides, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        raise Unfingerprintable(NO_JSON) from None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _require_same_documents(before: set[str], after: set[str]) -> None:
    if before != after:
        raise Unfingerprintable(OTHER_DOCUMENTS)


Stack = tuple[tuple[str, str], ...]
"""The targets being resolved, outermost first, as ``(contract path, pointer)``."""


@dataclass
class _Side:
    contracts: Mapping[str, Any]
    work: Work = field(default_factory=Work)
    documents: set[str] = field(default_factory=set)
    """The contracts this side's resolved form reads."""

    def resolve(self, contract: str, pointer: str) -> tuple[bool, Any]:
        """``(True, resolved form)`` of the value at ``pointer``, or ``(False, None)`` when absent."""
        self.documents.add(contract)
        try:
            tokens = _tokens(pointer)
            found, value = _entry_value(self.contracts[contract], tokens)
        except _Fault as fault:
            raise Unfingerprintable(IN_POINTER + str(fault)) from None
        if not found:
            return False, None
        if tokens and tokens[-1] == REF:
            return True, self._member(contract, REF, value, (), 1)
        return True, self._node(contract, value, (), 1)

    def _node(self, contract: str, value: Any, stack: Stack, depth: int) -> Any:
        self._count(depth)
        if isinstance(value, dict):
            self._charge_object(list(value))
            return {key: self._member(contract, key, item, stack, depth + 1) for key, item in value.items()}
        if isinstance(value, list):
            self._charge(2 + max(len(value) - 1, 0))
            return [self._node(contract, item, stack, depth + 1) for item in value]
        self._charge_scalar(value)
        return value

    def _member(self, contract: str, key: str, item: Any, stack: Stack, depth: int) -> Any:
        if key != REF:
            return self._node(contract, item, stack, depth)
        self._count(depth)
        if not isinstance(item, str):
            self._charge_object([RAW])
            return {RAW: self._node(contract, item, stack, depth + 1)}
        try:
            target_path, pointer = _ref_target(contract, item)
            if (target_path, pointer) in stack:
                return self._cycle(item, f"{target_path}#{pointer}")
            target = self._target(target_path, pointer)
        except _Fault as fault:
            raise Unfingerprintable(IN_REF + str(fault)) from None
        self._charge_object([REF, RESOLVED])
        self._charge_scalar(item)
        inner = (*stack, (target_path, pointer))
        return {REF: item, RESOLVED: self._node(target_path, target, inner, depth + 1)}

    def _cycle(self, item: str, token: str) -> dict[str, str]:
        self._charge_object([REF, CYCLE])
        self._charge_scalar(item)
        self._charge_scalar(token)
        return {REF: item, CYCLE: token}

    def _target(self, target_path: str, pointer: str) -> Any:
        """The value at ``pointer`` in the raw document ``target_path``, which this side then reads."""
        if target_path not in self.contracts:
            raise _Fault(NOT_PUBLISHED)
        self.documents.add(target_path)
        return _lookup(self.contracts[target_path], _tokens(pointer))

    def _count(self, depth: int) -> None:
        self.work.nodes += 1
        if self.work.nodes > MAX_RESOLVED_NODES:
            raise Unfingerprintable(TOO_LARGE)
        if depth > MAX_RESOLVED_DEPTH:
            raise Unfingerprintable(TOO_DEEP)

    def _charge_object(self, keys: list[str]) -> None:
        """An object's braces, commas, keys and colons; its values are charged as they are built."""
        self._charge(2 + max(len(keys) - 1, 0) + len(keys))
        for key in keys:
            self._charge_scalar(key)

    def _charge_scalar(self, value: Any) -> None:
        try:
            text = json.dumps(value)
        except (TypeError, ValueError):
            raise Unfingerprintable(NO_JSON) from None
        self._charge(len(text))

    def _charge(self, size: int) -> None:
        self.work.bytes += size
        if self.work.bytes > MAX_RESOLVED_BYTES:
            raise Unfingerprintable(TOO_MANY_BYTES)


def _ref_target(rel_path: str, ref: str) -> tuple[str, str]:
    """``(contract path, JSON pointer)`` that ``ref`` in contract ``rel_path`` names: the path resolved as
    the check resolves it, and the fragment strictly percent-decoded."""
    target, _, fragment = ref.partition("#")
    target_path = rel_path
    if target:
        target_path = posixpath.normpath(posixpath.join(posixpath.dirname(rel_path), target))
    if PERCENT.search(fragment):
        raise _Fault(BAD_ENCODING)
    try:
        return target_path, unquote(fragment, errors="strict")
    except UnicodeDecodeError:
        raise _Fault(BAD_ENCODING) from None


def _tokens(pointer: str) -> list[str]:
    """The reference tokens of RFC 6901 JSON pointer ``pointer``, unescaped; ``""`` has none."""
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise _Fault(NOT_A_POINTER)
    if ESCAPE.search(pointer):
        raise _Fault(BAD_ESCAPE)
    return [token.replace("~1", "/").replace("~0", "~") for token in pointer[1:].split("/")]


def _entry_value(document: Any, tokens: list[str]) -> tuple[bool, Any]:
    """The value at ``tokens`` in ``document``; only the last step may name nothing, as absent."""
    if not tokens:
        return True, document
    parent = _lookup(document, tokens[:-1])
    try:
        return True, _step(parent, tokens[-1])
    except _Missing:
        return False, None


def _lookup(document: Any, tokens: list[str]) -> Any:
    node = document
    for token in tokens:
        node = _step(node, token)
    return node


def _step(node: Any, token: str) -> Any:
    if isinstance(node, dict):
        if token not in node:
            raise _Missing(NO_MEMBER)
        return node[token]
    if isinstance(node, list):
        if not INDEX.fullmatch(token):
            raise _Fault(BAD_INDEX)
        if not _within(token, len(node)):
            raise _Missing(PAST_THE_END)
        return node[int(token)]
    raise _Fault(NOT_A_CONTAINER)


def _within(index: str, length: int) -> bool:
    """Whether canonical decimal ``index`` is below ``length``, compared as text: shorter is smaller, and
    at equal length the digits compare as numbers do."""
    bound = str(length)
    return (len(index), index) < (len(bound), bound)
