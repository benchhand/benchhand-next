# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The digest of a contract's whole version transition (docs/contract/versioning.md, Allowed changes).

An allowance names the transition it was ruled on by :func:`transition_digest`. Whether a reported change
is safe can depend on context outside its pointer (a sibling ``anyOf`` branch, the old
``additionalProperties`` a new property is compared with, a definition another document holds), so the
digest binds everything a side of the comparison could read: the sha256 hex digest of the canonical JSON of
``{"before": {<path>: <document>, ...}, "after": {<path>: <document>, ...}}``.

- Each side holds its *doc-set*: the contract's raw published document and every document that a ``$ref``
  or ``$dynamicRef`` string in a held document names, transitively. Every such string counts, inside
  ``const``, ``enum`` and annotations too: over-inclusion only makes an allowance stricter.
- A *path* is a document's path below the schemas directory (``SCHEMAS_OUT``), ``/``-separated, as the
  report names a contract: ``record/decision.schema.json``. A ``$ref``'s path part (before ``#``) is joined
  to the directory of the document that holds it and normalised (``posixpath.normpath``), as the
  comparator resolves it. A reference with no path part names its own document.
- The before side is read from the base commit with ``git cat-file``, the after side from the working
  tree, each document as raw bytes, at most ``MAX_FILE_BYTES``, charged before decoding: a read asks for
  one byte more than the bound and refuses when it gets it.
- Canonical JSON is ``json.dumps(obj, sort_keys=True, separators=(",", ":"))`` with the default
  ``ensure_ascii``, encoded as UTF-8. It is at most ``MAX_CANONICAL_GROWTH`` times the bytes read (``\\u007f``
  for a one-byte DEL is the worst case), so no document is serialised past a known multiple of its bound.

The digest binds JSON values, not bytes, so a document is refused unless its value has one reading: a
repeated object key, a non-finite number, an integer or float literal other than Python's own form of its
value (``-0``, ``1e5``, ``1.50``), and anything that isn't UTF-8 JSON make the contract's allowances
inapplicable. So does a document that can't be found or read, is over the bound, a path that isn't a
published contract path, and a document that differs from what the comparator compared.

Every reason is fixed text: it names the side and whether the contract or a document of its doc-set failed,
never a path read from a document, a value, or Python's own message.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import posixpath
import re
import stat
import subprocess
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .breaking import GitError
from .sources import SCHEMA_SUFFIX, SCHEMAS_OUT

MAX_FILE_BYTES = 1024 * 1024
"""The most bytes the check reads from one contract document or allowance file; over fourteen times the
largest published contract."""
MAX_CANONICAL_GROWTH = 6
"""Canonical JSON is at most this many times the bytes it was read from."""
REF_KEYWORDS = ("$ref", "$dynamicRef")
SEGMENT = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
CONTRACT = re.compile(rf"{SEGMENT}(/{SEGMENT})*{re.escape(SCHEMA_SUFFIX)}")
"""A published contract path: ``/``-separated segments that don't start with a dot, ending in
``.schema.json``."""

AT_BASE = "at the base"
IN_TREE = "in the working tree"
NOT_FOUND = "doesn't exist"
CANT_OPEN = "can't be opened as a regular file"
NOT_REGULAR = "not a regular file"
CANT_READ = "can't be read"
NOT_UTF8 = "not UTF-8 text"
NOT_JSON = "not JSON the check can read"
REPEATED_KEY = "an object repeats a key"
NOT_EXACT = "a number isn't written in the one form the digest can hold exactly"
OUTSIDE = "a $ref names a path that isn't a published contract path"
NOT_COMPARED = "it differs from what the comparator compared"
NO_CANONICAL_FORM = "the transition has no canonical JSON form"


def over_bound() -> str:
    """The fixed text for a file over ``MAX_FILE_BYTES``, naming the bound in force."""
    return f"over the {MAX_FILE_BYTES}-byte bound"


class ReadFault(Exception):
    """A file can't be read within the bound; its message is one of the fixed texts above."""


class Inapplicable(Exception):
    """No allowance can apply to the contract's changes; its message is fixed text."""


class _Unreadable(Exception):
    """A document isn't JSON with one reading; its message is one of the fixed texts above."""


class _Readable(Protocol):
    def read(self, size: int, /) -> bytes: ...


@dataclass(frozen=True)
class Side:
    """Where one side of the comparison reads its documents, and what the comparator compared there."""

    where: str
    """``AT_BASE`` or ``IN_TREE``."""
    read: Callable[[str], bytes]
    """The raw bytes of the document at a path; raises :class:`ReadFault`."""
    compared: Mapping[str, Any]
    """The documents the comparator compared on this side, by path."""


def base_side(repo_root: Path, commit: str, compared: Mapping[str, Any]) -> Side:
    return Side(AT_BASE, lambda path: read_blob(repo_root, commit, path), compared)


def tree_side(repo_root: Path, compared: Mapping[str, Any]) -> Side:
    return Side(IN_TREE, lambda path: read_regular(repo_root / SCHEMAS_OUT / path), compared)


def transition_digest(contract: str, before: Side, after: Side) -> str:
    """The sha256 hex digest of the transition of ``contract``, as the module says; raises
    :class:`Inapplicable`."""
    sides = {"before": _doc_set(before, contract), "after": _doc_set(after, contract)}
    try:
        text = json.dumps(sides, sort_keys=True, separators=(",", ":"))
    except (ValueError, RecursionError):
        raise Inapplicable(NO_CANONICAL_FORM) from None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def resolve_commit(repo_root: Path, base: str) -> str:
    """The commit ``base`` names, so every read of the base sees the same one."""
    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise GitError(f"git rev-parse --verify {base}^{{commit}} failed")
    return result.stdout.strip()


def is_contract_path(path: str) -> bool:
    return bool(CONTRACT.fullmatch(path)) and "/." not in path


def read_capped(handle: _Readable) -> bytes:
    """At most ``MAX_FILE_BYTES`` from ``handle``: it asks for one byte more and refuses when it gets it."""
    data = handle.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise ReadFault(over_bound())
    return data


def read_regular(path: Path) -> bytes:
    """The bytes of regular file ``path``, not following a symlink, within ``MAX_FILE_BYTES``."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise ReadFault(NOT_FOUND) from None
    except OSError:
        raise ReadFault(CANT_OPEN) from None
    try:
        with os.fdopen(descriptor, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise ReadFault(NOT_REGULAR)
            return read_capped(handle)
    except OSError:
        raise ReadFault(CANT_READ) from None


def read_blob(repo_root: Path, commit: str, path: str) -> bytes:
    """The bytes of ``path`` below ``SCHEMAS_OUT`` at ``commit``, within ``MAX_FILE_BYTES``."""
    command = ["git", "cat-file", "blob", f"{commit}:{SCHEMAS_OUT}/{path}"]
    try:
        with subprocess.Popen(
            command, cwd=repo_root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        ) as process:
            if process.stdout is None:
                raise ReadFault(CANT_READ)
            try:
                data = read_capped(process.stdout)
            except ReadFault:
                process.kill()
                raise
            if process.wait() != 0:
                raise ReadFault(NOT_FOUND)
    except OSError:
        raise ReadFault(CANT_READ) from None
    return data


def _doc_set(side: Side, contract: str) -> dict[str, Any]:
    """The contract's document and every document its ``$ref`` strings name, transitively, by path."""
    documents: dict[str, Any] = {}
    pending = [contract]
    while pending:
        path = pending.pop()
        if path in documents:
            continue
        subject = "the contract" if path == contract else "a document in its doc-set"
        documents[path] = _load(side, path, subject)
        try:
            pending += [target for ref in _refs(documents[path]) if (target := _ref_path(path, ref))]
        except _Unreadable as fault:
            raise Inapplicable(f"{subject} {side.where}: {fault}") from None
    return documents


def _load(side: Side, path: str, subject: str) -> Any:
    try:
        document = _parse(side.read(path))
    except (ReadFault, _Unreadable) as fault:
        raise Inapplicable(f"{subject} {side.where}: {fault}") from None
    if path not in side.compared or side.compared[path] != document:
        raise Inapplicable(f"{subject} {side.where}: {NOT_COMPARED}")
    return document


def _parse(raw: bytes) -> Any:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise _Unreadable(NOT_UTF8) from None
    try:
        return json.loads(
            text, object_pairs_hook=_object, parse_float=_float, parse_int=_int, parse_constant=_constant
        )
    except (ValueError, RecursionError):  # not JSON, or past the parser's integer or nesting limit
        raise _Unreadable(NOT_JSON) from None


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document = dict(pairs)
    if len(document) != len(pairs):
        raise _Unreadable(REPEATED_KEY)
    return document


def _float(literal: str) -> float:
    value = float(literal)
    if not math.isfinite(value) or repr(value) != literal:
        raise _Unreadable(NOT_EXACT)
    return value


def _int(literal: str) -> int:
    value = int(literal)
    if str(value) != literal:
        raise _Unreadable(NOT_EXACT)
    return value


def _constant(_literal: str) -> Any:
    raise _Unreadable(NOT_EXACT)


def _refs(document: Any) -> Iterator[str]:
    """Every ``$ref`` and ``$dynamicRef`` string anywhere in ``document``, without recursion."""
    stack = [document]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            yield from (node[key] for key in REF_KEYWORDS if isinstance(node.get(key), str))
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)


def _ref_path(path: str, ref: str) -> str | None:
    """The path of the document ``ref`` in document ``path`` names, or ``None`` for its own document."""
    target = ref.partition("#")[0]
    if not target:
        return None
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
    if not is_contract_path(resolved):
        raise _Unreadable(OUTSIDE)
    return resolved
