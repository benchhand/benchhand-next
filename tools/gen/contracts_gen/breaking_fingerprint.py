# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The fingerprint of a reported change, over its resolved form (docs/contract/versioning.md, Allowed changes).

An allowance names the change it allows by :func:`fingerprint`: a digest of the content at the pointer
before and after. A ``$ref`` string alone doesn't say what it names, so each side is hashed in its
*resolved form*, built against the revision that side came from:

- An object member ``"$ref": "<string>"`` becomes ``"$ref": {"$ref": "<string>", "$resolved": <target>}``,
  where the target is the schema the reference names, local (``#/...``) or in another published
  contract, resolved as the check resolves it (:func:`contracts_gen.breaking.resolve_ref`) and itself in
  resolved form, with its own ``$ref``\\ s resolved against the contract it lives in. A value at a pointer
  that ends in ``/$ref`` is resolved the same way.
- A ``$ref`` that leads back to a target still being resolved further up becomes
  ``{"$ref": "<string>", "$cycle": "<contract path>#<pointer>"}``, naming the target it loops back to.
- A ``$ref`` whose value isn't a string becomes ``{"$raw": <value in resolved form>}``, so it can't
  pass for a resolved one.
- Every ``$ref`` is resolved wherever it is, inside ``const`` and annotations too.

Fail closed. No fingerprint exists, so no allowance can apply, when a ``$ref`` names nothing (a missing
definition, a contract that isn't published at that revision, or a fragment that isn't a JSON pointer),
or when a side's resolved form has more than ``MAX_RESOLVED_NODES`` nodes (each object, array and
scalar, and each resolved ``$ref``, counts one) or nests deeper than ``MAX_RESOLVED_DEPTH`` levels. The
bounds keep an exponential fan-out of shared definitions, and the recursion, finite.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .breaking import resolve_ref, value_at

MAX_RESOLVED_NODES = 100_000
"""The most nodes a side's resolved form may have."""
MAX_RESOLVED_DEPTH = 128
"""The deepest a side's resolved form may nest; well below Python's recursion limit."""
REF = "$ref"
RESOLVED = "$resolved"
CYCLE = "$cycle"
RAW = "$raw"
CANNOT = "its fingerprint can't be computed: "
UNRESOLVED = CANNOT + "a $ref in the change doesn't resolve"
TOO_LARGE = CANNOT + "the resolved change is over the size bound"
TOO_DEEP = CANNOT + "the resolved change is over the depth bound"


class Unfingerprintable(Exception):
    """The change has no fingerprint; its message is one of the fixed texts above."""


def fingerprint(old: Mapping[str, Any], new: Mapping[str, Any], contract: str, pointer: str) -> str:
    """The sha256 hex digest of what a change at ``pointer`` in ``contract`` changed.

    It hashes ``{"before": <resolved value at the pointer in the old contract>, "after": <in the new>}``
    as canonical JSON: ``json.dumps(obj, sort_keys=True, separators=(",", ":"))``, with the default
    ``ensure_ascii``, encoded as UTF-8. A side whose contract is absent, or where the pointer names
    nothing, is left out of the object rather than written as ``null``, so absence and a JSON ``null``
    differ. ``""`` names the whole document. Raises :class:`Unfingerprintable` as the module says.
    """
    sides = {}
    for side, contracts in (("before", old), ("after", new)):
        if contract in contracts:
            found, value = value_at(contracts[contract], pointer)
            if found:
                sides[side] = _Resolver(contracts).side(contract, pointer, value)
    text = json.dumps(sides, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


Stack = tuple[tuple[str, str], ...]
"""The targets being resolved, outermost first, as ``(contract path, pointer)``."""


@dataclass
class _Resolver:
    contracts: Mapping[str, Any]
    nodes: int = 0

    def side(self, contract: str, pointer: str, value: Any) -> Any:
        if pointer.endswith("/" + REF):  # the token ``$ref`` has nothing to unescape
            return self._member(contract, REF, value, (), 1)
        return self._node(contract, value, (), 1)

    def _node(self, contract: str, value: Any, stack: Stack, depth: int) -> Any:
        self._count(depth)
        if isinstance(value, dict):
            return {key: self._member(contract, key, item, stack, depth + 1) for key, item in value.items()}
        if isinstance(value, list):
            return [self._node(contract, item, stack, depth + 1) for item in value]
        return value

    def _member(self, contract: str, key: str, item: Any, stack: Stack, depth: int) -> Any:
        if key != REF:
            return self._node(contract, item, stack, depth)
        self._count(depth)
        if not isinstance(item, str):
            return {RAW: self._node(contract, item, stack, depth + 1)}
        target_path, fragment, target = resolve_ref(self.contracts, contract, item)
        if (target_path, fragment) in stack:
            return {REF: item, CYCLE: f"{target_path}#{fragment}"}
        if target is None:
            raise Unfingerprintable(UNRESOLVED)
        inner = (*stack, (target_path, fragment))
        return {REF: item, RESOLVED: self._node(target_path, target, inner, depth + 1)}

    def _count(self, depth: int) -> None:
        self.nodes += 1
        if self.nodes > MAX_RESOLVED_NODES:
            raise Unfingerprintable(TOO_LARGE)
        if depth > MAX_RESOLVED_DEPTH:
            raise Unfingerprintable(TOO_DEEP)
