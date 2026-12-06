# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Record URLs that carry credentials (005 FR-082, security review S5): one `record.url_credentials` warning at
the JSON Pointer of every record URL value with userinfo. The record still validates.

What counts as userinfo: an `@` before the host, by either of two readings. A URL has userinfo when either one
finds it, so the rule fails closed: when the two readings differ, it warns.

- urllib's reading. `urllib.parse.urlsplit` takes the authority (netloc) between `//` and the first `/`, `?` or
  `#`, and splits it at its last `@`: `user@host`, `user:password@host`, `:password@host` and a bare `@host` all
  count. A record URL's pattern judges little more than its `https://` prefix, so `urlsplit` may refuse a value
  the contract takes, such as an unclosed `[` in the host (a `ValueError`). Then the authority is the text after
  `//` up to the first `/`, `?` or `#`, and an `@` in it is userinfo. The error itself is never shown.
- A browser's reading. A WHATWG URL parser reads a `\\` in an http or https URL as a `/`, drops a tab or a
  newline anywhere, and skips every `/` and `\\` after the scheme. Its authority is the text after those up to
  the first `/`, `\\`, `?` or `#`. So `https://\\/user:pw@host` has userinfo, though `urlsplit` reads an empty
  host there, and `https://host\\@other/` has it by urllib's reading, though a browser reads the `@` in a path.

Neither reading is a second URL parser: each looks only for an `@` in an authority substring. An `@` both
readings place in the path, the query or the fragment is no userinfo.

Where the URLs are comes from the published record contracts, never from a list. A site is a value whose schema
is a `$ref` to `record/common.schema.json#/$defs/url`, or a schema whose `pattern` is a URL pattern: one that
anchors `^https://` or `^https?://`, as every URL pattern in the published schemas does (a test holds them to
it). The rule walks each read document beside its contract. It follows `$ref`, `properties`,
`additionalProperties`, `prefixItems`, `items`, `allOf`, `dependentSchemas` for a key the value holds, the `then`
or `else` its `if` picks, and each `oneOf` or `anyOf` branch the value meets. Every read document met its
contract, so each branch it takes is one its schema allows. `walked` is the same walk without a document: every
schema location it can enter from a contract. `url_sites` is the sites among them.

The documents the rule reads, and so the contracts whose sites it looks for, come from one inventory, `_KINDS`.

A finding quotes nothing of the value: not the URL, its user, its password or its host. It names the document and
the pointer, with one fixed message. The pointer is the contracts' public one (`redacted_pointer`): a key no
schema that always applies there names, such as a parameter name the record chooses, is `*`, since it can hold
any text, a URL's password too. One URL is one finding, told apart by its full path, so two URLs under two such
keys give two findings at one pointer.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit

from benchhand_contracts import schema_at, violations
from benchhand_contracts.validation import redacted_pointer

from benchhand_core.record import documents
from benchhand_core.record.contracts import schema_id
from benchhand_core.record.finding import Finding, pointer, warning
from benchhand_core.record.model import MANUFACTURING_DOCUMENTS, as_json
from benchhand_core.record.store import RecordRead

CODE = "record.url_credentials"
MESSAGE = (
    "this URL carries a credential, a name or a password before its host; the value is not shown. "
    "Remove the credential from the URL and keep it outside the record"
)
URL_DEFINITION = f"{schema_id('common')}#/$defs/url"
URL_PATTERNS = ("^https://", "^https?://")
"""How a URL pattern starts."""

Path = tuple[str | int, ...]
"""The keys and indices from a document's root to a value."""

_TAB_OR_NEWLINE = str.maketrans("", "", "\t\n\r")


def has_userinfo(url: str) -> bool:
    """Whether urllib's reading or a browser's finds a user or a password before the host of `url`."""
    return _urllib_userinfo(url) or _browser_userinfo(url)


def _authority(rest: str, ends: str) -> str:
    """`rest` up to its first character in `ends`."""
    return re.split(f"[{re.escape(ends)}]", rest, maxsplit=1)[0]


def _urllib_userinfo(url: str) -> bool:
    try:
        return urlsplit(url).username is not None
    except ValueError:
        # urlsplit refused the authority: an @ in it is userinfo, and the error is never shown
        return "@" in _authority(url.partition("//")[2], "/?#")


def _browser_userinfo(url: str) -> bool:
    rest = url.translate(_TAB_OR_NEWLINE).partition(":")[2].lstrip("/\\")
    return "@" in _authority(rest, "/\\?#")


def is_url_pattern(pattern: str) -> bool:
    """Whether a schema's `pattern` is a URL pattern: it anchors `^https://` or `^https?://`."""
    return pattern.startswith(URL_PATTERNS)


def _anchored(location: str) -> str:
    """`location` with a fragment, so a child's pointer appends to it: `<$id>#` for a schema's root."""
    return location if "#" in location else f"{location}#"


def _at(location: str, *keys: str | int) -> str:
    return _anchored(location) + pointer(*keys)


def _target(location: str, ref: str) -> str:
    return _anchored(urljoin(location, ref))


@functools.cache
def _node(location: str) -> Any:
    """The schema at `location`, an absolute `$id#pointer` into the packaged contracts."""
    return schema_at(location)


def _valid(location: str, value: Any) -> bool:
    """Whether `value` meets the schema at `location`."""
    return not violations(location, value)


def _branches(location: str, node: dict[str, Any], value: Any) -> Iterator[str]:
    """The subschemas at `location` that apply to `value` itself, at the same place in the document."""
    yield from (_at(location, "allOf", index) for index in range(len(node.get("allOf", ()))))
    for keyword in ("oneOf", "anyOf"):
        for index in range(len(node.get(keyword, ()))):
            if _valid(_at(location, keyword, index), value):
                yield _at(location, keyword, index)
    if "if" in node:
        taken = "then" if _valid(_at(location, "if"), value) else "else"
        if taken in node:
            yield _at(location, taken)
    if isinstance(value, dict):
        yield from (
            _at(location, "dependentSchemas", key) for key in node.get("dependentSchemas", {}) if key in value
        )


def _members(location: str, node: dict[str, Any], value: Any) -> Iterator[tuple[str | int, str, Any]]:
    """(key or index, its subschema, the member) of each member of `value` that `node` gives a subschema."""
    if isinstance(value, dict):
        properties = node.get("properties", {})
        for key, member in value.items():
            if key in properties:
                yield key, _at(location, "properties", key), member
            elif isinstance(node.get("additionalProperties"), dict):
                yield key, _at(location, "additionalProperties"), member
    elif isinstance(value, list):
        prefix = len(node.get("prefixItems", ()))
        for index, member in enumerate(value):
            if index < prefix:
                yield index, _at(location, "prefixItems", index), member
            elif isinstance(node.get("items"), dict):
                yield index, _at(location, "items"), member


def _refers_to_url(location: str, node: dict[str, Any]) -> bool:
    return "$ref" in node and _target(location, node["$ref"]) == URL_DEFINITION


def _is_site(location: str, node: dict[str, Any]) -> bool:
    """Whether the schema `node` at `location` is a URL site: a `$ref` to the url definition, or a URL pattern."""
    pattern = node.get("pattern")
    return _refers_to_url(location, node) or (isinstance(pattern, str) and is_url_pattern(pattern))


def _urls(location: str, value: Any, path: Path) -> Iterator[tuple[Path, str]]:
    """(path, value) of each value below `value`, whose schema is at `location`, that sits at a URL site."""
    node = _node(location)
    if not isinstance(node, dict):
        return
    if isinstance(value, str) and _is_site(location, node):
        yield path, value
    if "$ref" in node and not _refers_to_url(location, node):
        yield from _urls(_target(location, node["$ref"]), value, path)
    for branch in _branches(location, node, value):
        yield from _urls(branch, value, path)
    for key, member_location, member in _members(location, node, value):
        yield from _urls(member_location, member, (*path, key))


def _subschemas(location: str, node: dict[str, Any]) -> Iterator[str]:
    """Every subschema the document walk can enter from `node`, whatever the value."""
    for keyword in ("allOf", "oneOf", "anyOf", "prefixItems"):
        yield from (_at(location, keyword, index) for index in range(len(node.get(keyword, ()))))
    for keyword in ("properties", "dependentSchemas"):
        yield from (_at(location, keyword, key) for key in node.get(keyword, {}))
    for keyword in ("then", "else", "additionalProperties", "items"):
        if isinstance(node.get(keyword), dict):
            yield _at(location, keyword)


@functools.cache
def walked(contract: str) -> frozenset[str]:
    """Every schema location the document walk can enter from the root of the record contract `contract` (a file
    stem), whatever the value; it stops at a `$ref` to the url definition."""
    seen: set[str] = set()
    pending = [_anchored(schema_id(contract))]
    while pending:
        location = pending.pop()
        node = _node(location)
        if location in seen or not isinstance(node, dict):
            continue
        seen.add(location)
        if "$ref" in node and not _refers_to_url(location, node):
            pending.append(_target(location, node["$ref"]))
        pending.extend(_subschemas(location, node))
    return frozenset(seen)


@functools.cache
def url_sites(contract: str) -> frozenset[str]:
    """The location of every URL site the document walk can reach from the root of the record contract
    `contract`; empty when no value of its documents can be a URL."""
    return frozenset(location for location in walked(contract) if _is_site(location, _node(location)))


Document = tuple[str, Path, Any]
"""(project-relative path, path of the document within its file, JSON) of one read document."""


@dataclass(frozen=True)
class _Kind:
    """One kind of record document: its contract, and each document of the kind a read holds."""

    contract: str
    documents: Callable[[RecordRead], Iterable[Document]]


def _single(spec: documents.DocumentSpec, document: Callable[[RecordRead], Any]) -> _Kind:
    def read(record: RecordRead) -> Iterable[Document]:
        found = document(record)
        return () if found is None else ((spec.path, (), as_json(found)),)

    return _Kind(spec.contract, read)


def _rows(spec: documents.DocumentSpec, rows: Callable[[RecordRead], Any]) -> _Kind:
    """A CSV file's kind: one document per row, at its row index."""

    def read(record: RecordRead) -> Iterable[Document]:
        return ((spec.path, (index,), as_json(row)) for index, row in enumerate(rows(record) or ()))

    return _Kind(spec.contract, read)


def _manufacturing(name: str) -> _Kind:
    spec = documents.manufacturing(name)
    return _single(spec, lambda record: record.manufacturing.get(name))


def _parts(record: RecordRead) -> Iterable[Document]:
    return ((documents.part(pn).path, (), as_json(part)) for pn, part in record.parts.items())


def _guidelines(record: RecordRead) -> Iterable[Document]:
    return ((documents.guideline(stem).path, (), as_json(doc)) for stem, doc in record.guidelines.items())


def _decisions(record: RecordRead) -> Iterable[Document]:
    return (
        (documents.decision_path(decision.file_name), (), as_json(decision.front))
        for decision in record.decisions.values()
    )


def _no_documents(_: RecordRead) -> Iterable[Document]:
    return ()


_PACKET = _Kind("manufacturing-check-result", _no_documents)
"""A producer's check packet is sealed evidence, not a document of a record read: `validate()` never reads one.
The evidence reader hands each packet it reads and counts to `check_document` (bhn-5pc7)."""

_KINDS = (
    _single(documents.PRODUCT, lambda record: record.product),
    _single(documents.REQUIREMENTS, lambda record: record.requirements),
    _single(documents.INTERFACES, lambda record: record.interfaces),
    _single(documents.ASSEMBLY, lambda record: record.assembly),
    _single(documents.POLICY, lambda record: record.policy),
    _single(documents.TRIALS, lambda record: record.trials),
    _rows(documents.BOM, lambda record: record.bom),
    _rows(documents.VERIFICATION, lambda record: record.verification),
    *(_manufacturing(name) for name in MANUFACTURING_DOCUMENTS),
    # a part's and a guideline's contract is the same whatever the part number or file stem
    _Kind(documents.part("PN-0000").contract, _parts),
    _Kind(documents.guideline("stem").contract, _guidelines),
    _Kind(documents.DECISION_CONTRACT, _decisions),
    _PACKET,
)
"""Every kind of record document the rule reads: both `contracts` and `check` read this one inventory."""


def contracts() -> tuple[str, ...]:
    """Every record contract whose documents the rule reads."""
    return tuple(kind.contract for kind in _KINDS)


def _public(contract: str, at: Path, where: Path) -> str:
    """The pointer a finding names for `where`, in a document at `at` in its file: `at` as it is, a row index, and
    the path below it as the contract's `redacted_pointer` writes it. A document is JSON, so each key is a string
    and each integer an array index."""
    return pointer(*at) + redacted_pointer(schema_id(contract), where[len(at) :])


def _findings(kind: _Kind, document: Document) -> Iterable[Finding]:
    path, at, value = document
    if not url_sites(kind.contract):
        return ()
    urls = _urls(_anchored(schema_id(kind.contract)), value, at)
    # one finding per URL, though two branches of a schema may reach one value (FR-083): told apart by the full path,
    # as two URLs under two masked keys share one public pointer
    found = dict.fromkeys(where for where, url in urls if has_userinfo(url))
    return [warning(CODE, path, MESSAGE, pointer=_public(kind.contract, at, where)) for where in found]


def check_document(contract: str, path: str, value: Any) -> list[Finding]:
    """One `record.url_credentials` warning at each URL value with userinfo in `value`, one JSON document that
    met record contract `contract` (one of `contracts()`), read from the project-relative `path`."""
    kind = next(kind for kind in _KINDS if kind.contract == contract)
    return list(_findings(kind, (path, (), value)))


def check(read: RecordRead) -> list[Finding]:
    """One `record.url_credentials` warning at each URL value with userinfo in the documents `read` holds."""
    return [
        finding
        for kind in _KINDS
        for document in kind.documents(read)
        for finding in _findings(kind, document)
    ]
